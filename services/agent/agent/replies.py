"""What the voice agent checks and tidies in a reply before it is spoken. OWNER: Role A.

The engine has already run its guards and output filter. This is about speech: no markdown, no
second greeting, nothing said twice, and above all **no "it is booked" that the hospital's
system has not confirmed** (``claims_booking``; the decision is in ``pipeline._run_engine``).
"""

from __future__ import annotations

import json
import re
import unicodedata

from anshin_core.llm import LLMMessage
from anshin_core.prompts import load_holding_line

from .lines import ONE_MOMENT

# ---------------------------------------------------------------------------- the caller
#: sounds that are not an answer. "Yes", "ok", "ಹೂಂ" and "हाँ" can be one, so they are not here.
FILLERS = frozenset(
    "hm hmm hmmm mm mmm mhm uh uhh um umm uhm er erm ah ahh "
    "हम्म हम्‌म उम्म अम्म ಹ್ಮ್ ಹ್ಮ ಹ್ಮ್ಮ್ ಉಮ್ ಮ್ಮ್".split()
)


def plain(text: str) -> str:
    """Typographic quotes as typed ones, so "can’t breathe" matches the safety phrases."""
    return text.replace("’", "'").replace("‘", "'").replace("`", "'").strip()


def words(text: str) -> list[str]:
    """The words, without punctuation (combining marks belong to Indian-language words)."""
    keep = (c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in text.lower())
    return "".join(keep).split()


def only_filler(text: str) -> bool:
    return all(w in FILLERS for w in words(text))


# ----------------------------------------------------------------------------- the reply
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_BULLET = re.compile(r"^\s*(?:#{1,6}|[-•*]|\d{1,2}[.)])\s+(?=\S)")
_MARKS = re.compile(r"[*_`#]+")
_PICTURES = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf\ufe0f]")


def speakable(sentence: str) -> str:
    """Without markdown and emoji, which text-to-speech reads out or stumbles over."""
    text = _PICTURES.sub("", _LINK.sub(r"\1", sentence))
    return " ".join(_MARKS.sub("", _BULLET.sub("", text)).split())


_GREETINGS = {
    ("hello",),
    ("hi",),
    ("hello", "there"),
    ("welcome",),
    ("ನಮಸ್ಕಾರ",),
    ("ನಮಸ್ತೆ",),
    ("नमस्ते",),
    ("नमस्कार",),
}
_RECORDED = re.compile(r"\bcall\b.*\brecorded\b|ಕರೆ.*ರೆಕಾರ್ಡ್|कॉल.*रिकॉर्ड", re.IGNORECASE)


def is_greeting(sentence: str) -> bool:
    return tuple(words(sentence)) in _GREETINGS


def is_recording_notice(sentence: str) -> bool:
    return bool(_RECORDED.search(sentence))


def vary_one_moment(text: str, lang: str, n: int) -> str:
    """The engine's "one moment please", not in the same words every time."""
    if text.strip() != load_holding_line("one_moment", lang).strip():
        return text
    lines = ONE_MOMENT.get(lang) or [text]
    return lines[n % len(lines)]


class ReplyTidy:
    """One reply, sentence by sentence. ``""`` means: don't say this one."""

    def __init__(self, *, greeted: bool, notice_given: bool) -> None:
        self.greeted = greeted
        self.notice_given = notice_given
        self.held = ""  # a second greeting: only said if the reply has nothing else
        self._seen: set[str] = set()

    def __call__(self, sentence: str) -> str:
        text = speakable(sentence)
        key = " ".join(words(text))
        if not key or key in self._seen:
            return ""
        first = not self._seen
        self._seen.add(key)
        if first and self.greeted and is_greeting(text):
            self.held = text
            return ""
        if self.notice_given and is_recording_notice(text):
            return ""
        return text


# ------------------------------------------------------------------------ booking claims
# "I've booked it": something was just done.
_DONE = re.compile(
    r"\b(?:i|we)(?:'ve| have)(?: \w+ly| now| just| already)? "
    r"(?:booked|confirmed|rescheduled|moved|shifted|changed|scheduled)\b"
    r"|\b(?:booked|rescheduled|moved|scheduled) (?:it|you|your|that|the|an|a)\b"
    r"|(?:बुक|कन्फर्म|पक्का|पक्की|शिफ्ट|रीशेड्यूल|फिक्स|तय|book|confirm|shift|reschedule)\s+"
    r"(?:कर\s+(?:दिया|दी|लिया|ली)|हो\s+(?:गया|गई|गयी|चुका|चुकी))"
    # "has been changed", not "will be changed"; "I changed the language" is no booking
    r"|^(?!.*भाषा).*बदल\s+(?:दिया|दी|गया|गई)(?!\s+जा)"
    r"|(?:ಬುಕ್|ಬುಕ್ಕಿಂಗ್|ಕನ್ಫರ್ಮ್|ಶಿಫ್ಟ್|ಫಿಕ್ಸ್|book|confirm|shift)\s*"
    r"(?:ಮಾಡಿದ್ದೀ|ಮಾಡಿದ್ದೇ|ಮಾಡಿದೆ|ಮಾಡಿಯಾಯ್ತು|ಮಾಡಲಾಗಿದೆ|ಆಯ್ತು|ಆಯಿತು|ಆಗೋಯ್ತು)"
    r"|ಬದಲಾಯಿಸಿದ್ದೀ|ಬದಲಾಯಿಸಿದ್ದೇ|ಬದಲಾಯಿಸಿದೆ|ಬದಲಾಯಿಸಲಾಗಿದೆ"
    r"|ನಿಗದಿ(?:\s*ಮಾಡಿದ್ದ|\s*ಮಾಡಲಾಗಿದೆ|ಪಡಿಸಿದ್ದ|ಪಡಿಸಲಾಗಿದೆ)",
    re.IGNORECASE,
)
# "Your appointment is booked": also true of one that existed before the call.
_STATE = re.compile(
    r"\b(?:is|are|it's|that's|you're|you are|all|now|been|got|done,?|great,?|okay,?|ok,?)"
    r"(?: now| all| successfully| also)* (?:booked|confirmed|rescheduled|scheduled|moved)\b"
    r"|\b(?:appointment|booking|visit)\b.*\b(?:been|is|now) (?:changed|shifted)\b"
    r"|^\W*(?:booked|confirmed|rescheduled)\b"
    r"|(?:बुक|कन्फर्म|पक्का|पक्की|तय|book|confirm|booked|confirmed)\s+(?:है|हैं)"
    r"|(?:ಬುಕ್|ಕನ್ಫರ್ಮ್|ಶಿಫ್ಟ್|ಫಿಕ್ಸ್|book|confirm|booked|confirmed)\s*ಆಗಿದೆ"
    r"|ಖಚಿತವಾಗಿದೆ|ಬದಲಾಗಿದೆ|ನಿಗದಿಯಾಗಿದೆ",
    re.IGNORECASE,
)
# "once it is booked", "not booked", "that time is already booked (by someone else)"
_NOT_A_CLAIM = re.compile(
    r"\b(?:not|never|once|if|when|until|before|after|unless|whether|as soon as)\b|n't\b"
    r"|\b(?:already|fully) booked\b|नहीं|अगर|होने पर|होते ही|होने के बाद|पहले से"
    r"|ಆದ ಮೇಲೆ|ಆದಮೇಲೆ|ಆದರೆ ಮಾತ್ರ|ಈಗಾಗಲೇ",
    re.IGNORECASE,
)


# "Your details are confirmed" is not about a booking ...
_OTHER = re.compile(
    r"\b(?:details?|identity|name|number|date of birth|birth|code|otp)\b"
    r"|जानकारी|पहचान|जन्म|नंबर|ಮಾಹಿತಿ|ಗುರುತು|ಜನ್ಮ|ನಂಬರ್",
    re.IGNORECASE,
)
# ... unless it says so
_BOOKING = re.compile(
    r"\b(?:appointment|booking|booked|slot|visit)\b|अपॉइंटमेंट|बुक|ಅಪಾಯಿಂಟ್|ಬುಕ್", re.IGNORECASE
)
# Anshin only speaks while no staff member is on the call, so this is never true when she
# says it. "I'm connecting you" is fine; "the nurse is on the line" is not.
_JOINED = re.compile(
    r"\b(?:nurse|doctor|person|someone|staff|front desk|receptionist)\b[^.?!]{0,30}"
    r"\b(?:has joined|have joined|is on the (?:line|call)|is with you|is here|has picked up)\b"
    r"|\byou(?:'re| are) (?:now )?(?:connected|through) (?:to|with)\b"
    r"|(?:नर्स|स्टाफ|स्टाफ़|डॉक्टर)[^।?!]{0,30}(?:जुड़ (?:गई|गए|गयी|चुक)|लाइन पर (?:है|हैं|आ गई|आ गए))"
    r"|(?:ನರ್ಸ್|ಸಿಬ್ಬಂದಿ|ಡಾಕ್ಟರ್)[^.?!]{0,30}(?:ಸೇರಿದ್ದಾರೆ|ಸೇರಿಕೊಂಡಿದ್ದಾರೆ|ಲೈನ್\u200c?ನಲ್ಲಿದ್ದಾರೆ|ಲೈನ್\u200c?ಗೆ ಬಂದಿದ್ದಾರೆ)",
    re.IGNORECASE,
)


def claims_staff_joined(sentence: str) -> bool:
    text = plain(sentence)
    asks = text.rstrip(' "').endswith("?")
    return not asks and not _NOT_A_CLAIM.search(text) and bool(_JOINED.search(text))


def claims_booking(sentence: str) -> str | None:
    """``"done"`` ("I've booked it"), ``"state"`` ("it is booked") or None. Patterns, not
    understanding: they are the second lock behind the system prompt and the tools."""
    text = plain(sentence)
    if text.rstrip(' "').endswith("?") or _NOT_A_CLAIM.search(text):
        return None
    if _OTHER.search(text) and not _BOOKING.search(text):
        return None
    if _DONE.search(text):
        return "done"
    return "state" if _STATE.search(text) else None


# ------------------------------------------------------------------------------- history
def tidy_history(history: list[LLMMessage]) -> None:
    """Every tool call directly followed by its results, which LLM providers insist on. An
    emergency acted on while a tool was running can put its own messages in between."""
    used: set[int] = set()
    out: list[LLMMessage] = []
    for i, m in enumerate(history):
        if m.role == "tool":
            continue  # placed with its call, below; a result without a call is dropped
        out.append(m)
        for c in m.tool_calls or []:
            for j in range(i + 1, len(history)):
                r = history[j]
                if j not in used and r.role == "tool" and r.tool_call_id == c["id"]:
                    used.add(j)
                    out.append(r)
                    break
            else:
                out.append(
                    LLMMessage(
                        role="tool",
                        tool_call_id=c["id"],
                        name=c["function"]["name"],
                        content=json.dumps({"error": "This was not finished."}),
                    )
                )
    history[:] = out
