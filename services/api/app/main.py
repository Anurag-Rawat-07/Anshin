"""Anshin API gateway. Boots with no secrets; see /status for key + service health."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import handoff_ladder, journey_jobs, outbox_dispatcher, rag
from .deps import settings
from .mocks import abha, billing, fhir, insurance, paging, queue, sms
from .routers import (
    audit,
    calls,
    chaos,
    clinic,
    dashboard,
    dev,
    engine_rpc,
    escalations,
    followups,
    journeys,
    livekit_token,
    otp,
    patient_app,
    status,
    translate,
    whatsapp_sim,
    whatsapp_webhook,
)
from .ws import hub as ws_hub

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ws_hub.hub.start()
    dispatcher = asyncio.create_task(outbox_dispatcher.run_forever())
    ingest = asyncio.create_task(rag.run_ingest())  # background: never blocks the boot
    clock = asyncio.create_task(journey_jobs.run_forever())  # A5.1 follow-ups
    ladder = asyncio.create_task(handoff_ladder.run_forever())  # B-07
    yield
    dispatcher.cancel()
    ingest.cancel()
    clock.cancel()
    ladder.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await dispatcher
    await ws_hub.hub.stop()


app = FastAPI(
    title="Anshin API",
    version="0.1.0",
    description=(
        "Multilingual AI receptionist for Indian hospitals. Dashboard + channel APIs, "
        "the live WebSocket (/ws/dashboard), and documented mocks of hospital systems "
        "under /mock/* (FHIR R4, ABHA, queue, billing, insurance, paging, SMS). "
        "Contracts: docs/CONTRACTS.md."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (
    status,
    clinic,
    dashboard,
    escalations,
    followups,
    journeys,
    calls,
    livekit_token,
    whatsapp_sim,
    whatsapp_webhook,
    patient_app,
    otp,
    chaos,
    audit,
    dev,
    engine_rpc,
    translate,
):
    app.include_router(r.router)
for m in (fhir, abha, queue, billing, insurance, paging, sms):
    app.include_router(m.router)
app.include_router(ws_hub.router)


@app.get("/", include_in_schema=False)
async def root() -> dict:
    return {
        "name": "Anshin API",
        "docs": "/docs",
        "status": "/status",
        "hospital_id": settings.hospital_id,
    }
