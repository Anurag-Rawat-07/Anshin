"""Anshin speech service: local STT (faster-whisper) and TTS (SYSPIN female voices, MMS-TTS
fallback, or Indic Parler-TTS).

Contract (docs/CONTRACTS.md, "Speech service"):
  GET  /health -> {"status": "loading"|"ready", "models": {...}, ...}   (always 200, instant)
  POST /stt    multipart: audio=<file>, language=kn|hi|en|auto,
               model=primary|fallback|<loaded model id>, sample_rate=<int, raw PCM16 only>
               -> {text, language, language_probability, detected, model, audio_ms,
                   duration_ms, script_fixed, repetition_trimmed}
               kn routes to WHISPER_MODEL_KN, hi/en to WHISPER_MODEL, auto detects first.
  POST /tts    JSON {text, language, speaking_rate=1.0} -> audio/wav
               headers: X-Sample-Rate, X-Engine, X-Duration-Ms, X-Audio-Ms
  While models load, /stt and /tts return 503 {"status": "loading"}.
"""

from __future__ import annotations

import io
import logging
import time
import wave
from contextlib import asynccontextmanager
from typing import Literal

import numpy as np
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .models import registry

logging.basicConfig(level=logging.INFO)
WHISPER_SR = 16000


@asynccontextmanager
async def lifespan(app: FastAPI):
    registry.start()  # background thread; never blocks startup
    yield


app = FastAPI(title="Anshin Speech", version="0.1.0", lifespan=lifespan)


def _loading(what: str) -> JSONResponse:
    return JSONResponse(
        {"status": "loading", "detail": f"{what} not loaded yet", "models": registry.states},
        status_code=503,
    )


@app.get("/health")
async def health() -> dict:
    return registry.health()


def _decode(data: bytes, sample_rate: int | None) -> np.ndarray:
    """Return float32 mono at 16 kHz."""
    if sample_rate:  # raw PCM16 mono
        audio = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        if sample_rate != WHISPER_SR and len(audio):
            n = int(len(audio) * WHISPER_SR / sample_rate)
            audio = np.interp(
                np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio
            ).astype(np.float32)
        return audio
    from faster_whisper.audio import decode_audio

    return decode_audio(io.BytesIO(data), sampling_rate=WHISPER_SR)


@app.post("/stt")
async def stt(
    audio: UploadFile = File(...),
    language: Literal["kn", "hi", "en", "auto"] = Form("auto"),
    model: str = Form("primary"),
    sample_rate: int | None = Form(None),
):
    """``model``: ``primary`` | ``fallback`` (routed by language), or the id of a loaded
    model (e.g. ``small``, ``vasista22/whisper-kannada-tiny``) to force it (eval/debug).
    ``language=auto`` detects with the stock model and routes; the agent uses it only for
    a call's first utterance, then sends the fixed language.
    """
    role, model_id = (model, None) if model in ("primary", "fallback") else ("primary", model)
    if model_id is not None and not registry.has_model(model_id):
        if f"whisper:{model_id}" in registry.states:
            return _loading(f"whisper {model_id}")
        return JSONResponse({"detail": f"model {model_id!r} is not configured"}, 400)
    t0 = time.perf_counter()
    samples = _decode(await audio.read(), sample_rate)
    try:
        result = await run_in_threadpool(
            registry.transcribe,
            samples,
            None if language == "auto" else language,
            role,
            model_id,
        )
    except LookupError as exc:
        return _loading(str(exc))
    return {
        **result,
        "audio_ms": int(len(samples) / WHISPER_SR * 1000),
        "duration_ms": int((time.perf_counter() - t0) * 1000),
    }


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: Literal["kn", "hi", "en"] = "kn"
    speaking_rate: float = Field(1.0, ge=0.5, le=1.5)  # < 1 = slower, calmer (MEDIUM urgency)


def _wav(samples: np.ndarray, sr: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


@app.post("/tts")
async def tts(req: TTSRequest):
    if not registry.can_speak(req.language):
        return _loading(f"TTS voice '{req.language}'")
    t0 = time.perf_counter()
    samples, sr, engine = await run_in_threadpool(
        registry.synthesize, req.text, req.language, req.speaking_rate
    )
    return Response(
        content=_wav(samples, sr),
        media_type="audio/wav",
        headers={
            "X-Sample-Rate": str(sr),
            "X-Engine": engine,
            "X-Duration-Ms": str(int((time.perf_counter() - t0) * 1000)),
            "X-Audio-Ms": str(int(len(samples) / sr * 1000)),
        },
    )
