"""Speech clients against a fake speech service (no models, no network)."""

import io
import wave

import httpx
import pytest
from anshin_core.config import Settings
from anshin_core.resilience.timeouts import StageTimeout
from anshin_core.speech import LocalTTS, SpeechLoading, WhisperSTT
from anshin_core.speech.fallback_stt import get_fallback_stt

SETTINGS = Settings(speech_url="http://speech", stt_timeout_ms=800)
ONE_SECOND = b"\x00\x00" * 16000


def client(handler):
    return httpx.AsyncClient(base_url="http://speech", transport=httpx.MockTransport(handler))


async def test_stt_parses_and_learns_baseline():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/stt"
        return httpx.Response(
            200,
            json={
                "text": "ಎದೆ ನೋವು",
                "language": "kn",
                "language_probability": 0.9,
                "audio_ms": 1000,
                "duration_ms": 300,
                "model": "small",
            },
        )

    stt = WhisperSTT(settings=SETTINGS, client=client(handler))
    before = stt.budget_ms(1000)
    t = await stt.transcribe(ONE_SECOND, lang="kn")
    assert t.text == "ಎದೆ ನೋವು" and t.lang == "kn" and t.is_final and t.processing_ms == 300
    assert stt.budget_ms(1000) < before  # baseline moved toward the measured 300 ms/s
    assert stt.budget_ms(1000) > 800  # but the 800 ms margin always stays on top


async def test_stt_loading_and_timeout():
    loading = WhisperSTT(
        settings=SETTINGS,
        client=client(
            lambda r: httpx.Response(503, json={"status": "loading", "detail": "whisper primary"})
        ),
    )
    with pytest.raises(SpeechLoading):
        await loading.transcribe(ONE_SECOND)

    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(StageTimeout) as e:
        await WhisperSTT(settings=SETTINGS, client=client(slow)).transcribe(ONE_SECOND)
    assert e.value.stage == "stt"


def test_fallback_stt_is_whisper_tiny_or_none():
    fb = get_fallback_stt(Settings(whisper_fallback_model="tiny"))
    assert fb is not None and fb.model == "fallback"
    assert (
        get_fallback_stt(Settings(whisper_fallback_model="none", whisper_fallback_model_kn="none"))
        is None
    )


async def test_tts_chunks_wav_and_calm_rate():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\x01\x00" * 4000)  # 250 ms
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        import json

        seen.update(json.loads(req.content))
        return httpx.Response(200, content=buf.getvalue(), headers={"content-type": "audio/wav"})

    tts = LocalTTS(settings=SETTINGS, client=client(handler))
    chunks = [c async for c in tts.synthesize("ನಮಸ್ಕಾರ", lang="kn", style="calm")]
    assert seen["speaking_rate"] == 0.85 and seen["language"] == "kn"
    assert len(chunks) == 3 and chunks[-1].is_last and chunks[0].sample_rate == 16000
    assert sum(len(c.pcm) for c in chunks) == 8000
