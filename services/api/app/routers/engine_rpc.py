"""Internal: the engine's database access over HTTP, for the voice agent (A2.2).

The agent has no database connection. ``anshin_core.store_http.HttpEngineStore`` calls
``POST /internal/engine/{method}`` here, and each call runs the same ``SqlEngineStore``
method the WhatsApp channel uses, so voice and WhatsApp share one journey per patient.
Not part of the public API (hidden from /docs); only allow-listed store methods run.
"""

from __future__ import annotations

from typing import Any

from anshin_core.models import Event
from anshin_core.rag.retrieve import DocsNotReady
from anshin_core.store_http import METHODS, decode_args, encode
from fastapi import APIRouter, Body, HTTPException
from sqlalchemy.exc import IntegrityError

from ..db.session import SessionLocal
from ..engine_store import SqlEngineStore
from ..events_store import persist_event

router = APIRouter(prefix="/internal/engine", include_in_schema=False)
_store = SqlEngineStore()


@router.post("/persist_events")
async def persist_events(events: list[Event] = Body(...)) -> dict:
    """Store events that happened before the call knew its journey (before the caller was
    verified). Persisted only, not broadcast again: dashboards saw them live already."""
    stored = 0
    for e in events:
        if not e.journey_id:
            continue
        async with SessionLocal() as session:
            await persist_event(session, e)
        stored += 1
    return {"stored": stored}


@router.post("/{method}")
async def call(method: str, args: dict[str, Any] = Body(default_factory=dict)) -> dict:
    if method not in METHODS:
        raise HTTPException(404, f"unknown engine store method {method}")
    try:
        result = await getattr(_store, method)(**decode_args(method, args))
    except TypeError as exc:
        raise HTTPException(400, f"bad arguments for {method}: {exc}") from exc
    except DocsNotReady as exc:
        raise HTTPException(503, str(exc)) from exc
    except IntegrityError as exc:
        # e.g. an escalation for a journey that does not exist
        raise HTTPException(404, f"{method}: {exc.orig}") from exc
    return {"result": encode(result)}
