"""Which department a visit goes to, from what the caller says it is for.

Callers do not know the departments, so Anshin asks for the reason of the visit and this fixed
list decides (not the LLM). It only sorts visits, like a front desk does: it names no illness.
Anything it does not know goes to General Medicine. An emergency never gets this far: the safety
rules check the caller's own words first, and ``check_slots`` checks the reason once more.
"""

from __future__ import annotations

import re
from collections.abc import Container, Iterable

GENERAL_MEDICINE = "General Medicine"

# Whole words for Latin script ("*" = prefix), substrings for Kannada and Devanagari, where
# endings attach to the word. The first department with a matching word wins.
REASONS: list[tuple[str, list[str]]] = [
    (
        "Cardiology",
        ["heart", "cardio*", "palpitation*", "ecg", "echo", "angio*"]
        + ["ಹೃದಯ", "ಹಾರ್ಟ್", "ಕಾರ್ಡಿಯಾ", "दिल", "हृदय", "हार्ट", "कार्डियो"],
    ),
    (
        "Diabetology",
        ["sugar", "diabet*", "insulin", "hba1c", "ಸಕ್ಕರೆ", "ಶುಗರ್", "ಡಯಾಬಿಟ", "ಮಧುಮೇಹ"]
        + ["शुगर", "डायबिट", "मधुमेह"],
    ),
    (
        "Orthopaedics",
        ["knee*", "bone*", "joint*", "back pain", "backache", "lower back", "ortho*"]
        + ["fracture*", "sprain*", "shoulder*", "neck pain", "hip", "ankle*", "wrist*", "elbow*"]
        + ["leg pain", "heel*", "spine", "arthritis"]
        + ["ಮಂಡಿ", "ಮೊಣಕಾಲು", "ಮೂಳೆ", "ಕೀಲು", "ಸೊಂಟ", "ಬೆನ್ನು", "ಭುಜ", "ಆರ್ಥೋ"]
        + ["घुटन", "हड्डी", "जोड़", "कमर", "पीठ", "कंधे", "कंधा", "मोच", "ऑर्थो"],
    ),
    (
        GENERAL_MEDICINE,
        ["bp", "blood pressure", "fever", "cough*", "cold", "general*"]
        + ["ಬಿಪಿ", "ಜ್ವರ", "ಕೆಮ್ಮು", "ಶೀತ", "ಜನರಲ್", "बीपी", "बुखार", "खांसी", "जुकाम", "जनरल"],
    ),
]
#: departments that a clinic can bring with its own list of doctors (the clinic setup page)
FIRST: list[tuple[str, list[str]]] = [
    (
        "Paediatrics",
        ["child*", "baby", "babies", "infant*", "newborn*", "kid", "kids", "paediatr*"]
        + ["pediatr*", "ಮಗು", "ಮಕ್ಕಳ", "बच्चा", "बच्चे", "बच्ची"],
    ),
    (
        "Gynaecology",
        ["pregnan*", "antenatal", "periods", "period pain", "menstrua*", "gynaec*", "gynec*"]
        + ["obstetric*"],
    ),
]
LAST: list[tuple[str, list[str]]] = [
    (
        "Dentistry",
        ["tooth*", "teeth", "gum", "gums", "dent*", "cavity", "braces", "root canal"]
        + ["ಹಲ್ಲು", "दांत", "दाँत"],
    ),
    (
        "Dermatology",
        ["skin", "rash*", "acne", "pimple*", "itch*", "hair fall", "hair loss", "dermat*"]
        + ["ಚರ್ಮ", "त्वचा"],
    ),
    ("ENT", ["ent", "ear", "ears", "earache", "nose", "sinus*", "throat", "tonsil*", "hearing"]),
    ("Ophthalmology", ["eye*", "vision", "eyesight", "ophthalm*", "ಕಣ್ಣ", "आंख", "आँख"]),
]
#: these say nothing about the department: "a routine check-up" with the heart doctor
CHECK_UP = ["check", "check-up*", "checkup*", "routine", "regular", "follow-up", "follow up"]
CHECK_UP += ["ಚೆಕಪ್", "चेकअप"]


def has_word(text: str, words: Iterable[str]) -> bool:
    """``text`` must be lower case."""
    for word in words:
        w = word.lower()
        if w.isascii():
            tail = "" if w.endswith("*") else r"(?![a-z])"
            if re.search(rf"(?<![a-z]){re.escape(w.rstrip('*'))}{tail}", text):
                return True
        elif w in text:
            return True
    return False


def _plain(reason: str | None) -> str:
    return re.sub(r"\s+", " ", (reason or "").lower()).strip()


def known_departments() -> list[str]:
    return [dept for dept, _ in (*FIRST, *REASONS, *LAST)]


def department_for(reason: str | None, here: Container[str] | None = None) -> str | None:
    """The department for a reason, or ``None`` if the list does not know it. ``here``: the
    departments that this hospital has; a reason for another one is then not known."""
    text = _plain(reason)
    lists = REASONS if here is None else [x for x in (*FIRST, *REASONS, *LAST) if x[0] in here]
    return next((dept for dept, words in lists if has_word(text, words)), None)


def only_a_check_up(reason: str | None) -> bool:
    """A reason that fits every department."""
    return department_for(reason) is None and has_word(_plain(reason), CHECK_UP)
