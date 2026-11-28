"""Chunk + embed data/approved_docs/{en,kn,hi}/*.md into the ``doc_chunk`` table."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel


class DocChunk(BaseModel):
    doc_id: str  # e.g. "en/opd_timings"
    lang: str
    title: str
    chunk_index: int
    text: str


def chunk_markdown(path: Path, lang: str, max_chars: int = 800) -> list[DocChunk]:
    """Split on headings, then on size. Implemented (simple) so ingest can be tested."""
    title = path.stem.replace("_", " ").title()
    sections: list[str] = []
    current: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") and current:
            sections.append("\n".join(current).strip())
            current = []
        current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    chunks: list[str] = []
    for sec in filter(None, sections):
        while len(sec) > max_chars:
            cut = sec.rfind("\n", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            chunks.append(sec[:cut].strip())
            sec = sec[cut:]
        chunks.append(sec.strip())
    return [
        DocChunk(doc_id=f"{lang}/{path.stem}", lang=lang, title=title, chunk_index=i, text=c)
        for i, c in enumerate(chunks)
        if c
    ]


async def ingest_all(session, data_dir: str) -> int:
    """TODO(anurag): for each lang folder, chunk_markdown -> embed.embed_passages -> upsert
    rows into doc_chunk (hospital_id, doc_id, lang, chunk_index, text, embedding).
    Idempotent on (hospital_id, doc_id, chunk_index). Return number of chunks.
    """
    raise NotImplementedError("TODO(anurag): RAG ingest")
