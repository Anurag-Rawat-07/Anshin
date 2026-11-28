"""Post-processing for Whisper output on Indic languages.

Stock Whisper is weak on Kannada: it often writes Kannada words in Devanagari script and
can fall into repetition loops ("ಕಿಕಿಕಿಕಿ..."). Both are cheap to repair:

* Devanagari -> Kannada: the two Unicode blocks are laid out in parallel (ISCII order),
  so a fixed offset maps letters and vowel signs. Unmapped characters are kept.
* Repetition: a unit of 1-6 characters repeated 4+ more times is cut to one copy.
"""

from __future__ import annotations

import re
import unicodedata

DEVANAGARI = range(0x0900, 0x0980)
KANNADA_OFFSET = 0x0C80 - 0x0900
DANDAS = {"।": ".", "॥": "."}
REPEAT = re.compile(r"(.{1,6}?)\1{4,}", re.S)


def _deva_to_kannada_char(ch: str) -> str:
    if ch in DANDAS:
        return DANDAS[ch]
    cp = ord(ch)
    if cp not in DEVANAGARI:
        return ch
    target = chr(cp + KANNADA_OFFSET)
    try:
        unicodedata.name(target)
    except ValueError:  # no Kannada equivalent assigned
        return ch
    return target


def has_devanagari(text: str) -> bool:
    return any(ord(c) in DEVANAGARI for c in text)


def to_kannada_script(text: str) -> str:
    return "".join(_deva_to_kannada_char(c) for c in text)


def trim_repetition(text: str) -> tuple[str, bool]:
    trimmed = REPEAT.sub(r"\1", text)
    return trimmed, trimmed != text


def fix(text: str, language: str) -> tuple[str, dict]:
    """Return cleaned text and flags describing what was changed."""
    flags = {"script_fixed": False, "repetition_trimmed": False}
    if language == "kn" and has_devanagari(text):
        text = to_kannada_script(text)
        flags["script_fixed"] = True
    text, flags["repetition_trimmed"] = trim_repetition(text)
    return text.strip(), flags
