"""Streaming text-to-speech and the speaker that plays it (simulated HTTP and audio)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from agent import speaker as speaker_mod
from agent import streaming_tts
from agent.speaker import Speaker
from agent.streaming_tts import StreamingTTS, get_agent_tts, pcm_only
from anshin_core.config import Settings
from anshin_core.speech.tts_base import AudioChunk
from conftest import FakeSource, FakeTTS

S = Settings(_env_file=None, sarvam_api_key="test", sarvam_base_url="https://sarvam.test")


async def parts(*items: bytes):
    for x in items:
        yield x


@pytest.mark.parametrize("header", [b"", b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 20 + b"data\0\0\0\0"])
@pytest.mark.parametrize("size", [1, 3, 7, 500])
async def test_pcm_is_whole_samples_with_or_without_a_wav_header(header, size):
    audio = bytes(range(1, 101))
    raw = header + audio
    pieces = [raw[i : i + size] for i in range(0, len(raw), size)]
    got = [p async for p in pcm_only(parts(*pieces))]
    assert b"".join(got) == audio and all(len(p) % 2 == 0 for p in got)


def tts(handler) -> tuple[StreamingTTS, FakeTTS]:
    normal = FakeTTS()
    client = httpx.AsyncClient(
        base_url="https://sarvam.test", transport=httpx.MockTransport(handler)
    )
    return StreamingTTS(normal, S, client), normal


async def test_request_and_audio():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content), path=req.url.path)
        return httpx.Response(200, content=b"\1\0" * 4000)

    t, normal = tts(handler)
    chunks = [c async for c in t.synthesize("Hello.", lang="kn", style="calm")]
    assert b"".join(c.pcm for c in chunks) == b"\1\0" * 4000 and len(chunks) > 1
    assert seen["path"] == "/text-to-speech/stream" and seen["language_code"] == "kn-IN"
    assert seen["output_audio_codec"] == "linear16" and seen["pace"] < 1
    assert not normal.lines


@pytest.mark.parametrize("bad", [httpx.Response(500), httpx.Response(200, content=b"")])
async def test_stream_failure_uses_the_normal_request(bad):
    t, normal = tts(lambda _req: bad)
    assert [c async for c in t.synthesize("Hello.", lang="en")]
    assert normal.lines == ["Hello."]


def test_streaming_is_on_and_can_be_switched_off(monkeypatch):
    assert get_agent_tts(S).streaming
    odd_rate = S.model_copy(update={"sarvam_tts_sample_rate": 48000})  # refused by the stream
    assert not getattr(get_agent_tts(odd_rate), "streaming", False)
    monkeypatch.setattr(streaming_tts, "STREAM_TTS", False)
    assert not getattr(get_agent_tts(S), "streaming", False)


class SlowStream:
    """Three chunks, the later ones held back until the test lets them go."""

    streaming = True

    def __init__(self, *, breaks: bool = False) -> None:
        self.gate = asyncio.Event()
        self.breaks = breaks

    async def synthesize(self, sentence, *, lang, style="normal", sentence_index=0):
        yield AudioChunk(pcm=b"\1\0" * 1600)
        await self.gate.wait()
        if self.breaks:
            raise RuntimeError("connection lost")
        yield AudioChunk(pcm=b"\1\0" * 1600)


@pytest.fixture
def make_speaker(monkeypatch):
    monkeypatch.setattr(speaker_mod.rtc, "AudioSource", lambda *a: FakeSource())
    return lambda t: Speaker(None, t)


async def test_first_audio_plays_before_the_sentence_is_complete(make_speaker):
    t, heard = SlowStream(), asyncio.Event()
    task = asyncio.create_task(
        make_speaker(t).say(["One two three four five."], lang="en", on_first_audio=heard.set)
    )
    await asyncio.wait_for(heard.wait(), 1)
    assert not t.gate.is_set() and not task.done()
    t.gate.set()
    assert (await asyncio.wait_for(task, 1)).text == "One two three four five."


async def test_barge_in_during_a_stream_records_no_more_than_was_heard(make_speaker):
    t, heard = SlowStream(), asyncio.Event()
    sp = make_speaker(t)
    text = "One two three four five six seven eight nine ten eleven twelve."
    task = asyncio.create_task(sp.say([text], lang="en", on_first_audio=heard.set))
    await asyncio.wait_for(heard.wait(), 1)
    await asyncio.sleep(0.02)
    sp.stop()
    spoken = await asyncio.wait_for(task, 1)
    assert spoken.interrupted and len(spoken.text.split()) <= 3


async def test_broken_stream_is_not_repeated_and_not_recorded_as_said(make_speaker):
    t = SlowStream(breaks=True)
    t.gate.set()
    text = "One two three four five six seven eight."
    spoken = await asyncio.wait_for(make_speaker(t).say([text], lang="en"), 1)
    assert spoken.failed == [text] and spoken.text != text
