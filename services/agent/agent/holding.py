"""Holding lines ("Checking the doctor's timings") and other fixed spoken lines."""

from __future__ import annotations

from anshin_core.prompts import load_holding_line


def holding_line(key: str, lang: str) -> str:
    return load_holding_line(key, lang)


# Pre-synthesised per call once the language is locked: Speaker.warm (pipeline.WARM_LINES).
