"""WhatsApp voice calls through LiveKit Cloud's WhatsApp connector (task A-03, plan.md N13).

``on_call_event`` gets each call event that ``routers/whatsapp_webhook.py`` has checked against
Meta's signature, and tells LiveKit to accept or end the call. LiveKit carries the audio and puts
the caller in a room, which the agent joins by itself. No audio is handled here.

Meta's webhooks can arrive twice, late, or in the wrong order (``terminate`` before ``connect``),
so what happened to a call is kept in Redis:

* ``claim``     one ``connect`` is being handled or was accepted
* ``tried``     LiveKit was asked; if it did not answer in time it may still have the call
* ``accepted``  LiveKit accepted the call
* ``ended``     Meta said the call is over
* ``closed``    we told LiveKit so (a second time would be an error)

Whoever comes second, accept or terminate, sees the other's mark and ends the call.
The call id is only ever used hashed: Meta's ids can contain the caller's number.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from typing import Any

from anshin_core.identity.hashing import hash_identity, last4
from livekit import api as lk
from livekit.protocol.rtc import SessionDescription

from .deps import get_redis, settings
from .handoff_cases import remember_number
from .whatsapp_cloud import open_window

log = logging.getLogger("anshin.whatsapp_calls")
STATE_TTL_S = 3600
TIMEOUT_S = 10.0  # the caller's phone stops ringing 30 to 60 s after Meta's event
TRIES = 3
RETRY_AFTER_S = 1.0
TOO_LATE_S = 60  # a ``connect`` this old is a caller who has long given up
META_VERSIONS = ("23.0", "24.0", "25.0", "26.0", "27.0")  # what the connector supports


def missing_settings(s: Any = settings) -> list[str]:
    """What still has to be set before a WhatsApp call can be answered. Names, never values."""
    out = [] if s.whatsapp_connector_enabled else ["WHATSAPP_CONNECTOR_ENABLED"]
    if not s.livekit_url.startswith("wss://"):  # the connector exists only on LiveKit Cloud
        out.append("LIVEKIT_URL (wss://)")
    for name in (
        "livekit_api_key",
        "livekit_api_secret",
        "whatsapp_token",
        "whatsapp_phone_number_id",
    ):
        if not getattr(s, name):
            out.append(name.upper())
    if s.whatsapp_cloud_api_version not in META_VERSIONS:
        out.append(f"WHATSAPP_CLOUD_API_VERSION ({META_VERSIONS[0]} to {META_VERSIONS[-1]})")
    return out


async def on_call_event(call: dict[str, Any], contacts: list[Any]) -> str:
    """One item of ``value.calls[]`` with ``value.contacts``. Never raises: a call that cannot
    be answered must not fail the webhook. Returns what was done (for the log and the tests)."""
    ref = "?"
    try:
        call_id, event = str(call.get("id") or ""), str(call.get("event") or "").lower()
        ref = call_ref(call_id)
        if missing := missing_settings():
            log.warning("WhatsApp call %s not answered. Not set: %s", ref, ", ".join(missing))
            return "off"
        if not call_id:
            status = "no_id"
        elif event == "terminate":
            status = await _terminate(call_id, ref)
        elif event == "connect" and call.get("direction") != "BUSINESS_INITIATED":
            status = await _connect(call_id, ref, call, contacts)
        else:
            status = "ignored"
    except Exception as exc:  # noqa: BLE001 - see above
        log.error("WhatsApp call %s failed: %s", ref, reason(exc))
        return "failed"
    log.info("WhatsApp call %s: %s", ref, status)
    return status


def call_ref(call_id: str) -> str:
    return hashlib.sha256(call_id.encode()).hexdigest()[:20]


def reason(exc: Exception) -> str:
    """Enough to see why, without the caller's number or our token (errors can quote them)."""
    if not isinstance(exc, lk.ServerError):
        return type(exc).__name__
    text = str(exc.message)
    if settings.whatsapp_token:
        text = text.replace(settings.whatsapp_token, "***")
    return f"LiveKit {exc.code}: " + re.sub(r"\d{5,}", "#", text)[:200]


def too_late(call: dict[str, Any]) -> bool:
    """Meta sends the time in Unix seconds, as a string. Without a usable one: not late."""
    try:
        return time.time() - int(call.get("timestamp") or "") > TOO_LATE_S
    except (TypeError, ValueError):
        return False


def caller_number(call: dict[str, Any], contacts: list[Any]) -> str | None:
    """Meta may leave the number out; the call is then from an unknown caller."""
    ids = [call.get("from"), *(c.get("wa_id") for c in contacts if isinstance(c, dict))]
    return next((str(n) for n in ids if n), None)


def caller_metadata(call: dict[str, Any], contacts: list[Any]) -> str:
    """What the agent and the nurse page get to know: the number's hash and last 4 digits."""
    number = caller_number(call, contacts)
    meta = {"channel": "whatsapp", "lang": "kn"}
    if number:
        meta["caller_hash"] = hash_identity("phone", number, salt=settings.identity_hash_salt)
        meta["caller_masked"] = f"WhatsApp ••••{last4(number)}"
    return json.dumps(meta, ensure_ascii=False)


def _livekit() -> lk.LiveKitAPI:
    return lk.LiveKitAPI(
        settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret
    )


def _key(ref: str, what: str) -> str:
    return f"anshin:wa-call:{ref}:{what}"


async def _mark(ref: str, what: str) -> bool:
    """False if it was marked already."""
    return bool(await get_redis().set(_key(ref, what), "1", nx=True, ex=STATE_TTL_S))


async def _is(ref: str, what: str) -> bool:
    return bool(await get_redis().get(_key(ref, what)))


async def _connect(call_id: str, ref: str, call: dict[str, Any], contacts: list[Any]) -> str:
    session = call.get("session")
    sdp = session.get("sdp") if isinstance(session, dict) else None
    if not isinstance(sdp, str) or not sdp or session.get("sdp_type") != "offer":
        return "no_offer"
    if await _is(ref, "ended"):
        return "already_ended"
    if too_late(call):
        return "too_late"
    if not await _mark(ref, "claim"):
        return "duplicate"
    await _mark(ref, "tried")
    room = f"anshin-wa-{ref}"
    if number := caller_number(call, contacts):
        await open_window(number)  # a call lets us write to them, also if it is not answered
        await remember_number(room, number)  # so that staff can call back
    request = lk.AcceptWhatsAppCallRequest(
        whatsapp_phone_number_id=settings.whatsapp_phone_number_id,
        whatsapp_api_key=settings.whatsapp_token,
        whatsapp_cloud_api_version=settings.whatsapp_cloud_api_version,
        whatsapp_call_id=call_id,
        sdp=SessionDescription(type="offer", sdp=sdp),
        room_name=room,
        # never the default, which is the caller's phone number; the nurse's page finds the
        # caller by the "caller" prefix
        participant_identity=f"caller-wa-{ref[:12]}",
        participant_name="WhatsApp caller",
        participant_metadata=caller_metadata(call, contacts),
        # The agent joins the new room by itself; the connector picks up when it is there.
        wait_until_answered=False,
    )
    try:
        if not await _accept(request, ref):
            return "ended_before_accepted"
    except Exception:
        await get_redis().delete(_key(ref, "claim"))  # the same event may come again
        if await _is(ref, "ended"):
            await _end_if_open(call_id, ref)
        raise
    await _mark(ref, "accepted")
    if await _is(ref, "ended"):  # hung up while we were accepting
        await _disconnect(call_id, ref)
        return "ended_while_accepting"
    return "accepted"


async def _accept(request: lk.AcceptWhatsAppCallRequest, ref: str) -> bool:
    """Meta has its answer already and will not send the event again, so a failure that may
    pass is tried again here. False if the caller hung up in the meantime."""
    for n in range(1, TRIES + 1):
        try:
            async with _livekit() as client:
                await client.connector.accept_whatsapp_call(request, timeout=TIMEOUT_S)
            return True
        except Exception as exc:
            refused = isinstance(exc, lk.ServerError) and exc.status < 500 and exc.status != 429
            if refused or n == TRIES:
                raise
            log.warning("WhatsApp call %s, try %d: %s", ref, n, reason(exc))
        await asyncio.sleep(RETRY_AFTER_S * n)
        if await _is(ref, "ended"):
            await _end_if_open(request.whatsapp_call_id, ref)
            return False
    return False


async def _terminate(call_id: str, ref: str) -> str:
    await _mark(ref, "ended")
    if not await _is(ref, "accepted"):
        # Being accepted right now (then _connect sees "ended"), or never connected, or the
        # request failed on our side only.
        if await _is(ref, "tried") and not await _is(ref, "claim"):
            await _end_if_open(call_id, ref)
        return "recorded"
    return "ended" if await _disconnect(call_id, ref) else "duplicate"


async def _end_if_open(call_id: str, ref: str) -> None:
    """An accept request failed for us (a timeout), but LiveKit may have the call."""
    try:
        await _disconnect(call_id, ref)
    except Exception as exc:  # noqa: BLE001 - most likely there is no such call
        log.info("nothing to end for WhatsApp call %s: %s", ref, reason(exc))


async def _disconnect(call_id: str, ref: str) -> bool:
    if not await _mark(ref, "closed"):
        return False
    request = lk.DisconnectWhatsAppCallRequest(
        whatsapp_call_id=call_id,
        disconnect_reason=lk.DisconnectWhatsAppCallRequest.USER_INITIATED,
    )
    try:
        async with _livekit() as client:
            await asyncio.wait_for(client.connector.disconnect_whatsapp_call(request), TIMEOUT_S)
    except Exception:
        await get_redis().delete(_key(ref, "closed"))  # a later terminate may work
        raise
    return True
