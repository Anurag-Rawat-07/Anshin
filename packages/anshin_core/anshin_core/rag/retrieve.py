"""Approved passages for a question. No passage -> the agent must not answer (A3.4)."""

from __future__ import annotations

from pydantic import BaseModel


class Passage(BaseModel):
    doc_id: str  # "kn/opd_timings"
    lang: str
    title: str
    text: str
    score: float  # cosine similarity, 0..1


class DocsNotReady(RuntimeError):
    """The embedding model is still downloading / loading."""


def pick(passages: list[Passage], lang: str, k: int, min_score: float) -> list[Passage]:
    """Keep passages above ``min_score``; for the same document in several languages keep
    the caller's language if it is within 0.05 of the best match. Best first, at most k."""
    good = sorted((p for p in passages if p.score >= min_score), key=lambda p: -p.score)
    out: dict[tuple[str, str], Passage] = {}
    for p in good:
        key = (p.doc_id.split("/", 1)[-1], p.title)
        best = out.get(key)
        if best is None:
            out[key] = p
        elif p.lang == lang and best.lang != lang and best.score - p.score <= 0.05:
            out[key] = p
    return sorted(out.values(), key=lambda p: -p.score)[:k]
