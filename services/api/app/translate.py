"""English view of patient messages, for the demo (the WhatsApp simulator's English switch).

Patients always get their messages in their own language. This only helps people who
don't read Kannada or Hindi follow a demo. Text Anshin wrote is translated back exactly,
from the sources it came from:

* the message templates and spoken lines (``anshin_core/prompts/*.yaml``), with their
  fields (dates, times, day parts) put into English word by word;
* the approved documents (whole documents and their points, matched by position);
* the seeded demo conversations (``translation_en`` in ``data/seed/demo_journeys.json``).

Anything else (for example a patient's own words) is translated by the LLM when its key
is set, and left untranslated (``None``) when it is not. Nothing here is a paid or hosted
translation API.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from anshin_core.llm import LLMMessage, get_llm
from anshin_core.orchestrator import split_sentences
from anshin_core.prompts import DIR as PROMPTS_DIR
from anshin_core.tools.common import DAYPART, MONTHS, RELATIVE, WEEKDAYS

from .deps import get_redis, settings

log = logging.getLogger("anshin.translate")

Source = Literal["same", "known", "llm"]
INDIC = re.compile(r"[ऀ-ॿಀ-೿]")
FIELD = re.compile(r"\{(\w+)\}")
# A slot label has commas in it ("tomorrow, Tuesday 1 December, 9:00 morning"), so in
# "{when}, {doctor}" the label takes everything up to the doctor's name, which has none.
FIELD_PATTERN = {"doctor": r"[^,]+?", "doc_a": r"[^,]+?", "doc_b": r"[^,]+?", "when": r".+"}
LINE_FILES = ("holding_lines.yaml", "messages.yaml", "demo_script.yaml")
CACHE_PREFIX = "anshin:translate:en:"
CACHE_TTL_S = 7 * 86400
LLM_PROMPT = (
    "Translate the user's message from Kannada or Hindi into plain English. Keep names, "
    "numbers, times and emoji as they are. Reply with the translation only."
)
# Words that show up inside template fields besides dates (seeded and spoken text).
EXTRA_WORDS = [
    ("ಬೆಳಿಗ್ಗೆ", "morning"),
    ("ಬೆಳಗ್ಗೆ", "morning"),
    ("ನಾಡಿದ್ದು", "day after tomorrow"),
    ("परसों", "day after tomorrow"),
    ("ಇಂದು", "today"),
]


@dataclass(frozen=True)
class Template:
    pattern: re.Pattern[str]
    en: str


def _compile(src: str, en: str) -> Template:
    parts, pos, seen = [], 0, set()
    for m in FIELD.finditer(src):
        parts.append(re.escape(src[pos : m.start()]))
        name = m[1]
        pattern = FIELD_PATTERN.get(name, r".+?")
        parts.append(f"(?P={name})" if name in seen else f"(?P<{name}>{pattern})")
        seen.add(name)
        pos = m.end()
    parts.append(re.escape(src[pos:]))
    return Template(re.compile("^" + "".join(parts) + "$", re.S), en)


@lru_cache
def _templates() -> tuple[Template, ...]:
    out: list[Template] = []
    for name in LINE_FILES:
        path = PROMPTS_DIR / name
        if not path.exists():
            continue
        for entry in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).values():
            if not isinstance(entry, dict) or not entry.get("en"):
                continue
            for lang in ("kn", "hi"):
                if src := entry.get(lang):
                    out.append(_compile(src.strip(), entry["en"].strip()))
    # the most specific line first: "Done. ... WhatsApp." before "Done. ..."
    out.sort(key=lambda t: len(t.pattern.pattern), reverse=True)
    return tuple(out)


def _doc_body(path: Path) -> str:
    """The document as send_confirmation puts it in a message (no heading lines)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(ln for ln in lines if not ln.startswith("#")).strip()


def _points(path: Path) -> list[str]:
    """The document's bullet points, cleaned the way the demo script says them."""
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.lstrip().startswith("-"):
            point = re.sub(r"^\s*[-•*]\s*|[*_`|>]+", "", raw)
            out.append(re.sub(r"\s+", " ", point).strip())
    return out


def _seed_pairs(node: Any, out: dict[str, str]) -> None:
    if isinstance(node, dict):
        en = node.get("translation_en")
        src = node.get("text") or node.get("body")
        if isinstance(en, str) and isinstance(src, str):
            out[src.strip()] = en.strip()
        for v in node.values():
            _seed_pairs(v, out)
    elif isinstance(node, list):
        for v in node:
            _seed_pairs(v, out)


@lru_cache
def _known() -> dict[str, str]:
    """Exact text -> English: approved documents and the seeded conversations."""
    known: dict[str, str] = {}
    root = Path(settings.data_dir)
    docs = root / "approved_docs"
    for en_doc in sorted((docs / "en").glob("*.md")) if (docs / "en").exists() else []:
        en_points = _points(en_doc)
        for lang in ("kn", "hi"):
            doc = docs / lang / en_doc.name
            if not doc.exists():
                continue
            known[_doc_body(doc)] = _doc_body(en_doc)
            points = _points(doc)
            if len(points) == len(en_points):  # same points in the same order
                known.update(zip(points, en_points, strict=True))
    seed = root / "seed" / "demo_journeys.json"
    if seed.exists():
        try:
            _seed_pairs(json.loads(seed.read_text(encoding="utf-8")), known)
        except ValueError:
            log.warning("could not read %s", seed)
    return known


@lru_cache
def _phrases() -> tuple[tuple[str, str], ...]:
    """Fixed phrases (no fields), longest first, for text made of several of them."""
    pairs = [(k, v) for k, v in _known().items() if INDIC.search(k)]
    for name in LINE_FILES:
        path = PROMPTS_DIR / name
        if not path.exists():
            continue
        for entry in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).values():
            if not isinstance(entry, dict) or not entry.get("en"):
                continue
            for lang in ("kn", "hi"):
                src = (entry.get(lang) or "").strip()
                if src and not FIELD.search(src):
                    pairs.append((src, entry["en"].strip()))
    return tuple(sorted({p for p in pairs if len(p[0]) >= 6}, key=lambda p: -len(p[0])))


@lru_cache
def _words() -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for lang in ("kn", "hi"):
        pairs += zip(WEEKDAYS[lang], WEEKDAYS["en"], strict=True)
        pairs += zip(MONTHS[lang].split(), MONTHS["en"].split(), strict=True)
        pairs += zip(RELATIVE[lang], RELATIVE["en"], strict=True)
        pairs += [(w, e) for (_, w), (_, e) in zip(DAYPART[lang], DAYPART["en"], strict=True)]
    pairs += EXTRA_WORDS
    return tuple(sorted(set(pairs), key=lambda p: len(p[0]), reverse=True))


def _field(value: str) -> str | None:
    """A template field (a slot label, a name, a token) in English, or None."""
    v = value.strip()
    if v in _known():
        return _known()[v]
    for src, en in _words():
        v = v.replace(src, en)
    # "morning 9:30" (kn/hi order) -> "9:30 morning" (as spoken_label says it in English)
    v = re.sub(r"\b(morning|afternoon|evening|night) (\d{1,2}:\d{2})", r"\2 \1", v)
    return None if INDIC.search(v) else v


def _line(text: str) -> str | None:
    t = text.strip()
    if not t or not INDIC.search(t):
        return t
    if t in _known():
        return _known()[t]
    for tpl in _templates():
        m = tpl.pattern.match(t)
        if not m:
            continue
        fields = {k: _field(v) for k, v in m.groupdict().items()}
        if all(v is not None for v in fields.values()):
            return tpl.en.format(**fields)
    if m := re.fullmatch(r"(\d+)\. (.+) · (.+)", t):  # an offered slot in a list
        label, doctor = _field(m[2]), _field(m[3])
        return f"{m[1]}. {label} · {doctor}" if label and doctor else None
    return None


def _compose(text: str, depth: int = 0) -> str | None:
    """A reply made of several lines ("Done. ... Anything else?"): split it at a sentence
    end where the head is a known line and the rest translates too."""
    if (done := _line(text)) is not None:
        return done
    if depth > 4:
        return None
    for m in re.finditer(r"(?<=[.!?।])\s+", text):
        head = _line(text[: m.start()])
        if head is None:
            continue
        if (rest := _compose(text[m.end() :], depth + 1)) is not None:
            return f"{head} {rest}"
    return None


def known_english(text: str) -> str | None:
    """English for text Anshin wrote itself, or None if it came from somewhere else."""
    whole = _line(text)
    if whole is not None:
        return whole
    lines = [_compose(raw.strip()) for raw in text.strip().split("\n")]
    if all(line is not None for line in lines):
        return "\n".join(line for line in lines if line is not None)
    t = text.strip()
    for src, en in _phrases():
        if src in t:
            t = t.replace(src, en)
    if not INDIC.search(t):
        return t
    lines = []
    for raw in t.split("\n"):
        if (done := _line(raw)) is not None:
            lines.append(done)
            continue
        sentences, rest = split_sentences(raw.strip() + " ")
        parts = [_line(s) for s in [*sentences, rest] if s.strip()]
        if any(p is None for p in parts):
            return None
        lines.append(" ".join(p for p in parts if p))
    return "\n".join(lines)


async def _llm_english(text: str) -> str | None:
    llm = get_llm(settings)
    if not llm:
        return None
    key = CACHE_PREFIX + hashlib.sha1(text.encode("utf-8")).hexdigest()
    redis = get_redis()
    try:
        if cached := await redis.get(key):
            return cached
    except Exception:  # noqa: BLE001 - the cache is optional
        redis = None
    parts: list[str] = []
    try:
        async with asyncio.timeout(settings.llm_hard_timeout_ms / 1000 * 2):
            messages = [
                LLMMessage(role="system", content=LLM_PROMPT),
                LLMMessage(role="user", content=text),
            ]
            async for chunk in llm.stream(messages, ()):
                if chunk.kind == "text":
                    parts.append(chunk.text)
    except Exception as exc:  # noqa: BLE001 - no translation is fine; never fail the page
        log.warning("LLM translation failed: %s", exc)
        return None
    finally:
        await llm.aclose()
    out = "".join(parts).strip() or None
    if out and redis is not None:
        try:
            await redis.set(key, out, ex=CACHE_TTL_S)
        except Exception:  # noqa: BLE001
            pass
    return out


async def to_english(text: str) -> tuple[str | None, Source | None]:
    if not INDIC.search(text):
        return text, "same"
    if (en := known_english(text)) is not None:
        return en, "known"
    if (en := await _llm_english(text)) is not None:
        return en, "llm"
    return None, None
