"""Shared helpers for tool handlers: errors for the LLM, HTTP with config timeouts, dates."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone

import httpx

from ..config import get_settings
from .context import CallContext

# India has no DST; a fixed offset avoids depending on tzdata in slim images.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


class ToolError(Exception):
    """A refusal or failure whose ``reason`` goes back to the LLM unchanged."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def now_ist() -> datetime:
    return datetime.now(IST)


@asynccontextmanager
async def http(ctx: CallContext) -> AsyncIterator[httpx.AsyncClient]:
    """The context's shared client, or a short-lived one with the FHIR timeout."""
    if ctx.http is not None:
        yield ctx.http
        return
    timeout = get_settings().fhir_timeout_ms / 1000
    async with httpx.AsyncClient(timeout=timeout) as client:
        yield client


def store_of(ctx: CallContext):
    if ctx.store is None:
        raise ToolError("Patient records are not available on this channel yet.")
    return ctx.store


_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y")


def parse_date(value: str) -> date | None:
    """'1962-03-14', '14-03-1962', '14/3/1962', '14 March 1962' -> date."""
    v = re.sub(r"\s+", " ", value.strip().replace(",", " "))
    v = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", v, flags=re.IGNORECASE)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None


def parse_day(value: str | None, default: date) -> date:
    """A date the LLM passes for searches: ISO, or today / tomorrow."""
    if not value:
        return default
    v = value.strip().lower()
    today = now_ist().date()
    if v == "today":
        return today
    if v == "tomorrow":
        return today + timedelta(days=1)
    d = parse_date(value)
    if d is None:
        raise ToolError(f"Could not read the date '{value}'. Use YYYY-MM-DD.")
    return d


WEEKDAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "kn": ("ಸೋಮವಾರ", "ಮಂಗಳವಾರ", "ಬುಧವಾರ", "ಗುರುವಾರ", "ಶುಕ್ರವಾರ", "ಶನಿವಾರ", "ಭಾನುವಾರ"),
    "hi": ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
}
MONTHS = {
    "en": "January February March April May June July August September October November December",
    "kn": "ಜನವರಿ ಫೆಬ್ರವರಿ ಮಾರ್ಚ್ ಏಪ್ರಿಲ್ ಮೇ ಜೂನ್ ಜುಲೈ ಆಗಸ್ಟ್ ಸೆಪ್ಟೆಂಬರ್ ಅಕ್ಟೋಬರ್ ನವೆಂಬರ್ ಡಿಸೆಂಬರ್",
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
}
RELATIVE = {"en": ("today", "tomorrow"), "kn": ("ಇವತ್ತು", "ನಾಳೆ"), "hi": ("आज", "कल")}
# (hour limit, word): morning < 12, afternoon < 16, evening < 20, night
DAYPART = {
    "en": ((12, "morning"), (16, "afternoon"), (20, "evening"), (24, "night")),
    "kn": ((12, "ಬೆಳಿಗ್ಗೆ"), (16, "ಮಧ್ಯಾಹ್ನ"), (20, "ಸಂಜೆ"), (24, "ರಾತ್ರಿ")),
    "hi": ((12, "सुबह"), (16, "दोपहर"), (20, "शाम"), (24, "रात")),
}


def spoken_label(start: datetime, lang: str = "en") -> str:
    """How a slot is said, in the caller's language, so the model never has to translate
    dates: 'tomorrow, Monday 30 November, 9:30 morning' / 'ನಾಳೆ, ಸೋಮವಾರ 30 ನವೆಂಬರ್,
    ಬೆಳಿಗ್ಗೆ 9:30' / 'कल, सोमवार 30 नवंबर, सुबह 9:30'."""
    lang = lang if lang in WEEKDAYS else "en"
    t = start.astimezone(IST)
    day = f"{WEEKDAYS[lang][t.weekday()]} {t.day} {MONTHS[lang].split()[t.month - 1]}"
    offset = (t.date() - now_ist().date()).days
    if offset in (0, 1):
        day = f"{RELATIVE[lang][offset]}, {day}"
    part = next(word for limit, word in DAYPART[lang] if t.hour < limit)
    clock = f"{(t.hour - 1) % 12 + 1}:{t.minute:02d}"
    return f"{day}, {clock} {part}" if lang == "en" else f"{day}, {part} {clock}"
