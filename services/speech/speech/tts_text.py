"""Text clean-up before speech synthesis, per language.

The voices read only the letters they were trained on. The SYSPIN voices have no digits at
all, and the Kannada and Hindi ones no Latin letters, so without this step "9:30" and
"Dr. Ananya Rao" would simply be skipped. Here:

* times and numbers become words ("9:30" -> "ಒಂಬತ್ತೂವರೆ ಗಂಟೆ", "साढ़े नौ बजे",
  "nine thirty"), and English dates read naturally ("1 December" -> "the first of December");
* in Kannada and Hindi text, Latin words (doctors' names, departments, "WhatsApp", "OPD")
  are written in the voice's own script: from a small lexicon of the words Anshin says,
  else by a simple phonetic transliteration;
* symbols with no sound (·, emoji) are dropped or read as pauses.

Pure functions, no models: safe to call for every engine.
"""

from __future__ import annotations

import re

# ----------------------------------------------------------------------------- numbers

_EN_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_EN_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_EN_ORD = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
    "nine": "ninth", "twelve": "twelfth",
}  # fmt: skip

_HI_0_100 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह "
    "अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस "
    "इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस "
    "तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन "
    "चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ "
    "अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर "
    "उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे "
    "इक्यानबे बानबे तिरानबे चौरानबे पंचानबे छियानबे सत्तानबे अट्ठानबे निन्यानबे सौ"
).split()

_KN_ONES = "ಸೊನ್ನೆ ಒಂದು ಎರಡು ಮೂರು ನಾಲ್ಕು ಐದು ಆರು ಏಳು ಎಂಟು ಒಂಬತ್ತು".split()
_KN_TEENS = (
    "ಹತ್ತು ಹನ್ನೊಂದು ಹನ್ನೆರಡು ಹದಿಮೂರು ಹದಿನಾಲ್ಕು ಹದಿನೈದು ಹದಿನಾರು ಹದಿನೇಳು ಹದಿನೆಂಟು " "ಹತ್ತೊಂಬತ್ತು"
).split()
_KN_TENS = "_ _ ಇಪ್ಪತ್ತು ಮೂವತ್ತು ನಲವತ್ತು ಐವತ್ತು ಅರವತ್ತು ಎಪ್ಪತ್ತು ಎಂಬತ್ತು ತೊಂಬತ್ತು".split()
_KN_HUNDREDS = "_ ನೂರು ಇನ್ನೂರು ಮುನ್ನೂರು ನಾನೂರು ಐನೂರು ಆರುನೂರು ಏಳುನೂರು ಎಂಟುನೂರು ಒಂಬೈನೂರು".split()
# An initial vowel joins the word before it as a vowel sign: ಇಪ್ಪತ್ತ + ಒಂದು -> ಇಪ್ಪತ್ತೊಂದು
_KN_SIGN = {"ಒ": "ೊ", "ಎ": "ೆ", "ಐ": "ೈ", "ಆ": "ಾ", "ಏ": "ೇ", "ಅ": ""}


def _en(n: int) -> str:
    if n < 20:
        return _EN_ONES[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _EN_TENS[tens] + (f" {_EN_ONES[unit]}" if unit else "")
    if n < 1000:
        h, rest = divmod(n, 100)
        return f"{_EN_ONES[h]} hundred" + (f" and {_en(rest)}" if rest else "")
    return " ".join(_EN_ONES[int(d)] for d in str(n))


def _en_ordinal(n: int) -> str:
    words = _en(n).split()
    last = words[-1]
    if last in _EN_ORD:
        words[-1] = _EN_ORD[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def _hi(n: int) -> str:
    if n <= 100:
        return _HI_0_100[n]
    if n < 1000:
        h, rest = divmod(n, 100)
        return f"{_HI_0_100[h]} सौ" + (f" {_HI_0_100[rest]}" if rest else "")
    return " ".join(_HI_0_100[int(d)] for d in str(n))


def _kn(n: int) -> str:
    if n < 10:
        return _KN_ONES[n]
    if n < 20:
        return _KN_TEENS[n - 10]
    if n < 100:
        tens, unit = divmod(n, 10)
        word = _KN_TENS[tens]
        if not unit:
            return word
        stem, u = word[:-1], _KN_ONES[unit]  # drop the final ು
        return stem + _KN_SIGN[u[0]] + u[1:] if u[0] in _KN_SIGN else stem + u
    if n < 1000:
        h, rest = divmod(n, 100)
        word = _KN_HUNDREDS[h]
        return f"{word[:-1]} {_kn(rest)}" if rest else word
    return " ".join(_KN_ONES[int(d)] for d in str(n))


NUMBER = {"en": _en, "hi": _hi, "kn": _kn}


def _time_en(h: int, m: int) -> str:
    hour = h % 12 or 12
    if m == 0:
        return f"{_en(hour)} o'clock"
    return f"{_en(hour)} {'oh ' + _en(m) if m < 10 else _en(m)}"


def _time_hi(h: int, m: int) -> str:
    hour = h % 12 or 12
    if m == 0:
        return f"{_hi(hour)} बजे"
    if m == 30:
        return {1: "डेढ़ बजे", 2: "ढाई बजे"}.get(hour, f"साढ़े {_hi(hour)} बजे")
    if m == 15:
        return f"सवा {_hi(hour)} बजे"
    if m == 45:
        return f"पौने {_hi(hour % 12 + 1)} बजे"
    return f"{_hi(hour)} बजकर {_hi(m)} मिनट"


def _time_kn(h: int, m: int) -> str:
    hour = h % 12 or 12
    if m == 0:
        return f"{_kn(hour)} ಗಂಟೆ"
    if m == 30:  # ಒಂಬತ್ತು -> ಒಂಬತ್ತೂವರೆ
        return f"{_kn(hour)[:-1]}ೂವರೆ ಗಂಟೆ"
    return f"{_kn(hour)} ಗಂಟೆ {_kn(m)} ನಿಮಿಷ"


TIME = {"en": _time_en, "hi": _time_hi, "kn": _time_kn}
_MONTHS_EN = "January|February|March|April|May|June|July|August|September|October|November|December"
_PART_EN = {"morning": "in the morning", "afternoon": "in the afternoon"}
_PART_EN |= {"evening": "in the evening", "night": "at night"}


def numbers_to_words(text: str, lang: str) -> str:
    t = text
    if lang == "en":
        # "9:00 morning" -> "nine o'clock in the morning"; "1 December" -> "the first of December"
        t = re.sub(
            r"\b(\d{1,2}):(\d{2})\s+(morning|afternoon|evening|night)\b",
            lambda m: f"{_time_en(int(m[1]), int(m[2]))} {_PART_EN[m[3]]}",
            t,
        )
        t = re.sub(
            rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTHS_EN})\b",
            lambda m: f"the {_en_ordinal(int(m[1]))} of {m[2]}",
            t,
        )
        t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: _en_ordinal(int(m[1])), t)
    if lang == "kn":
        # ordinals and case endings join the number: 9ನೇ -> ಒಂಬತ್ತನೇ (not ಒಂಬತ್ತುನೇ)
        t = re.sub(r"(\d+)ನೇ", lambda m: f"{_kn(int(m[1])).removesuffix('ು')}ನೇ", t)
    # digit lookarounds, not \b: "9:50ಕ್ಕೆ" has no word boundary before the Kannada ending
    time_re = r"(?<![\d.:])(\d{1,2})[:.](\d{2})(?![\d])"
    t = re.sub(time_re, lambda m: TIME[lang](int(m[1]), int(m[2])), t)
    t = re.sub(r"\d+", lambda m: NUMBER[lang](int(m[0])), t)
    if lang == "kn":
        t = t.replace("ಗಂಟೆಕ್ಕೆ", "ಗಂಟೆಗೆ")  # "{leave_by}ಕ್ಕೆ" after an on-the-hour time
    return t


# ---------------------------------------------------------------------- Latin -> script

# Words Anshin says inside Kannada and Hindi sentences: (Kannada, Hindi).
LEXICON: dict[str, tuple[str, str]] = {
    "dr": ("ಡಾಕ್ಟರ್", "डॉक्टर"),
    "doctor": ("ಡಾಕ್ಟರ್", "डॉक्टर"),
    "ananya": ("ಅನನ್ಯಾ", "अनन्या"),
    "rao": ("ರಾವ್", "राव"),
    "suresh": ("ಸುರೇಶ್", "सुरेश"),
    "patil": ("ಪಾಟೀಲ್", "पाटिल"),
    "meera": ("ಮೀರಾ", "मीरा"),
    "iyer": ("ಅಯ್ಯರ್", "अय्यर"),
    "kavitha": ("ಕವಿತಾ", "कविता"),
    "shetty": ("ಶೆಟ್ಟಿ", "शेट्टी"),
    "lakshmi": ("ಲಕ್ಷ್ಮಿ", "लक्ष्मी"),
    "murthy": ("ಮೂರ್ತಿ", "मूर्ति"),
    "ravi": ("ರವಿ", "रवि"),
    "farhan": ("ಫರ್ಹಾನ್", "फ़रहान"),
    "sheikh": ("ಶೇಖ್", "शेख़"),
    "asha": ("ಆಶಾ", "आशा"),
    "verma": ("ವರ್ಮಾ", "वर्मा"),
    "nair": ("ನಾಯರ್", "नायर"),
    "mohan": ("ಮೋಹನ್", "मोहन"),
    "gowda": ("ಗೌಡ", "गौड़ा"),
    "priya": ("ಪ್ರಿಯಾ", "प्रिया"),
    "anshin": ("ಅನ್ಶಿನ್", "अंशिन"),
    "general": ("ಜನರಲ್", "जनरल"),
    "medicine": ("ಮೆಡಿಸಿನ್", "मेडिसिन"),
    "cardiology": ("ಕಾರ್ಡಿಯಾಲಜಿ", "कार्डियोलॉजी"),
    "diabetology": ("ಡಯಾಬಿಟಾಲಜಿ", "डायबिटोलॉजी"),
    "orthopaedics": ("ಆರ್ಥೋಪೆಡಿಕ್ಸ್", "ऑर्थोपेडिक्स"),
    "orthopedics": ("ಆರ್ಥೋಪೆಡಿಕ್ಸ್", "ऑर्थोपेडिक्स"),
    "whatsapp": ("ವಾಟ್ಸಾಪ್", "व्हाट्सऐप"),
    "opd": ("ಒಪಿಡಿ", "ओपीडी"),
    "bp": ("ಬಿಪಿ", "बीपी"),
    "sms": ("ಎಸ್ಎಮ್ಎಸ್", "एसएमएस"),
    "abha": ("ಆಭಾ", "आभा"),
    "id": ("ಐಡಿ", "आईडी"),
    "ok": ("ಓಕೆ", "ओके"),
    "okay": ("ಓಕೆ", "ओके"),
    "check": ("ಚೆಕ್", "चेक"),
    "checkup": ("ಚೆಕಪ್", "चेकअप"),
    "up": ("ಅಪ್", "अप"),
    "token": ("ಟೋಕನ್", "टोकन"),
    "front": ("ಫ್ರಂಟ್", "फ्रंट"),
    "desk": ("ಡೆಸ್ಕ್", "डेस्क"),
    "nurse": ("ನರ್ಸ್", "नर्स"),
    "demo": ("ಡೆಮೊ", "डेमो"),
    "hospital": ("ಹಾಸ್ಪಿಟಲ್", "हॉस्पिटल"),
    "english": ("ಇಂಗ್ಲಿಷ್", "इंग्लिश"),
}

# A rough phonetic fallback for any other Latin word: (Kannada, Hindi) per sound.
_CONS: dict[str, tuple[str, str]] = {
    "kh": ("ಖ", "ख"), "gh": ("ಘ", "घ"), "ch": ("ಚ", "च"), "jh": ("ಝ", "झ"),
    "th": ("ಥ", "थ"), "dh": ("ಧ", "ध"), "ph": ("ಫ", "फ"), "bh": ("ಭ", "भ"),
    "sh": ("ಶ", "श"), "k": ("ಕ", "क"), "g": ("ಗ", "ग"), "j": ("ಜ", "ज"),
    "t": ("ಟ", "ट"), "d": ("ಡ", "ड"), "n": ("ನ", "न"), "p": ("ಪ", "प"),
    "f": ("ಫ", "फ़"), "b": ("ಬ", "ब"), "m": ("ಮ", "म"), "y": ("ಯ", "य"),
    "r": ("ರ", "र"), "l": ("ಲ", "ल"), "v": ("ವ", "व"), "w": ("ವ", "व"),
    "s": ("ಸ", "स"), "h": ("ಹ", "ह"), "z": ("ಜ", "ज़"), "q": ("ಕ", "क"),
    "c": ("ಕ", "क"), "x": ("ಕ್ಸ", "क्स"),
}  # fmt: skip
# (independent kn, sign kn, independent hi, sign hi)
_VOW: dict[str, tuple[str, str, str, str]] = {
    "aa": ("ಆ", "ಾ", "आ", "ा"), "ee": ("ಈ", "ೀ", "ई", "ी"), "ea": ("ಈ", "ೀ", "ई", "ी"),
    "ii": ("ಈ", "ೀ", "ई", "ी"), "oo": ("ಊ", "ೂ", "ऊ", "ू"), "uu": ("ಊ", "ೂ", "ऊ", "ू"),
    "ai": ("ಐ", "ೈ", "ऐ", "ै"), "ay": ("ಏ", "ೇ", "ए", "े"), "ei": ("ಏ", "ೇ", "ए", "े"),
    "au": ("ಔ", "ೌ", "औ", "ौ"), "ou": ("ಔ", "ೌ", "औ", "ौ"), "a": ("ಅ", "", "अ", ""),
    "e": ("ಎ", "ೆ", "ए", "े"), "i": ("ಇ", "ಿ", "इ", "ि"), "o": ("ಒ", "ೊ", "ओ", "ो"),
    "u": ("ಉ", "ು", "उ", "ु"),
}  # fmt: skip
_VIRAMA = {"kn": "್", "hi": "्"}
_SOUNDS = re.compile("|".join(sorted([*_CONS, *_VOW], key=len, reverse=True)))


def transliterate(word: str, lang: str) -> str:
    """'Karthik' -> 'ಕರ್ಥಿಕ್' / 'करथिक': good enough to say a name, never exact."""
    k = 0 if lang == "kn" else 1
    parts = _SOUNDS.findall(word.lower())
    out: list[str] = []
    prev_cons = False
    for i, s in enumerate(parts):
        if s == "y" and i == len(parts) - 1 and prev_cons:  # "Shetty": final y sounds ee
            s = "ee"
        if s in _VOW:
            v = _VOW[s]
            out.append((v[1] if k == 0 else v[3]) if prev_cons else (v[0] if k == 0 else v[2]))
            prev_cons = False
            continue
        if prev_cons:
            out.append(_VIRAMA[lang])  # two consonants in a row: join them
        out.append(_CONS[s][k])
        prev_cons = True
    if prev_cons and lang == "kn":
        out.append(_VIRAMA["kn"])  # Kannada closes a final consonant; Hindi drops the vowel
    return "".join(out)


def latin_to_script(text: str, lang: str) -> str:
    if lang not in ("kn", "hi"):
        return text
    k = 0 if lang == "kn" else 1
    t = re.sub(r"\b(Dr|Mr|Mrs|Ms)\.", r"\1", text)
    t = re.sub(r"\bcheck[- ]?up\b", "checkup", t, flags=re.IGNORECASE)

    def word(m: re.Match[str]) -> str:
        w = m[0]
        return LEXICON[w.lower()][k] if w.lower() in LEXICON else transliterate(w, lang)

    return re.sub(r"[A-Za-z]+", word, t)


# ------------------------------------------------------------------------------ public

_EN_SPELL = {"opd": "O P D", "bp": "B P", "sms": "S M S", "id": "I D", "abha": "abha"}


def prepare(text: str, lang: str) -> str:
    """What the voice should read for ``text`` in ``lang`` (kn | hi | en)."""
    t = text.replace("‌", "").replace("‍", "")  # zero-width joiners: no sound
    t = t.replace("·", ",").replace("&", " and " if lang == "en" else " ")
    t = re.sub(r"[^\w\s.,!?;:'\"()\-ऀ-ॿಀ-೿]", " ", t)  # emoji, symbols
    if lang == "en":
        t = re.sub(r"\bDr\.", "Doctor", t)
        t = re.sub(r"\b(OPD|BP|SMS|ID|ABHA)\b", lambda m: _EN_SPELL[m[0].lower()], t, flags=re.I)
    # a line break is a pause: end the line with a full stop if it has no punctuation
    t = re.sub(r"(?<![.,!?।:;])\s*\n+\s*", ". ", t.strip())
    t = numbers_to_words(t, lang if lang in NUMBER else "en")
    t = latin_to_script(t, lang)
    t = re.sub(r"\s+([,.!?।])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()
