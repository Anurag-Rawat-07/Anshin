"""Meta's WhatsApp Cloud API webhook (task B-03): checks who is calling, then sorts the events.

Calls go to ``whatsapp_calls.on_call_event``, messages to ``whatsapp_receive.on_message`` and
delivery statuses to ``outbox_dispatcher.apply_status``. The simulated inbox does not use this
file.
Nothing from an event is logged except counts: events carry phone numbers and message text.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Coroutine
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from ..deps import settings
from ..outbox_dispatcher import apply_status
from ..whatsapp_calls import on_call_event
from ..whatsapp_receive import on_message

log = logging.getLogger("anshin.whatsapp_webhook")
router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])
MAX_BODY = 3 * 1024 * 1024  # Meta's own limit for one webhook
_running: set[asyncio.Task] = set()  # asyncio itself keeps only weak references


@router.get("")
async def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> Response:
    """Meta's subscription handshake."""
    ours = settings.whatsapp_verify_token
    if not ours:
        return Response("Key not set: WHATSAPP_VERIFY_TOKEN", status_code=403)
    if mode != "subscribe" or not hmac.compare_digest(token.encode(), ours.encode()):
        log.warning("webhook check with a wrong verify token")
        return Response("wrong verify token", status_code=403)
    return Response(challenge, media_type="text/plain")


def _later(work: Coroutine[Any, Any, str]) -> None:
    task = asyncio.create_task(work)
    _running.add(task)
    task.add_done_callback(_running.discard)


def signed(body: bytes, header: str) -> bool:
    secret = settings.whatsapp_app_secret.encode()
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.encode(), expected.encode())


@router.post("")
async def receive(request: Request) -> dict[str, bool]:
    """Answers at once and works in the background: Meta repeats slow webhooks."""
    if not settings.whatsapp_app_secret:
        raise HTTPException(503, "Key not set: WHATSAPP_APP_SECRET")
    body = b""
    async for part in request.stream():  # not signed yet: anybody can send anything
        body += part
        if len(body) > MAX_BODY:
            raise HTTPException(413, "too large")
    if not signed(body, request.headers.get("X-Hub-Signature-256", "")):
        log.warning("webhook with a wrong or missing signature")
        raise HTTPException(401, "wrong signature")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(400, "not JSON") from exc
    for field, value in _changes(payload):
        if field not in ("calls", "messages"):
            continue
        _log_errors(value)
        contacts = _list(value, "contacts")
        for item in _dicts(value, field):
            _later(on_call_event(item, contacts) if field == "calls" else on_message(item))
        if field == "messages":
            for item in _dicts(value, "statuses"):
                _later(apply_status(item))
    return {"received": True}


def _log_errors(value: dict[str, Any]) -> None:
    """Meta's reasons why a call or a message did not work, for example no payment method on
    the account. Without the numbers its texts can contain."""
    for source in [value, *_list(value, "calls")]:
        for error in _list(source, "errors"):
            if isinstance(error, dict):
                text = f"{error.get('title') or ''} {error.get('message') or ''}".strip()
                text = re.sub(r"\d{5,}", "#", text)[:200]
                log.warning("Meta reports an error, code %s: %s", error.get("code"), text)


def _list(value: Any, key: str) -> list[Any]:
    found = value.get(key) if isinstance(value, dict) else None
    return found if isinstance(found, list) else []


def _dicts(value: Any, key: str) -> list[dict[str, Any]]:
    return [item for item in _list(value, key) if isinstance(item, dict)]


def _changes(payload: Any) -> list[tuple[str, dict[str, Any]]]:
    """(field, value) of each change for our number. One Meta app can have several numbers."""
    out = []
    for entry in _list(payload, "entry"):
        for change in _list(entry, "changes"):
            value = change.get("value") if isinstance(change, dict) else None
            if not isinstance(value, dict):
                continue
            meta = value.get("metadata")
            number = (
                str((meta or {}).get("phone_number_id") or "") if isinstance(meta, dict) else ""
            )
            ours = settings.whatsapp_phone_number_id
            if number and ours and number != ours:
                log.info("webhook for another number ignored")
                continue
            out.append((str(change.get("field")), value))
    return out
