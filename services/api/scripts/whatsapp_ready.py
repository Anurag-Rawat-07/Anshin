"""Is everything ready for a real WhatsApp call? Reads only: it changes nothing and calls nobody.

    docker compose exec -T api python - < services/api/scripts/whatsapp_ready.py
    (on the server: docker compose -f docker-compose.prod.yml exec -T api python - < ...)

Asks LiveKit, Meta, Sarvam (one spoken word, paid) and our own public
address. Prints names and answers, never a key. Exit code 0 only if nothing is missing.
"""

import asyncio
import os
import re
import sys

import httpx
from anshin_core.config import get_settings
from app.whatsapp_calls import missing_settings
from livekit import api as lk

s = get_settings()
problems = 0


def say(ok: bool | None, what: str, detail: str = "") -> None:
    global problems
    problems += ok is False
    mark = {True: "OK     ", False: "MISSING", None: "CHECK  "}[ok]
    print(f"{mark} {what}{': ' + detail if detail else ''}")


def hide(text: str) -> str:
    for secret in (s.whatsapp_token, s.livekit_api_key, s.livekit_api_secret, s.sarvam_api_key):
        text = text.replace(secret, "***") if secret else text
    return re.sub(r"\d{6,}", "#", text)[:200]


async def livekit() -> None:
    if not (s.livekit_url.startswith("wss://") and s.livekit_api_key and s.livekit_api_secret):
        return
    try:
        async with lk.LiveKitAPI(s.livekit_url, s.livekit_api_key, s.livekit_api_secret) as c:
            await c.room.list_rooms(lk.ListRoomsRequest())
            say(True, "LiveKit Cloud accepts our key")
            await c.connector.disconnect_whatsapp_call(
                lk.DisconnectWhatsAppCallRequest(
                    whatsapp_call_id="wacid.no-such-call",
                    disconnect_reason=lk.DisconnectWhatsAppCallRequest.USER_INITIATED,
                )
            )
    except lk.ServerError as exc:
        text = hide(f"{exc.code}: {exc.message}")
        if exc.code == "not_found":
            say(None, "LiveKit's WhatsApp connector answers", "only a real call proves it is on")
        else:
            say(False, "LiveKit", text)
    except Exception as exc:  # noqa: BLE001
        say(False, "LiveKit", type(exc).__name__)


async def meta(c: httpx.AsyncClient) -> None:
    if not (s.whatsapp_token and s.whatsapp_phone_number_id):
        return
    base = f"https://graph.facebook.com/v{s.whatsapp_cloud_api_version}"
    auth = {"Authorization": f"Bearer {s.whatsapp_token}"}
    try:
        r = await c.get(f"{base}/{s.whatsapp_phone_number_id}/settings", headers=auth)
    except httpx.HTTPError as exc:
        say(False, "Meta cannot be reached", type(exc).__name__)
        return
    if r.status_code != 200:
        error = (r.json().get("error") or {}) if "json" in r.headers.get("content-type", "") else {}
        text = hide(f"HTTP {r.status_code} {error.get('code', '')} {error.get('message', '')}")
        say(False, "Meta refuses our token or phone number id", text)
        return
    say(True, "Meta accepts our token and phone number id")
    status = (r.json().get("calling") or {}).get("status") or "not set"
    say(status == "ENABLED", "Calling is switched on for the number", f"status {status}")


async def webhook(c: httpx.AsyncClient) -> None:
    host = os.getenv("PUBLIC_HOST", "")
    if not (host and s.whatsapp_verify_token):
        say(None, "Public webhook address", "not checked (PUBLIC_HOST is not set here)")
        return
    ask = {"hub.mode": "subscribe", "hub.verify_token": s.whatsapp_verify_token}
    url = f"https://{host}/webhooks/whatsapp"
    try:
        r = await c.get(url, params=ask | {"hub.challenge": "4711"})
        say(r.status_code == 200 and r.text == "4711", f"{url} answers", f"HTTP {r.status_code}")
    except httpx.HTTPError as exc:
        say(False, f"{url} answers", type(exc).__name__)


async def speech() -> None:
    from anshin_core.speech import SarvamTTS

    tts = SarvamTTS(settings=s)
    try:
        await tts.audio("Hello.", lang="en")
        say(True, "Sarvam speaks (key and credits)")
    except Exception as exc:  # noqa: BLE001 - its log line above has Sarvam's reason
        say(False, "Sarvam speaks (key and credits)", hide(str(exc)))
    finally:
        await tts.aclose()


async def main() -> None:
    names = missing_settings(s)
    names += [
        n for n in ("WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN") if not getattr(s, n.lower())
    ]
    say(not names, "Settings", "not set: " + ", ".join(names) if names else "")
    async with httpx.AsyncClient(timeout=15) as c:
        await livekit()
        await meta(c)
        await webhook(c)
    await speech()
    say(
        None,
        "Meta's dashboard",
        "fields 'calls' and 'messages' subscribed? a payment method, if Meta asks for one?",
    )
    say(None, "Agents", "exactly one agent on this LiveKit project (stop it on the laptops)?")
    print("\nReady to try a call." if not problems else f"\n{problems} thing(s) missing.")


asyncio.run(main())
sys.exit(1 if problems else 0)
