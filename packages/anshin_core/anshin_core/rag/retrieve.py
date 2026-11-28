"""Retrieve approved passages for a question. No source -> the agent must not answer."""

from __future__ import annotations

from pydantic import BaseModel


class Passage(BaseModel):
    doc_id: str
    lang: str
    text: str
    score: float


async def retrieve(
    session, hospital_id: str, query: str, lang: str, k: int = 3, min_score: float = 0.80
) -> list[Passage]:
    """TODO(anurag): embed_query(query); SELECT ... ORDER BY embedding <=> :q LIMIT k
    (cosine) filtered by hospital_id, prefer ``lang`` but allow others; drop below
    ``min_score``. Empty list means "I don't know, a person will call you" + ticket.
    """
    raise NotImplementedError("TODO(anurag): pgvector retrieval")
