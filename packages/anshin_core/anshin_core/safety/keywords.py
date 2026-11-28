"""Per-language keyword rules (data/safety/keywords.{en,kn,hi}.yaml). Always on.

These run in-process so they keep working when the safety ML service is down.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import yaml

from ..config import get_settings
from ..journey.states import Urgency
from ..models import SafetySignal

LANGS = ("en", "kn", "hi")


# Speech to text often confuses short and long e/o in Kannada (ಎ/ಏ, ೆ/ೇ, ಒ/ಓ, ೊ/ೋ), so
# both the rules and the transcript are folded to the short form before matching.
_KN_FOLD = str.maketrans({"ಏ": "ಎ", "ೇ": "ೆ", "ಓ": "ಒ", "ೋ": "ೊ"})


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower().translate(_KN_FOLD)
    return re.sub(r"\s+", " ", text).strip()


class KeywordRules:
    """``high`` / ``medium`` phrases and ``human_request`` phrases per language.

    Every language's list is checked on every turn: callers code-mix (Kannada words in
    English sentences, romanised Hindi, ...).
    """

    def __init__(self, rules: dict[str, dict[str, list[str]]]):
        self.rules = {
            lang: {k: [_norm(p) for p in v or []] for k, v in r.items() if isinstance(v, list)}
            for lang, r in rules.items()
        }

    @classmethod
    def load(cls, data_dir: str | Path | None = None) -> KeywordRules:
        base = Path(data_dir or get_settings().data_dir) / "safety"
        rules: dict[str, dict[str, list[str]]] = {}
        for lang in LANGS:
            path = base / f"keywords.{lang}.yaml"
            if path.exists():
                rules[lang] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(rules)

    def match(self, text: str) -> list[SafetySignal]:
        t = _norm(text)
        signals: list[SafetySignal] = []
        for lang, r in self.rules.items():
            for level, urgency in (("high", Urgency.HIGH), ("medium", Urgency.MEDIUM)):
                for phrase in r.get(level, []):
                    if phrase and phrase in t:
                        signals.append(
                            SafetySignal(
                                source="keyword", urgency=urgency, detail=phrase, lang=lang
                            )
                        )
            for phrase in r.get("human_request", []):
                if phrase and phrase in t:
                    signals.append(
                        SafetySignal(
                            source="human_request", urgency=Urgency.MEDIUM, detail=phrase, lang=lang
                        )
                    )
        return signals
