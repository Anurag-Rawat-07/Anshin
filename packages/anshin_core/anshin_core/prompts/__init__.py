"""Prompt files: ``system.md`` (rules), ``language.<lang>.md``, ``per_state/<STATE>.md``,
``holding_lines.yaml`` and ``messages.yaml``. The system prompt is assembled by
``prompts.builder.build_system_prompt``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

DIR = Path(__file__).parent


def load_prompt(name: str, lang: str = "en") -> str:
    path = DIR / f"{name}.{lang}.md"
    if not path.exists():
        path = DIR / f"{name}.en.md"
    return path.read_text(encoding="utf-8")


def load_state_prompt(state: str) -> str:
    return (DIR / "per_state" / f"{state}.md").read_text(encoding="utf-8")


@lru_cache
def _holding() -> dict[str, dict[str, str]]:
    return yaml.safe_load((DIR / "holding_lines.yaml").read_text(encoding="utf-8"))


def load_holding_line(key: str, lang: str = "en") -> str:
    lines = _holding().get(key, {})
    return lines.get(lang) or lines.get("en", "")
