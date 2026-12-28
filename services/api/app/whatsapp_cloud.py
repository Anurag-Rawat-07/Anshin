"""Sending through Meta's WhatsApp Cloud API (task B-04).

Only this module talks to Meta about messages. The outbox dispatcher calls ``send_row``; the
webhook gives delivery statuses to ``outbox_dispatcher.apply_status``.

* **Who gets a real message** (``goes_to_meta``): never the made-up numbers in ``data/seed``,
  because they can belong to strangers. Those patients stay in the simulator, also on the
  server, unless ``DEMO_PHONE_MAP`` gives them a team phone.
* **24-hour window**: Meta takes free text only within 24 hours of the person's last message
  or call. Outside it, a booking confirmation goes as the approved template
  (``WHATSAPP_BOOKING_TEMPLATE``). Everything else is tried as text: Meta knows the window
  better than we do, and refuses, now or in a status webhook. Then the SMS fallback follows.
* Numbers, message texts and the token never go into a log or an error text.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from anshin_core.identity.hashing import hash_identity, normalize_phone

from .deps import get_redis, settings

log = logging.getLogger("anshin.whatsapp_cloud")
WINDOW_S = 24 * 3600 - 300  # five minutes less, so a message does not arrive just too late
MAX_TEXT = 4096
MAX_PARAMETER = 500
#: Meta's codes for "try again later": temporary faults and rate limits
RETRY_CODES = frozenset({1, 2, 4, 80007, 130429, 131000, 131016, 131056, 133004})
TOKEN_CODES = frozenset({0, 10, 190, 200})


class SendError(Exception):
    """Meta did not take the message. ``retry``: the same request may work in a moment."""

    def __init__(self, detail: str, *, retry: bool) -> None:
        super().__init__(detail)
        self.retry = retry


def live() -> bool:
    return bool(settings.whatsapp_token and settings.whatsapp_phone_number_id)


def is_phone(address: str | None) -> bool:
    """False for the id that Meta sends when a person hides their number (``US.1349...``)."""
    return bool(address) and "." not in address and 10 <= len(normalize_phone(address)) <= 15


@lru_cache
def demo_numbers() -> frozenset[str]:
    path = Path(settings.data_dir) / "seed" / "patients.json"
    patients = json.loads(path.read_text(encoding="utf-8"))
    return frozenset(normalize_phone(p["phone"]) for p in patients if p.get("phone"))


def goes_to_meta(address: str | None) -> bool:
    return live() and is_phone(address) and normalize_phone(address or "") not in demo_numbers()


# ------------------------------------------------------------------ 24-hour window
def _window_key(address: str) -> str:
    return f"anshin:wa-window:{hash_identity('whatsapp', address)}"


async def open_window(address: str) -> None:
    """The person wrote to us or called us just now."""
    await get_redis().set(_window_key(address), "1", ex=WINDOW_S)


async def window_open(address: str) -> bool:
    """False also when we do not know, for example after Redis lost its data."""
    return bool(await get_redis().get(_window_key(address)))


# ---------------------------------------------------------------------- requests
def _parameter(text: str) -> dict[str, str]:
    """Meta refuses line breaks, tabs and runs of spaces in a template's values."""
    return {"type": "text", "text": re.sub(r"\s+", " ", text).strip()[:MAX_PARAMETER]}


def booking_template(body: str) -> dict[str, Any] | None:
    """The approved template for a booking confirmation, filled from the text it replaces
    (``messages.yaml``, booking_confirmed): line 2 is patient and time, line 3 the doctor."""
    lines = body.split("\n")
    if not settings.whatsapp_booking_template or len(lines) != 4:
        return None
    lang = "kn" if re.search(r"[\u0c80-\u0cff]", body) else "en"
    if lang == "en" and re.search(r"[\u0900-\u097f]", body):
        lang = "hi"
    return {
        "type": "template",
        "template": {
            "name": settings.whatsapp_booking_template,
            "language": {"code": lang},
            "components": [
                {"type": "body", "parameters": [_parameter(lines[1]), _parameter(lines[2])]}
            ],
        },
    }


async def _content(address: str, template: str, body: str) -> dict[str, Any]:
    if template == "booking_confirmed" and not await window_open(address):
        if approved := booking_template(body):
            return approved
    return {"type": "text", "text": {"preview_url": False, "body": body[:MAX_TEXT]}}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=f"{settings.whatsapp_graph_url}/v{settings.whatsapp_cloud_api_version}",
        headers={"Authorization": f"Bearer {settings.whatsapp_token}"},
        timeout=settings.whatsapp_timeout_ms / 1000,
    )


def error_text(error: Any) -> str:
    """Meta's reason, short and without numbers: its texts can quote the recipient's."""
    if not isinstance(error, dict):
        return "no reason given"
    data = error.get("error_data")
    details = data.get("details") if isinstance(data, dict) else None
    text = str(details or error.get("message") or error.get("title") or "")
    return f"{error.get('code')}: {re.sub(r'[0-9]{5,}', '#', text)}"[:200]


async def _post(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        async with _client() as c:
            r = await c.post(
                f"/{settings.whatsapp_phone_number_id}/messages",
                json={"messaging_product": "whatsapp"} | payload,
            )
    except httpx.HTTPError as exc:
        raise SendError(f"Meta cannot be reached ({type(exc).__name__})", retry=True) from exc
    try:
        answer = r.json()
    except ValueError:
        answer = {}
    if r.is_success and isinstance(answer, dict):
        return answer
    error = answer.get("error") if isinstance(answer, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    if r.status_code == 401 or code in TOKEN_CODES:
        log.error("Meta refuses WHATSAPP_TOKEN (expired, or without permission): %s", code)
    retry = code in RETRY_CODES or (code is None and (r.status_code >= 500 or r.status_code == 429))
    raise SendError(f"Meta refused the message, {error_text(error)}", retry=retry)


async def send_row(row_id: str, address: str, template: str, body: str) -> str:
    """Hand one outbox row to Meta. Returns Meta's message id. "Accepted" is not
    "delivered": that comes later, in a status webhook, which carries ``row_id`` back."""
    to = {"to": normalize_phone(address)} if is_phone(address) else {"recipient": address}
    payload = to | await _content(address, template, body)
    answer = await _post(
        {"recipient_type": "individual", "biz_opaque_callback_data": row_id} | payload
    )
    messages = answer.get("messages") or [{}]
    return str(messages[0].get("id") or "")


async def mark_read(message_id: str) -> None:
    """Blue ticks and "typing..." while the answer is being made. Only for comfort."""
    try:
        await _post(
            {
                "status": "read",
                "message_id": message_id,
                "typing_indicator": {"type": "text"},
            }
        )
    except SendError as exc:
        log.info("could not mark a message as read: %s", exc)
