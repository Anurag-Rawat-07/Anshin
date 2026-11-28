"""Holding lines ("Checking the doctor's timings") and other fixed spoken lines."""

from __future__ import annotations

from anshin_core.prompts import load_holding_line


def holding_line(key: str, lang: str) -> str:
    return load_holding_line(key, lang)


# TODO(anurag): pre-synthesise holding lines per language at startup (cache the WAV from
# /tts) so they play with zero TTS latency.
