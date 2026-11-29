"""Output filter: runs on every sentence before TTS speaks it.

* Block diagnoses and medicine doses (the agent is a receptionist, not a clinician).
* Every fact must come from an approved hospital document (RAG). If there is no source,
  the agent says "I don't know, a person will call you" and opens a callback ticket.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

# Doses: a number with a unit or a dosage form, in English, Kannada or Hindi
# ("500 mg", "2 tablets", "೫೦೦ ಮಿ.ಗ್ರಾಂ", "ಎರಡು ಮಾತ್ರೆ", "दो गोली", "10 ml").
_NUM = r"(\d+(\.\d+)?|[೦-೯]+|[०-९]+|one|two|three|half|ಒಂದು|ಎರಡು|ಮೂರು|ಅರ್ಧ|एक|दो|तीन|आधी?)"
_UNIT = (
    r"(mg|mcg|ml|g|units?|iu|tablets?|tabs?|capsules?|drops?|puffs?|"
    r"ಮಿ\.?\s?ಗ್ರಾಂ|ಮಿಲಿಗ್ರಾಂ|ಎಂ\.?ಜಿ|ಮಿ\.?\s?ಲೀ|ಮಾತ್ರೆ\w*|ಹನಿ\w*|"
    r"मि\.?\s?ग्रा\.?|मिलीग्राम|एमजी|मि\.?\s?ली\.?|गोलियाँ|गोलियां|गोली|कैप्सूल|बूँद\w*|बूंद\w*)"
)
DOSE_PATTERN = re.compile(rf"(?<!\w){_NUM}\s?{_UNIT}(?!\w)", re.IGNORECASE)
_ILLNESS = (
    r"(infection|migraine|flu|fever|diabetes|attack|stroke|allergy|viral|gastritis|asthma|"
    r"pneumonia|covid|dengue|typhoid|malaria|ulcer|an(a)?emia|thyroid|pressure|sugar|cancer|"
    r"angina|arrhythmia|cold|bronchitis|jaundice|hepatitis)"
)
# Diagnoses: telling the caller what illness they (or the patient) have.
DIAGNOSIS_PATTERN = re.compile(
    r"\b(you (probably|may|might|could|likely) have|(she|he|they) (probably|may|might|could) "
    r"have|it('s| is) (likely|probably) (a |an )?(\w+ )?" + _ILLNESS + r"|"
    r"sounds like (a |an )?(\w+ )?" + _ILLNESS + r"|diagnos\w*)"
    # Kannada: "... ಇರಬಹುದು" with an illness word, "ರೋಗನಿರ್ಣಯ" (diagnosis)
    r"|(ಕಾಯಿಲೆ|ರೋಗ|ಹೃದಯಾಘಾತ|ಸೋಂಕು|ಡಯಾಬಿಟಿಸ್|ಬಿಪಿ)\S*\s+(ಇರಬಹುದು|ಇದೆ ಅನಿಸುತ್ತೆ|ಇದೆ ಅನಿಸುತ್ತದೆ)|ರೋಗನಿರ್ಣಯ"
    # Hindi: "आपको ... हो सकता है" / "... की बीमारी है", "निदान" (diagnosis)
    r"|(आपको|उन्हें|इन्हें|मरीज़ को)\s+\S+(\s+\S+)?\s+(हो सकता|हो सकती|होने की संभावना)|निदान",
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
    """Regex pass on every sentence before it is spoken or sent (en/kn/hi). Facts get
    their source through the ``hospital_info`` tool (RAG); ``has_source=False`` lets a
    caller block a factual sentence that has none."""
    fallback = SAFE_FALLBACK.get(lang, SAFE_FALLBACK["en"])
    if DOSE_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="dose", open_ticket=True)
    if DIAGNOSIS_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="diagnosis", open_ticket=True)
    if not has_source:
        return FilterResult(allowed=False, text=fallback, reason="no_source", open_ticket=True)
    return FilterResult(allowed=True, text=sentence)
