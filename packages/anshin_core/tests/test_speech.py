"""Sarvam speech clients against a fake Sarvam API (no network, no key)."""

import base64
import io
import json
import wave

import httpx
import pytest
from anshin_core.config import Settings, key_status, missing_keys
from anshin_core.resilience.timeouts import StageTimeout
from anshin_core.speech import SarvamSTT, SarvamTTS, SpeechNotReady, get_stt, speech_status
from anshin_core.speech.fallback_stt import get_fallback_stt

SETTINGS = Settings(sarvam_api_key="test-key", sarvam_stt_timeout_ms=4000)
ONE_SECOND = b"\x00\x00" * 16000


def client(handler):
    return httpx.AsyncClient(base_url="https://sarvam.test", transport=httpx.MockTransport(handler))


def wav_bytes(frames: int, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


def form_fields(req: httpx.Request) -> dict[str, str]:
    """Plain form fields of a multipart request (not the file)."""
    body = req.content.decode("latin-1")
    fields = {}
    for part in body.split("--")[1:]:
        if 'name="' not in part or "filename=" in part:
            continue
        name = part.split('name="', 1)[1].split('"', 1)[0]
        fields[name] = part.split("\r\n\r\n", 1)[1].rsplit("\r\n", 1)[0]
    return fields


async def test_stt_sends_wav_fixed_language_and_parses():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["path"] = req.url.path
        seen["key"] = req.headers.get("api-subscription-key")
        seen["fields"] = form_fields(req)
        seen["is_wav"] = b"RIFF" in req.content and b"WAVE" in req.content
        return httpx.Response(
            200, json={"request_id": "r1", "transcript": " ಎದೆ ನೋವು ", "language_code": "kn-IN"}
        )

    stt = SarvamSTT(settings=SETTINGS, client=client(handler))
    t = await stt.transcribe(ONE_SECOND, lang="kn")
    assert seen["path"] == "/speech-to-text" and seen["key"] == "test-key" and seen["is_wav"]
    assert seen["fields"] == {"model": "saaras:v4", "mode": "transcribe", "language_code": "kn-IN"}
    assert t.text == "ಎದೆ ನೋವು" and t.lang == "kn" and t.is_final
    assert t.audio_ms == 1000 and t.model == "saaras:v4"


async def test_stt_detects_language_until_locked():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(form_fields(req))
        return httpx.Response(
            200,
            json={
                "transcript": "मुझे डॉक्टर",
                "language_code": "hi-IN",
                "language_probability": 0.9,
            },
        )

    t = await SarvamSTT(settings=SETTINGS, client=client(handler)).transcribe(ONE_SECOND)
    assert seen["language_code"] == "unknown"
    assert t.lang == "hi" and t.confidence == 0.9


async def test_stt_keeps_only_the_last_30_seconds():
    sizes = []

    def handler(req: httpx.Request) -> httpx.Response:
        sizes.append(len(req.content))
        return httpx.Response(200, json={"transcript": "ok", "language_code": "en-IN"})

    stt = SarvamSTT(settings=SETTINGS, client=client(handler))
    t = await stt.transcribe(ONE_SECOND * 40, lang="en")
    assert t.audio_ms == 30000
    assert 30 * 32000 < sizes[0] < 31 * 32000  # 30 s of 16 kHz PCM16 + WAV header + form


async def test_stt_timeout_and_http_errors_raise_stage_timeout():
    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(StageTimeout) as e:
        await SarvamSTT(settings=SETTINGS, client=client(slow)).transcribe(ONE_SECOND, lang="kn")
    assert e.value.stage == "stt" and e.value.ms == 4000

    def quota(req):
        body = {"error": {"message": "Quota exceeded", "code": "insufficient_quota_error"}}
        return httpx.Response(429, json=body)

    with pytest.raises(StageTimeout):
        await SarvamSTT(settings=SETTINGS, client=client(quota)).transcribe(ONE_SECOND, lang="kn")

    def down(req):
        raise httpx.ConnectError("no route", request=req)

    with pytest.raises(StageTimeout):
        await SarvamSTT(settings=SETTINGS, client=client(down)).transcribe(ONE_SECOND, lang="kn")


async def test_no_key_means_not_ready_and_no_request():
    def handler(req):  # pragma: no cover - must not be called
        raise AssertionError("no request without a key")

    no_key = Settings(sarvam_api_key="")
    with pytest.raises(SpeechNotReady):
        await SarvamSTT(settings=no_key, client=client(handler)).transcribe(ONE_SECOND)
    with pytest.raises(SpeechNotReady):
        await SarvamTTS(settings=no_key, client=client(handler)).audio("ನಮಸ್ಕಾರ", lang="kn")


async def test_tts_payload_decodes_base64_wav_and_chunks():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["path"] = req.url.path
        seen["key"] = req.headers.get("api-subscription-key")
        seen.update(json.loads(req.content))
        # two items: both are decoded and joined (2400 + 1600 frames)
        audios = [base64.b64encode(wav_bytes(n)).decode() for n in (2400, 1600)]
        return httpx.Response(200, json={"request_id": "r", "audios": audios})

    tts = SarvamTTS(settings=SETTINGS, client=client(handler))
    chunks = [c async for c in tts.synthesize("ನಮಸ್ಕಾರ", lang="kn", style="calm", sentence_index=2)]
    assert seen["path"] == "/text-to-speech" and seen["key"] == "test-key"
    assert seen["language_code"] == "kn-IN" and seen["model"] == "bulbul:v3"
    assert seen["speaker"] == "ishita" and seen["pace"] == 0.85
    assert seen["speech_sample_rate"] == 16000 and seen["output_audio_codec"] == "wav"
    assert seen["enable_preprocessing"] is True
    # 4000 frames = 250 ms at 16 kHz -> 100 ms chunks: 3 chunks, the last one marked
    assert len(chunks) == 3 and chunks[-1].is_last and not chunks[0].is_last
    assert sum(len(c.pcm) for c in chunks) == 8000
    assert all(c.sample_rate == 16000 and c.sentence_index == 2 for c in chunks)


async def test_tts_errors_raise_stage_timeout():
    def bad_speaker(req):
        return httpx.Response(400, json={"error": {"message": "speaker", "code": "invalid"}})

    with pytest.raises(StageTimeout) as e:
        await SarvamTTS(settings=SETTINGS, client=client(bad_speaker)).audio("hi", lang="en")
    assert e.value.stage == "tts"

    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(StageTimeout):
        await SarvamTTS(settings=SETTINGS, client=client(slow)).audio("hi", lang="en")


async def test_speech_status_and_key_row():
    assert (await speech_status(Settings(sarvam_api_key=""))) == {"status": "down", "models": {}}
    ready = await speech_status(SETTINGS)
    assert ready["status"] == "ready" and ready["models"]["stt"] == "saaras:v4"
    assert not key_status(Settings(sarvam_api_key=""))["SARVAM"].set
    assert key_status(SETTINGS)["SARVAM"].env == ["SARVAM_API_KEY"]
    assert "SARVAM" in missing_keys(Settings(sarvam_api_key=""))
    assert "SARVAM" not in missing_keys(SETTINGS)


def test_one_stt_path_no_fallback_model():
    assert get_fallback_stt(SETTINGS) is None
    assert isinstance(get_stt(Settings(speech_provider="unknown")), SarvamSTT)
    assert SarvamSTT(settings=SETTINGS).budget_ms(1000) == 4000
