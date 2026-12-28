"""RAG for the api (A3.4): ingest the approved docs into pgvector, answer searches.

Ingest runs in the background after startup and never blocks or crashes the boot: the
embedding model downloads on first start into the ``embed_models`` volume. Until it is
ready, searches raise ``DocsNotReady`` and the agent says a person will call back.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from anshin_core.rag import embed
from anshin_core.rag.ingest import chunk_markdown
from anshin_core.rag.retrieve import DocsNotReady, Passage, pick
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from .db.models import DocChunk, Hospital
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, settings

log = logging.getLogger("anshin.rag")
STATE: dict[str, str | int] = {"status": "loading", "chunks": 0}
#: written from the list of doctors that a clinic uploaded and confirmed (clinic_setup.py)
TIMINGS_DOC = "en/clinic_timings"
DEMO_ONLY = [f"{x}/{d}" for x in ("en", "hi", "kn") for d in ("opd_timings", "visiting_rules")]


async def save_timings() -> None:
    """The doctors' timings of an uploaded clinic as an approved document, so Anshin can answer
    questions about them. Runs again after the start, if the model was not ready before."""
    if STATE["status"] != "ready":
        return
    async with SessionLocal() as s:
        hospital = await s.get(Hospital, HOSPITAL_ID)
        lines = hospital.meta.get("timings") if hospital else None
    if not lines:
        return
    texts = [
        "# Doctors' OPD hours\n\n" + "\n".join(f"- {x}" for x in lines[i : i + 5])
        for i in range(0, len(lines), 5)
    ]
    vectors = await asyncio.to_thread(embed.embed_passages, [f"Opd Timings\n{t}" for t in texts])
    async with SessionLocal() as s:
        await s.execute(
            delete(DocChunk).where(
                DocChunk.hospital_id == HOSPITAL_ID, DocChunk.doc_id == TIMINGS_DOC
            )
        )
        s.add_all(
            DocChunk(
                hospital_id=HOSPITAL_ID,
                doc_id=TIMINGS_DOC,
                lang="en",
                title="Opd Timings",
                chunk_index=i,
                text=t,
                embedding=v,
            )
            for i, (t, v) in enumerate(zip(texts, vectors, strict=True))
        )
        await s.commit()


async def ingest() -> int:
    """Chunk + embed data/approved_docs/{lang}/*.md and upsert into doc_chunk. Chunks a
    shorter document no longer has are removed. Idempotent; runs on every start."""
    root = Path(settings.data_dir) / "approved_docs"
    chunks = [
        c
        for lang_dir in sorted(p for p in root.iterdir() if p.is_dir())
        for path in sorted(lang_dir.glob("*.md"))
        for c in chunk_markdown(path, lang_dir.name)
    ]
    texts = [f"{c.title}\n{c.text}" for c in chunks]
    vectors = await asyncio.to_thread(embed.embed_passages, texts)
    async with SessionLocal() as s:
        for c, v in zip(chunks, vectors, strict=True):
            stmt = insert(DocChunk).values(
                hospital_id=HOSPITAL_ID,
                doc_id=c.doc_id,
                lang=c.lang,
                title=c.title,
                chunk_index=c.chunk_index,
                text=c.text,
                embedding=v,
            )
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=["hospital_id", "doc_id", "chunk_index"],
                    set_={"text": c.text, "title": c.title, "embedding": v, "lang": c.lang},
                )
            )
        for doc_id in {c.doc_id for c in chunks}:
            n = sum(1 for c in chunks if c.doc_id == doc_id)
            await s.execute(
                delete(DocChunk).where(
                    DocChunk.hospital_id == HOSPITAL_ID,
                    DocChunk.doc_id == doc_id,
                    DocChunk.chunk_index >= n,
                )
            )
        await s.commit()
    return len(chunks)


async def run_ingest() -> None:
    try:
        await asyncio.to_thread(embed.load)
        STATE["chunks"] = await ingest()
        STATE["status"] = "ready"
        await save_timings()
        log.info("RAG ready: %s chunks from approved_docs", STATE["chunks"])
    except Exception as exc:  # noqa: BLE001 - no network / bad doc: degrade, never crash
        STATE["status"] = "down"
        log.warning("RAG unavailable (%s): answers will say a person will call back", exc)


async def search(
    hospital_id: str, query: str, lang: str, k: int = 2, min_score: float = 0.8
) -> list[Passage]:
    if STATE["status"] != "ready":
        raise DocsNotReady(f"approved documents are {STATE['status']}")
    q = await asyncio.to_thread(embed.embed_query, query)
    distance = DocChunk.embedding.cosine_distance(q)
    async with SessionLocal() as s:
        hospital = await s.get(Hospital, hospital_id)
        # The demo hospital's timings and rules are not true for a clinic with its own doctors.
        not_ours = DEMO_ONLY if hospital and hospital.meta.get("uploaded") else [TIMINGS_DOC]
        rows = (
            await s.execute(
                select(DocChunk, distance.label("d"))
                .where(DocChunk.hospital_id == hospital_id, DocChunk.doc_id.not_in(not_ours))
                .order_by(distance)
                .limit(k * 4)
            )
        ).all()
    found = [
        Passage(doc_id=c.doc_id, lang=c.lang, title=c.title, text=c.text, score=1 - float(d))
        for c, d in rows
    ]
    return pick(found, lang, k, min_score)
