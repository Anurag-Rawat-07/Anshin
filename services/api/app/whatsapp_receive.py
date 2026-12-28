"""A patient's real WhatsApp message -> one engine turn -> one reply (task B-05).

``on_message`` gets each item of ``value.messages[]`` after ``routers/whatsapp_webhook.py``
has checked Meta's signature. The turn is the same one the simulator uses; only the reply
takes another way out: through the outbox to Meta.

* Meta can send the same message twice: the message id is claimed in Redis first.
* Messages from one person are answered one after the other, in the order they came.
* The sender's number is the only thing we trust. The profile name is not used.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import Any
from weakref import WeakValueDictionary

from anshin_core.identity.hashing import hash_identity

from .db.session import SessionLocal
from .deps import get_redis
from .whatsapp_cloud import live, mark_read, open_window
from .whatsapp_turn import run_whatsapp_turn

log = logging.getLogger("anshin.whatsapp_receive")
SEEN_TTL_S = 7 * 24 * 3600  # Meta repeats a webhook it got no answer to for up to 7 days
MEDIA_REPLY_EVERY_S = 60  # ten photos at once get one answer
MEDIA = frozenset(
    {"audio", "image", "video", "document", "sticker", "location", "contacts", "unsupported"}
)
#: words that Kannada or Hindi in Latin letters does not use; two of them make it English
ENGLISH = frozenset(
    "i my me want can could you your please what when where how need have would move "
    "change tomorrow today thanks thank is are the".split()
)
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def message_lang(text: str) -> str | None:
    """The language a message is clearly written in. None: keep the chat's language (Kannada
    and Hindi are often written in Latin letters)."""
    if re.search(r"[\u0c80-\u0cff]", text):
        return "kn"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    return "en" if len(ENGLISH & set(re.findall(r"[a-z]+", text.lower()))) >= 2 else None


def message_text(message: dict[str, Any]) -> str | None:
    """What the person wrote, or the label of the button they pressed."""
    interactive = message.get("interactive")
    if isinstance(interactive, dict):
        choice = interactive.get("button_reply") or interactive.get("list_reply")
        text = choice.get("title") if isinstance(choice, dict) else None
    else:
        part, key = ("button", "text") if message.get("type") == "button" else ("text", "body")
        value = message.get(part)
        text = value.get(key) if isinstance(value, dict) else None
    return text.strip() or None if isinstance(text, str) else None


async def on_message(message: dict[str, Any]) -> str:
    """Never raises: the webhook has already answered Meta. Returns what was done."""
    ref = "?"
    try:
        message_id = str(message.get("id") or "")
        # ``from`` is missing when the person uses a WhatsApp username and hides the number
        address = str(message.get("from") or message.get("from_user_id") or "")
        ref = hashlib.sha256(message_id.encode()).hexdigest()[:32]
        status = await _receive(message, message_id, address, ref)
    except Exception:  # noqa: BLE001 - see above
        log.exception("WhatsApp message %s was NOT answered", ref)
        return "failed"
    log.info("WhatsApp message %s: %s", ref, status)
    return status


async def _receive(message: dict[str, Any], message_id: str, address: str, ref: str) -> str:
    if not live():
        return "off (key not set: WHATSAPP_TOKEN or WHATSAPP_PHONE_NUMBER_ID)"
    if not message_id or not address:
        return "no sender"
    sender = hash_identity("whatsapp", address)
    lock = _locks.setdefault(sender, asyncio.Lock())
    async with lock:
        if not await get_redis().set(f"anshin:wa-msg:{ref}", "1", nx=True, ex=SEEN_TTL_S):
            return "duplicate"
        await open_window(address)
        text = message_text(message)
        kind = str(message.get("type") or "")
        if text is None and kind not in MEDIA:
            return "ignored"  # a reaction, or a notice such as a changed number
        await mark_read(message_id)
        if text is None:
            first = await get_redis().set(
                f"anshin:wa-media:{sender}", "1", nx=True, ex=MEDIA_REPLY_EVERY_S
            )
            if not first:
                return "media, answered already"
        async with SessionLocal() as db:
            await run_whatsapp_turn(
                db,
                address,
                text or f"[{kind}]",
                message_lang(text) if text else None,
                reply_key=f"reply:{ref}",
                fixed_reply=None if text else "whatsapp_text_only",
            )
        return "answered" if text else "media"
