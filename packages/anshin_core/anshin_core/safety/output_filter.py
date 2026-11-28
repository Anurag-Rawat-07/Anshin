"""Output filter: runs on every sentence before TTS speaks it.

* Block diagnoses and medicine doses (the agent is a receptionist, not a clinician).
* Every fact must come from an approved hospital document (RAG). If there is no source,
  the agent says "I don't know, a person will call you" and opens a callback ticket.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

DOSE_PATTERN = re.compile(
    r"\b\d+(\.\d+)?\s?(mg|mcg|ml|g|units?|iu|tablets?|tabs?|capsules?|drops?)\b", re.IGNORECASE
)
DIAGNOSIS_PATTERN = re.compile(
    r"\b(you (probably |may |might )?have|it('s| is) (likely|probably)|sounds like|diagnos)",
    re.IGNORECASE,
)

SAFE_FALLBACK = {
    "en": "I'm not able to answer that. A person from the hospital will call you.",
    "kn": "ಅದಕ್ಕೆ ನಾನು ಉತ್ತರಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ಆಸ್ಪತ್ರೆಯಿಂದ ಒಬ್ಬರು ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ.",
    "hi": "मैं इसका जवाब नहीं दे सकती। अस्पताल से कोई आपको कॉल करेगा।",
}


class FilterResult(BaseModel):
    allowed: bool
    text: str
    reason: str | None = None  # "dose" | "diagnosis" | "no_source"
    open_ticket: bool = False


def filter_sentence(sentence: str, *, lang: str = "en", has_source: bool = True) -> FilterResult:
    """Cheap regex pass. TODO(anurag): add a multilingual check (kn/hi doses, diagnosis
    phrasing) and wire ``has_source`` from rag.retrieve for factual sentences.
    """
    fallback = SAFE_FALLBACK.get(lang, SAFE_FALLBACK["en"])
    if DOSE_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="dose", open_ticket=True)
    if DIAGNOSIS_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="diagnosis", open_ticket=True)
    if not has_source:
        return FilterResult(allowed=False, text=fallback, reason="no_source", open_ticket=True)
    return FilterResult(allowed=True, text=sentence)
