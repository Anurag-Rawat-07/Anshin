"""Demo script: a rule-based stand-in for the LLM when no LLM key is set.

With ``DEMO_SCRIPT=true`` (the default) a call or a WhatsApp chat still gets real replies
with no key, so anyone can try the demo and see what the product does once a key is added.

It keeps rule 1. Like the real model it only *proposes* reply text and tool calls. The
orchestrator runs every proposal through the same state machine, guards, tools, outbox and
output filter, so a booking made here is a real booking in the mock FHIR. Safety runs
before it is ever asked (chest pain goes to the duty nurse without it).

It understands a small, fixed set of requests in kn/hi/en (book, reschedule, token,
hospital timings), finds a date of birth or a slot choice in what the caller said, and asks
again when it can't. It reads the call context and never writes to it. Its lines are in
``prompts/demo_script.yaml``.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING, Any

import yaml

from ..journey.states import Channel, JourneyState
from ..prompts import DIR
from .base import LLMChunk, LLMMessage, ToolSpec

if TYPE_CHECKING:
    from ..tools.context import CallContext

LANGS = ("kn", "hi", "en")
DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯०१२३४५६७८९", "01234567890123456789")
#: a successful result of one of these closes the caller's current request
DONE_TOOLS = {"send_confirmation", "queue_status", "hospital_info", "create_callback"}

# Words are matched on whole words for Latin script ("*" = prefix) and as substrings for
# Kannada and Devanagari, where suffixes attach to the word.
INTENTS: list[tuple[str, list[str]]] = [
    (
        "reschedule",
        ["reschedul*", "change", "move", "shift", "postpone", "prepone"]
        + ["ಬದಲಾ", "ಬದಲಿ", "ಮುಂದೂಡ", "ರೀಶೆಡ್ಯೂಲ್", "बदल", "आगे कर", "रीशेड्यूल"],
    ),
    (
        "token",
        ["token*", "queue", "my turn", "ಟೋಕನ್", "ಸರದಿ", "टोकन", "बारी", "कतार"],
    ),
    (
        "info",
        ["timing*", "hours", "open", "opd time*", "visiting", "prepar*", "bring", "fasting"]
        + ["ಯಾವಾಗ ತೆರೆ", "ತೆರೆದಿರ", "ಭೇಟಿ ಸಮಯ", "ಏನು ತರ", "ಒಪಿಡಿ ಸಮಯ", "OPD ಸಮಯ"]
        + ["खुल", "कितने बजे", "टाइमिंग", "क्या लाना", "तैयारी", "OPD का समय"],
    ),
    (
        "book",
        ["book*", "appoint*", "check-up", "checkup", "check up", "consult*", "doctor"]
        + ["ಬುಕ್", "ಅಪಾಯಿಂಟ್", "ಡಾಕ್ಟರ್", "ತೋರಿಸ", "ಚೆಕಪ್", "ಚೆಕ್ ಅಪ್"]
        + ["बुक", "अपॉइंट", "डॉक्टर", "दिखा", "चेकअप", "चेक-अप"],
    ),
    (
        "bye",
        ["thank*", "bye", "that's all", "thats all", "nothing else"]
        + ["ಧನ್ಯವಾದ", "ಥ್ಯಾಂಕ್ಸ್", "ಸಾಕು", "ಬೇರೆ ಏನೂ ಇಲ್ಲ", "धन्यवाद", "शुक्रिया", "बस इतना"],
    ),
]
DEPARTMENTS: list[tuple[str, list[str]]] = [
    ("Rao", ["rao", "ರಾವ್", "राव"]),
    ("Patil", ["patil", "ಪಾಟೀಲ್", "पाटिल"]),
    ("Iyer", ["iyer", "ಅಯ್ಯರ್", "अय्यर"]),
    ("Shetty", ["shetty", "ಶೆಟ್ಟಿ", "शेट्टी"]),
    ("Cardiology", ["heart", "cardio*", "palpitation*", "ಹೃದಯ", "ಹಾರ್ಟ್", "दिल", "हृदय", "हार्ट"]),
    (
        "Diabetology",
        ["sugar", "diabet*", "ಸಕ್ಕರೆ", "ಶುಗರ್", "ಡಯಾಬಿಟ", "शुगर", "डायबिट", "मधुमेह"],
    ),
    (
        "Orthopaedics",
        ["knee", "bone*", "joint*", "back pain", "ortho*", "fracture"]
        + ["ಮಂಡಿ", "ಮೂಳೆ", "ಕೀಲು", "ಸೊಂಟ", "घुटन", "हड्डी", "जोड़"],
    ),
    (
        "General Medicine",
        ["bp", "blood pressure", "fever", "cough", "general*", "check-up", "checkup", "check up"]
        + ["ಬಿಪಿ", "ಜ್ವರ", "ಕೆಮ್ಮು", "ಚೆಕಪ್", "बीपी", "बुखार", "खांसी", "जनरल", "चेकअप"],
    ),
]
PARTS = [
    ("morning", ["morning", "ಬೆಳಿಗ್ಗೆ", "ಬೆಳಗ್ಗೆ", "सुबह"]),
    ("afternoon", ["afternoon", "ಮಧ್ಯಾಹ್ನ", "दोपहर"]),
    ("evening", ["evening", "ಸಂಜೆ", "शाम"]),
]
DAYS = [  # checked in this order: "day after tomorrow" before "tomorrow"
    (2, ["day after tomorrow", "ನಾಡಿದ್ದು", "परसों"]),
    (0, ["today", "ಇಂದು", "ಇವತ್ತು", "आज"]),
    (1, ["tomorrow", "ನಾಳೆ", "कल"]),
]
YES = ["yes", "yeah", "ok", "okay", "sure", "fine", "go ahead", "please do", "book it"]
YES += ["ಹೌದು", "ಸರಿ", "ಆಗಲಿ", "ಓಕೆ", "हाँ", "हां", "ठीक", "चलेगा"]
ORDINALS = [  # third before second before first ("second" must not read as "one")
    (2, ["third", "3rd", "ಮೂರನೆ", "ಮೂರನೇ", "तीसर"]),
    (1, ["second", "2nd", "ಎರಡನೇ", "ಎರಡನೆ", "दूसर"]),
    (0, ["first", "1st", "ಮೊದಲ", "ಒಂದನೇ", "पहल"]),
]
OTHER = ["another", "other", "different", "later", "none", "neither", "ಬೇರೆ", "कोई और", "दूसरा दिन"]

NUM_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
}
NUM_WORDS |= {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13,
    "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "oh": 0,
}  # fmt: skip
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70}
TENS |= {"eighty": 80, "ninety": 90, "twentieth": 20, "thirtieth": 30}


@lru_cache
def _lines() -> dict[str, dict[str, str]]:
    return yaml.safe_load((DIR / "demo_script.yaml").read_text(encoding="utf-8"))


def line(key: str, lang: str, **fields: Any) -> str:
    entry = _lines()[key]
    return (entry.get(lang) or entry["en"]).format(**fields)


# ------------------------------------------------------------------------ reading text


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().translate(DIGITS)).strip()


def _has(text: str, words: Iterable[str]) -> bool:
    for w in words:
        w = w.lower()
        if w.isascii():
            stem = w.rstrip("*")
            tail = "" if w.endswith("*") else r"(?![a-z])"
            if re.search(rf"(?<![a-z]){re.escape(stem)}{tail}", text):
                return True
        elif w in text:
            return True
    return False


def intent_of(text: str) -> str | None:
    t = _norm(text)
    return next((name for name, words in INTENTS if _has(t, words)), None)


def department_of(text: str) -> str | None:
    t = _norm(text)
    return next((dept for dept, words in DEPARTMENTS if _has(t, words)), None)


def part_of(text: str) -> str | None:
    t = _norm(text)
    return next((part for part, words in PARTS if _has(t, words)), None)


def day_of(text: str, today: date) -> date | None:
    from ..tools.common import WEEKDAYS

    t = _norm(text)
    for offset, words in DAYS:
        if _has(t, words):
            return today + timedelta(days=offset)
    for lang in LANGS:
        for i, name in enumerate(WEEKDAYS[lang]):
            if _has(t, [name]):
                return today + timedelta(days=(i - today.weekday()) % 7)
    return None


def _words_to_digits(text: str) -> str:
    """'fourteenth of march nineteen sixty two' -> '14 of march 1962' (spoken English)."""
    out: list[str] = []
    nums: list[int] = []

    def flush() -> None:
        if not nums:
            return
        i = 0
        while i < len(nums):
            if nums[i] in (19, 20) and i + 1 < len(nums) and 10 <= nums[i + 1] < 100:
                out.append(str(nums[i] * 100 + nums[i + 1]))  # nineteen sixty two
                i += 2
            else:
                out.append(str(nums[i]))
                i += 1
        nums.clear()

    tokens = re.split(r"[\s-]+", text)
    i = 0
    while i < len(tokens):
        tok = tokens[i].strip(",.")
        if tok == "thousand" and nums:  # two thousand (and) five
            base = nums.pop() * 1000
            j = i + 1
            if j < len(tokens) and tokens[j] == "and":
                j += 1
            rest = 0
            if j < len(tokens) and tokens[j].strip(",.") in TENS:
                rest, j = TENS[tokens[j].strip(",.")], j + 1
            if j < len(tokens) and tokens[j].strip(",.") in NUM_WORDS:
                rest, j = rest + NUM_WORDS[tokens[j].strip(",.")], j + 1
            flush()
            out.append(str(base + rest))
            i = j
            continue
        if tok in TENS:
            value = TENS[tok]
            if i + 1 < len(tokens) and tokens[i + 1].strip(",.") in NUM_WORDS:
                unit = NUM_WORDS[tokens[i + 1].strip(",.")]
                if 0 < unit < 10:
                    value += unit
                    i += 1
            nums.append(value)
        elif tok in NUM_WORDS:
            nums.append(NUM_WORDS[tok])
        else:
            flush()
            out.append(tokens[i])
        i += 1
    flush()
    return " ".join(out)


def _month_index() -> dict[str, int]:
    from ..tools.common import MONTHS

    idx: dict[str, int] = {}
    for lang in LANGS:
        for i, name in enumerate(MONTHS[lang].split()):
            idx[name.lower()] = i + 1
            if lang == "en":
                idx[name.lower()[:3]] = i + 1
    return idx


def find_dob(text: str, today: date | None = None) -> date | None:
    """A date of birth in what the caller said or typed, in any of the three languages."""
    today = today or date.today()
    plain = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", _norm(text))
    months = _month_index()
    names = "|".join(sorted((re.escape(n) for n in months), key=len, reverse=True))
    sep, rest = r"[\s./-]+", r"[^\s,\d]*"  # Indic month names take suffixes
    found: list[tuple[int, int, int]] = []  # (year, month, day)
    for t in (plain, _words_to_digits(plain)):
        for m in re.finditer(rf"\b(\d{{4}}){sep}(\d{{1,2}}){sep}(\d{{1,2}})\b", t):
            found.append((int(m[1]), int(m[2]), int(m[3])))
        for m in re.finditer(rf"\b(\d{{1,2}}){sep}(\d{{1,2}}){sep}(\d{{4}})\b", t):
            found.append((int(m[3]), int(m[2]), int(m[1])))
        for m in re.finditer(rf"\b(\d{{1,2}})\s*(?:of\s+)?({names}){rest}[\s,]+(\d{{4}})", t):
            found.append((int(m[3]), months[m[2]], int(m[1])))
        for m in re.finditer(rf"({names}){rest}\s+(\d{{1,2}})[\s,]+(\d{{4}})", t):
            found.append((int(m[3]), months[m[1]], int(m[2])))
    for y, mo, d in found:
        try:
            dob = date(y, mo, d)
        except ValueError:
            continue
        if 1900 <= y and dob < today:
            return dob
    return None


def choose(text: str, options: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Which offered slot the caller picked: by its time, its number or 'yes'."""
    from ..tools.common import IST

    raw = text
    t = _norm(text)
    if m := re.search(r"slot_id (\S+?)[.,)\s]", raw + " "):  # the keypad (STT failed)
        return next((o for o in options if o["slot_id"] == m[1]), None)
    times = [datetime.fromisoformat(o["start"]).astimezone(IST) for o in options]
    for m in re.finditer(r"\b(\d{1,2})[:.](\d{2})\b", t):
        h, mi = int(m[1]), int(m[2])
        for o, st in zip(options, times, strict=True):
            if st.hour % 12 == h % 12 and st.minute == mi:
                return o
    for m in re.finditer(r"\b(\d{1,2})\s*(?:o'? ?clock|am|pm|baje|बजे|ಗಂಟೆ)", t):
        hour = int(m[1]) % 12
        hits = [(o, st) for o, st in zip(options, times, strict=True) if st.hour % 12 == hour]
        if hits:  # "11 o'clock": 11:00 if offered, else the first time in that hour
            return next((o for o, st in hits if st.minute == 0), hits[0][0])
    if m := re.fullmatch(r"(?:option |number |no\.? )?([1-9])[.)]?", t):
        n = int(m[1]) - 1
        return options[n] if n < len(options) else None
    if m := re.search(r"\b(?:option|number)\s*([1-9])\b", t):
        n = int(m[1]) - 1
        return options[n] if n < len(options) else None
    for n, words in ORDINALS:
        if _has(t, words) and n < len(options):
            return options[n]
    if re.fullmatch(r"(?:the )?(one|two|three)(?: one)?", t):
        n = ["one", "two", "three"].index(t.replace("the ", "").split()[0])
        return options[n] if n < len(options) else None
    if _has(t, YES):
        return options[0]
    return None


# ------------------------------------------------------------------- reading the history


@dataclass
class ToolOutcome:
    name: str
    ok: bool
    data: dict[str, Any]
    reason: str = ""


def _outcome(m: LLMMessage) -> ToolOutcome:
    try:
        body = json.loads(m.content or "{}")
    except ValueError:
        body = {}
    if isinstance(body, dict) and set(body) == {"error"}:
        return ToolOutcome(m.name or "", False, {}, str(body["error"]))
    return ToolOutcome(m.name or "", True, body if isinstance(body, dict) else {})


def _outcomes(convo: Sequence[LLMMessage]) -> list[ToolOutcome]:
    return [_outcome(m) for m in convo if m.role == "tool"]


def _request(convo: Sequence[LLMMessage]) -> list[str]:
    """What the caller has said since their last request was finished."""
    texts: list[str] = []
    for m in convo:
        if m.role == "user":
            texts.append(m.content)
        elif m.role == "tool" and m.name in DONE_TOOLS and _outcome(m).ok:
            texts = []
    return texts


def _pending_offers(convo: Sequence[LLMMessage]) -> list[dict[str, Any]]:
    """The options of the last check_slots, unless something was booked since."""
    for m in reversed(convo):
        if m.role != "tool":
            continue
        out = _outcome(m)
        if out.name == "check_slots":
            return list(out.data.get("options") or []) if out.ok else []
        if out.name in ("book_slot", "reschedule", *DONE_TOOLS) and out.ok:
            return []
    return []


def _last_ok(convo: Sequence[LLMMessage], names: tuple[str, ...]) -> ToolOutcome | None:
    return next((o for o in reversed(_outcomes(convo)) if o.ok and o.name in names), None)


def _last_call_args(convo: Sequence[LLMMessage], name: str) -> dict[str, Any] | None:
    for m in reversed(convo):
        for c in (m.tool_calls or []) if m.role == "assistant" else []:
            fn = c.get("function") or {}
            if fn.get("name") == name:
                try:
                    return json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    return None
    return None


def _first_name(convo: Sequence[LLMMessage]) -> str:
    v = _last_ok(convo, ("verify_caller",))
    return str(v.data.get("first_name") or "") if v else ""


def _appointment_id(system: str) -> str | None:
    """The patient's next appointment, from the 'Right now' facts code wrote."""
    m = re.search(r"Upcoming appointments[^:]*:\s*`([^`]+)`", system)
    return m[1] if m else None


# ------------------------------------------------------------------------------ planning


@dataclass
class Plan:
    text: str = ""
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


class Planner:
    def __init__(self, ctx: CallContext, messages: Sequence[LLMMessage], allowed: set[str]):
        from ..tools.common import now_ist

        self.ctx = ctx
        self.lang = ctx.lang if ctx.lang in LANGS else "en"
        self.system = next((m.content for m in messages if m.role == "system"), "")
        self.convo = [m for m in messages if m.role != "system"]
        self.allowed = allowed
        self.today = now_ist().date()
        self.voice = ctx.channel is Channel.VOICE

    def say(self, key: str, **fields: Any) -> str:
        return line(key, self.lang, **fields)

    async def plan(self) -> Plan:
        if self.convo and self.convo[-1].role == "tool":
            return await self.after_tool(_outcome(self.convo[-1]))
        user = next((m.content for m in reversed(self.convo) if m.role == "user"), "")
        return await self.on_user(user)

    # ---------------------------------------------------------------- the caller spoke
    async def on_user(self, raw: str) -> Plan:
        ctx = self.ctx
        if ctx.journey.state is JourneyState.ESCALATED:
            return Plan(self.say("with_nurse"))
        intent = intent_of(raw) or intent_of(" ".join(_request(self.convo)))
        if self._last_assistant().endswith(self.say("move_q")) and _has(_norm(raw), YES):
            intent = "reschedule"  # "Would you like to move it?" "Yes."
        if not ctx.caller_verified:
            return self.before_verified(raw, intent)
        offers = _pending_offers(self.convo)
        if offers and self.allowed & {"book_slot", "reschedule"}:
            return await self.picking(raw, offers, intent)
        if intent == "token":
            return await self.token()
        if intent == "info" and "hospital_info" in self.allowed:
            return Plan("", [("hospital_info", {"question": raw})])
        if intent == "bye":
            return Plan(self.say("bye"))
        if intent == "reschedule":
            if not _appointment_id(self.system):
                return Plan(self.say("no_appointment"))
            if "check_slots" in self.allowed:
                return Plan("", [("check_slots", await self.search_args(raw))])
        state = ctx.journey.state
        if state is JourneyState.CONFIRM_WHATSAPP and (
            booked := _last_ok(self.convo, ("book_slot", "reschedule"))
        ):
            aid = booked.data["appointment_id"]
            args = {"template": "booking_confirmed", "appointment_id": aid}
            return Plan("", [("send_confirmation", args)])
        if state is JourneyState.REMIND_RESCHEDULE and intent == "book":
            return await self.already_booked("")
        asked = self._asked_department()
        wants = intent == "book" or department_of(raw) or day_of(raw, self.today) or part_of(raw)
        if "check_slots" in self.allowed and (
            wants or (asked and state is JourneyState.COLLECT_DETAILS)
        ):
            if not asked and not department_of(" ".join(_request(self.convo))):
                return Plan(self.say("which_department"))
            return Plan("", [("check_slots", await self.search_args(raw))])
        return Plan(self.say("not_understood"))

    async def already_booked(self, prefix: str) -> Plan:
        """REMIND_RESCHEDULE has one booked visit: offer to move it, never book a second."""
        appt = _appointment_id(self.system)
        when = await self._appointment_label(appt) if appt else None
        if not when:
            return Plan(f"{prefix} {self.say('no_appointment')}".strip())
        name = _first_name(self.convo)
        text = f"{self.say('already_booked', name=name, when=when)} {self.say('move_q')}"
        return Plan(f"{prefix} {text}".strip())

    def _last_assistant(self) -> str:
        return next((m.content or "" for m in reversed(self.convo) if m.role == "assistant"), "")

    def before_verified(self, raw: str, intent: str | None) -> Plan:
        if intent == "info" and "hospital_info" in self.allowed:
            return Plan("", [("hospital_info", {"question": raw})])
        if not self.ctx.caller_known:
            if any(o.name == "create_callback" and o.ok for o in _outcomes(self.convo)):
                return Plan(self.say("callback_waiting"))
            details = f"Caller's words: {raw[:200]}"
            args = {"reason": "new caller, number not on record", "details": details}
            return Plan(self.say("unknown_number"), [("create_callback", args)])
        if dob := find_dob(raw, self.today):
            return Plan("", [("verify_caller", {"method": "dob", "value": dob.isoformat()})])
        if intent == "bye":
            return Plan(self.say("bye"))
        asked = any(
            self.say(f"ask_dob_{k}") in (m.content or "")
            for k in ("book", "reschedule", "token")
            for m in self.convo
            if m.role == "assistant"
        )
        tried = any(o.name == "verify_caller" for o in _outcomes(self.convo))
        if intent in ("book", "reschedule", "token") and not (asked or tried):
            return Plan(self.say(f"ask_dob_{intent}"))
        if asked or tried or re.search(r"\d", _norm(raw)):
            return Plan(self.say("ask_dob_again"))
        return Plan(self.say("not_understood"))

    async def picking(self, raw: str, offers: list[dict[str, Any]], intent: str | None) -> Plan:
        pid = self.ctx.patient_id
        pick = choose(raw, offers)
        appt = _appointment_id(self.system)
        if pick is not None:
            if self.ctx.journey.state is JourneyState.REMIND_RESCHEDULE and appt:
                if "reschedule" in self.allowed:
                    args = {
                        "patient_id": pid,
                        "appointment_id": appt,
                        "new_slot_id": pick["slot_id"],
                    }
                    return Plan("", [("reschedule", args)])
            if "book_slot" in self.allowed:
                return Plan("", [("book_slot", {"patient_id": pid, "slot_id": pick["slot_id"]})])
        t = _norm(raw)
        if "check_slots" in self.allowed and (
            _has(t, OTHER) or day_of(raw, self.today) or part_of(raw) or department_of(raw)
        ):
            return Plan("", [("check_slots", await self.search_args(raw, fresh=True))])
        if intent == "bye":
            return Plan(self.say("bye"))
        return Plan(self.say("which_one" if self.voice else "which_one_text"))

    async def token(self) -> Plan:
        appt = _appointment_id(self.system)
        if not appt:
            return Plan(self.say("no_appointment"))
        if "queue_status" in self.allowed:
            return Plan("", [("queue_status", {"appointment_id": appt})])
        when = await self._appointment_label(appt)
        return Plan(self.say("token_not_today", when=when) if when else self.say("no_appointment"))

    async def search_args(self, raw: str, *, fresh: bool = False) -> dict[str, Any]:
        """check_slots filters from the current request; the latest words win."""
        texts = [raw] if fresh else [*reversed(_request(self.convo)), raw]
        args: dict[str, Any] = {}
        dept = next((d for t in texts if (d := department_of(t))), None)
        appt = _appointment_id(self.system)
        if (
            self.ctx.journey.state is JourneyState.REMIND_RESCHEDULE
            and appt
            and (prac := await self._appointment_doctor(appt))
        ):
            args["practitioner_id"] = prac  # moving a visit keeps the same doctor
        elif dept:
            args["department"] = dept
        else:
            args["department"] = "General Medicine"
        if day := next((d for t in texts if (d := day_of(t, self.today))), None):
            args["date_from"] = args["date_to"] = day.isoformat()
        if part := next((p for t in texts if (p := part_of(t))), None):
            args["part_of_day"] = part
        return args

    def _asked_department(self) -> bool:
        asked = (self.say("which_department"), self.say("ask_need"))
        return any(
            m.role == "assistant" and any(a in (m.content or "") for a in asked) for m in self.convo
        )

    async def _appointment(self, appointment_id: str) -> dict[str, Any] | None:
        from ..tools import fhir

        try:  # read only: the stand-in never changes anything itself
            return await fhir.appointment(self.ctx, appointment_id)
        except Exception:  # noqa: BLE001 - a fact we can't load is left out
            return None

    async def _appointment_doctor(self, appointment_id: str) -> str | None:
        appt = await self._appointment(appointment_id)
        return appt.get("practitioner_id") if appt else None

    async def _appointment_label(self, appointment_id: str) -> str | None:
        from ..tools.common import spoken_label

        appt = await self._appointment(appointment_id)
        return spoken_label(appt["start"], self.lang) if appt else None

    # --------------------------------------------------------------- a tool answered
    async def after_tool(self, out: ToolOutcome) -> Plan:
        handler = getattr(self, f"_after_{out.name}", None)
        if handler is None:
            return Plan(self.say("anything_else"))
        return await handler(out)

    async def _after_verify_caller(self, out: ToolOutcome) -> Plan:
        if out.ok:
            thanks = self.say("verified", name=str(out.data.get("first_name") or ""))
            request = " ".join(_request(self.convo))
            intent = intent_of(request)
            state = self.ctx.journey.state
            if state is JourneyState.ESCALATED:
                return Plan(f"{thanks} {self.say('with_nurse')}")
            if intent == "token":
                plan = await self.token()
                return Plan(f"{thanks} {plan.text}".strip(), plan.calls)
            if intent == "info" and "hospital_info" in self.allowed:
                return Plan(thanks, [("hospital_info", {"question": request})])
            if intent == "book" and state is JourneyState.REMIND_RESCHEDULE:
                return await self.already_booked(thanks)
            reschedule = intent == "reschedule" and _appointment_id(self.system)
            if intent == "reschedule" and not reschedule:
                return Plan(f"{thanks} {self.say('no_appointment')}")
            if "check_slots" in self.allowed and (reschedule or department_of(request)):
                return Plan(thanks, [("check_slots", await self.search_args(""))])
            return Plan(f"{thanks} {self.say('ask_need')}")
        reason = out.reason.lower()
        if "not on record" in reason:
            args = {
                "reason": "number not on record",
                "details": "demo script: DOB on unknown number",
            }
            return Plan(self.say("unknown_number"), [("create_callback", args)])
        if "stop asking" in reason or "too many" in reason:
            args = {
                "reason": "caller could not be verified",
                "details": "three wrong dates of birth",
            }
            return Plan(self.say("verify_give_up"), [("create_callback", args)])
        if "could not read" in reason:
            return Plan(self.say("ask_dob_again"))
        return Plan(self.say("dob_mismatch"))

    async def _after_check_slots(self, out: ToolOutcome) -> Plan:
        if not out.ok:
            return Plan(self.say("which_department"))
        options = list(out.data.get("options") or [])
        if options:
            return Plan(self._offer(options))
        args = _last_call_args(self.convo, "check_slots") or {}
        narrowed = args.get("date_from") or (args.get("part_of_day") not in (None, "any"))
        if narrowed:  # widen once: same doctor or department, any day and time
            wide = {k: v for k, v in args.items() if k in ("department", "practitioner_id")}
            return Plan(self.say("no_slots_widen"), [("check_slots", wide)])
        return Plan(self.say("no_slots"))

    def _offer(self, options: list[dict[str, Any]]) -> str:
        if not self.voice:
            rows = [f"{i}. {o['label']} · {o['doctor']}" for i, o in enumerate(options, 1)]
            return "\n".join([self.say("offer_list_intro"), *rows, self.say("offer_list_reply")])
        a = options[0]
        if len(options) == 1:
            return self.say("offer_one", doctor=a["doctor"], a=a["label"])
        b = options[1]
        if a["doctor"] == b["doctor"]:
            return self.say("offer_two", doctor=a["doctor"], a=a["label"], b=b["label"])
        return self.say(
            "offer_two_mixed", a=a["label"], doc_a=a["doctor"], b=b["label"], doc_b=b["doctor"]
        )

    async def _after_book_slot(self, out: ToolOutcome) -> Plan:
        if out.ok:
            args = {"template": "booking_confirmed", "appointment_id": out.data["appointment_id"]}
            if "send_confirmation" in self.allowed:
                return Plan("", [("send_confirmation", args)])
            return Plan(self._done_line(out, sent=False))
        reason = out.reason.lower()
        if "callback ticket" in reason or "do not say" in reason:
            return Plan(self.say("booking_failed_callback"))
        if "once more" in reason and (args := _last_call_args(self.convo, out.name)):
            return Plan(self.say("booking_retry"), [(out.name, args)])
        if "taken" in reason or "no longer free" in reason:
            args = _last_call_args(self.convo, "check_slots") or {"department": "General Medicine"}
            return Plan(self.say("slot_taken"), [("check_slots", args)])
        if "paused" in reason or "escalated" in reason:
            return Plan(self.say("with_nurse"))
        details = f"{out.name} refused: {out.reason[:200]}"
        return Plan(
            self.say("generic_error"),
            [("create_callback", {"reason": "demo script could not finish", "details": details})],
        )

    _after_reschedule = _after_book_slot

    def _done_line(self, booked: ToolOutcome, *, sent: bool) -> str:
        moved = booked.name == "reschedule"
        key = ("moved" if moved else "booked") + ("_sent" if sent else "")
        return self.say(
            key,
            name=_first_name(self.convo),
            when=booked.data.get("label") or "",
            doctor=booked.data.get("doctor") or "",
        )

    async def _after_send_confirmation(self, out: ToolOutcome) -> Plan:
        booked = _last_ok(self.convo, ("book_slot", "reschedule"))
        if booked is None:
            return Plan(self.say("anything_else"))
        return Plan(f"{self._done_line(booked, sent=out.ok)} {self.say('anything_else')}")

    async def _after_queue_status(self, out: ToolOutcome) -> Plan:
        if not out.ok:
            return Plan(self.say("token_unavailable"))
        d = out.data
        return Plan(
            self.say(
                "token",
                token=d.get("token"),
                now_serving=d.get("now_serving"),
                ahead=d.get("ahead"),
                leave_by=d.get("leave_by"),
            )
        )

    async def _after_hospital_info(self, out: ToolOutcome) -> Plan:
        passages = out.data.get("passages") or [] if out.ok else []
        if not passages:
            return Plan(self.say("info_unknown"))
        # The approved passage as written: its points, without headings or markdown.
        points = []
        for raw in str(passages[0].get("text") or "").splitlines():
            if raw.lstrip().startswith("#"):
                continue
            point = re.sub(r"\s+", " ", re.sub(r"^\s*[-•*]\s*|[*_`|>]+", "", raw)).strip()
            if point:
                points.append(point)
        answer = " ".join(points[: 2 if self.voice else 4])
        if not answer:
            return Plan(self.say("info_unknown"))
        return Plan(f"{answer} {self.say('anything_else')}")

    async def _after_create_callback(self, out: ToolOutcome) -> Plan:
        if not out.ok:
            return Plan(self.say("callback_failed"))
        return Plan(self.say("callback_done", within=out.data.get("within_minutes") or 60))

    async def _after_escalate(self, out: ToolOutcome) -> Plan:
        return Plan(self.say("with_nurse"))


# ---------------------------------------------------------------------------- provider


class ScriptedProvider:
    """The ``LLMProvider`` interface, answered by ``Planner`` instead of a model."""

    name = "demo_script"
    model = "scripted"

    def __init__(self, ctx: CallContext) -> None:
        self.ctx = ctx

    async def stream(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        temperature: float = 0.3,
    ) -> AsyncIterator[LLMChunk]:
        plan = await Planner(self.ctx, messages, {t.name for t in tools}).plan()
        if plan.text:
            yield LLMChunk(kind="text", text=plan.text, first_token_ms=0)
        for name, args in plan.calls:
            yield LLMChunk(
                kind="tool_call",
                tool_call_id=f"demo_{uuid.uuid4().hex[:10]}",
                tool_name=name,
                tool_args=args,
            )
        yield LLMChunk(kind="done", finish_reason="tool_calls" if plan.calls else "stop")

    async def aclose(self) -> None:
        return None


__all__ = ["Planner", "ScriptedProvider", "choose", "find_dob", "intent_of", "line"]
