"""Output filter: runs on every sentence before TTS speaks it.

* Block diagnoses and medicine doses (the agent is a receptionist, not a clinician).
* Every fact must come from an approved hospital document (RAG). If there is no source,
  the agent says "I don't know, a person will call you" and opens a callback ticket.
* Never say what a test report contains (C-06): only "ready" or "not ready" is known.
* A price is always called an estimate, and the engine lets through only amounts that the
  billing system gave in this conversation (C-06).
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

# What a test report says: "your report is normal", "ರಿಪೋರ್ಟ್ ನಾರ್ಮಲ್ ಇದೆ", "रिपोर्ट नॉर्मल है".
REPORT_RESULT_PATTERN = re.compile(
    r"\b(reports?|results?|tests?|levels?|counts?)\b[^.?!]{0,40}"
    r"\b(is|are|was|were|shows?|looks?|came|come)\b[^.?!]{0,20}"
    r"\b(abnormal|normal(?!\s+(hours|working|timings?))|positive|negative|elevated|borderline|"
    r"high|low)\b"
    r"|\b(reports?|results?)\b[^.?!]{0,25}\b(is|are|looks?|came back|come back)\s+"
    r"((all|perfectly|completely|very)\s+)?(fine|good|clear|okay|ok|bad)\b"
    r"|(ರಿಪೋರ್ಟ್|ವರದಿ|ಫಲಿತಾಂಶ)[^.?!]{0,40}"
    r"(ನಾರ್ಮಲ್|ಅಸಹಜ|ಸಾಮಾನ್ಯವಾಗಿ(ದೆ|ವೆ)|ಪಾಸಿಟಿವ್|ನೆಗೆಟಿವ್|ಹೆಚ್ಚಾಗಿದೆ|ಕಡಿಮೆ\s?(ಇದೆ|ಯಾಗಿದೆ))"
    r"|(ರಿಪೋರ್ಟ್|ವರದಿ)\S*\s+(ಚೆನ್ನಾಗಿ|ಸರಿಯಾಗಿ|ಸರಿ\s)(ದೆ|ವೆ|ಇದೆ)"
    r"|(रिपोर्ट|नतीजे|नतीजा|परिणाम)[^।.?!]{0,40}"
    r"(नॉर्मल|असामान्य|सामान्य\s+(है|हैं|आई|आया|आए)|पॉज़िटिव|पॉजिटिव|नेगेटिव|निगेटिव)"
    r"|(रिपोर्ट|नतीजे|नतीजा)\s+((बिल्कुल|एकदम)\s+)?(ठीक|अच्छी|अच्छा|अच्छे|खराब|ख़राब)\s+(है|हैं|आई|आए)",
    re.IGNORECASE,
)

# Prices: an amount next to a currency or a word like "fee". A currency word alone counts too
# ("three hundred rupees"): such an amount cannot be checked. Next to a word like "fee" it needs
# three digits, so that "no charge for moving it to 10:30" is not a price.
_AMOUNT = r"(\d[\d,]*)"
_AMOUNTS = re.compile(
    rf"(?:₹|\brs\b\.?|\binr\b)\s?{_AMOUNT}"
    rf"|{_AMOUNT}(?:\.\d+)?\s?(?:₹|rs\b|inr\b|rupees?|ರೂಪಾಯಿ|ರೂ\.|रुपय|रुपए|रूपय|रु\.)"
    rf"|(?:\b(?:costs?|fees?|prices?|charges?)\b|ಶುಲ್ಕ|ವೆಚ್ಚ|फ़ीस|फीस|खर्च|शुल्क)\D{{0,20}}?"
    r"(\d{1,3}(?:,\d{2,3})+|\d{3,})",
    re.IGNORECASE,
)
_CURRENCY = re.compile(
    r"₹|\brs\b|\binr\b|\brupees?\b|ರೂಪಾಯಿ|ರೂ\.|रुपय|रुपए|रूपय|रु\.", re.IGNORECASE
)
_ESTIMATE = re.compile(r"estimat|ಅಂದಾಜು|अनुमान|अंदाज", re.IGNORECASE)
ESTIMATE_NOTE = {
    "en": "This is an estimate.",
    "kn": "ಇದು ಅಂದಾಜು ಮಾತ್ರ.",
    "hi": "यह सिर्फ़ एक अनुमान है।",
}

SAFE_FALLBACK = {
    "en": "I'm not able to answer that. A person from the hospital will call you.",
    "kn": "ಅದಕ್ಕೆ ನಾನು ಉತ್ತರಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ಆಸ್ಪತ್ರೆಯಿಂದ ಒಬ್ಬರು ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ.",
    "hi": "मैं इसका जवाब नहीं दे सकती। अस्पताल से कोई आपको कॉल करेगा।",
}


class FilterResult(BaseModel):
    allowed: bool
    text: str
    reason: str | None = None  # "dose" | "diagnosis" | "report_result" | "price" | "no_source"
    open_ticket: bool = False


def prices_in(sentence: str) -> frozenset[int] | None:
    """The amounts of money in a sentence, or ``None`` if it has no price. An empty set is a
    price that cannot be read as a number ("three hundred rupees")."""
    amounts = {
        int(next(g for g in m.groups() if g).replace(",", "")) for m in _AMOUNTS.finditer(sentence)
    }
    return frozenset(amounts) if amounts or _CURRENCY.search(sentence) else None


def filter_sentence(
    sentence: str,
    *,
    lang: str = "en",
    has_source: bool = True,
    quoted: frozenset[int] | None = None,
) -> FilterResult:
    """Regex pass on every sentence before it is spoken or sent (en/kn/hi). Facts get
    their source through the ``hospital_info`` tool (RAG); ``has_source=False`` lets a
    caller block a factual sentence that has none.

    ``quoted``: the amounts that billing gave in this conversation. The engine passes them for
    the LLM's sentences, and any other price is blocked. A quoted price without the word
    "estimate" gets a short note, so use ``text`` of the result, also when it is allowed.
    Without ``quoted`` (the voice agent's second pass) a price only needs that word."""
    fallback = SAFE_FALLBACK.get(lang, SAFE_FALLBACK["en"])
    if DOSE_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="dose", open_ticket=True)
    if DIAGNOSIS_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="diagnosis", open_ticket=True)
    if REPORT_RESULT_PATTERN.search(sentence):
        return FilterResult(allowed=False, text=fallback, reason="report_result", open_ticket=True)
    prices = prices_in(sentence)
    if prices is not None:
        named = bool(_ESTIMATE.search(sentence))
        known = named if quoted is None else bool(prices) and prices <= quoted
        if not known:
            return FilterResult(allowed=False, text=fallback, reason="price", open_ticket=True)
        if not named:
            sentence = f"{sentence} {ESTIMATE_NOTE.get(lang, ESTIMATE_NOTE['en'])}"
    if not has_source:
        return FilterResult(allowed=False, text=fallback, reason="no_source", open_ticket=True)
    return FilterResult(allowed=True, text=sentence)
