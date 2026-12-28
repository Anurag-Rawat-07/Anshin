"""Simulated calls for the voice agent: a fake room, fake speech and the in-memory engine
store. No network, no keys, no LiveKit server. These prove the agent's own decisions, not
that anybody can hear anything: that needs a real call.

Run from the repo root (see docs/WORKSTREAM_A.md):
    PYTHONPATH=packages/anshin_core:services/agent pytest services/agent/tests
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import fakeredis
import pytest_asyncio

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "services/agent"), str(ROOT / "packages/anshin_core/tests")]

from agent import pipeline as pl  # noqa: E402
from agent import staff as staff_mod  # noqa: E402
from anshin_core.config import Settings  # noqa: E402
from anshin_core.speech.stt_base import Transcript  # noqa: E402
from anshin_core.speech.tts_base import AudioChunk  # noqa: E402
from fakes import FakeHospital, ScriptedLLM, classifier, demo_store  # noqa: E402


class FakeSource:
    queued_duration = 0.0

    def __init__(self) -> None:
        self.playing = self.most_at_once = 0
        self.hold: asyncio.Event | None = None  # sentences "play" until it is set

    async def capture_frame(self, frame) -> None:
        await asyncio.sleep(0)

    async def wait_for_playout(self) -> None:
        self.playing += 1
        self.most_at_once = max(self.most_at_once, self.playing)
        try:
            await (self.hold.wait() if self.hold else asyncio.sleep(0))
        finally:
            self.playing -= 1

    def clear_queue(self) -> None: ...


class FakeRoom:
    name = "call-test"

    def __init__(self) -> None:
        self.remote_participants: dict[str, SimpleNamespace] = {}
        self.handlers: dict[str, list] = {}
        self.data: list[tuple[str, dict]] = []
        self.published = False
        self.local_participant = SimpleNamespace(
            publish_data=self._publish_data, publish_track=self._publish_track
        )

    async def _publish_data(self, payload, *, reliable=True, topic="") -> None:
        self.data.append((topic, json.loads(payload)))

    async def _publish_track(self, *_a) -> None:
        self.published = True

    def on(self, name, fn) -> None:
        self.handlers.setdefault(name, []).append(fn)

    def fire(self, name, *args) -> None:
        for fn in self.handlers.get(name, []):
            fn(*args)

    def join(self, identity: str, metadata: str = "{}"):
        p = SimpleNamespace(identity=identity, metadata=metadata, track_publications={})
        self.remote_participants[identity] = p
        self.fire("participant_connected", p)
        return p

    def leave(self, identity: str, reason: int | None = None) -> None:
        p = self.remote_participants.pop(identity)
        p.disconnect_reason = reason
        self.fire("participant_disconnected", p)


class FakeTTS:
    """Records every line. ``fail`` is how many requests fail first."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.fail = 0
        self.delay = 0.0
        self.requests = 0

    async def synthesize(self, sentence, *, lang, style="normal", sentence_index=0):
        self.requests += 1
        await asyncio.sleep(self.delay)
        if self.fail > 0:
            self.fail -= 1
            raise RuntimeError("tts down")
        self.lines.append(sentence.strip())
        yield AudioChunk(
            sentence_index=sentence_index, pcm=b"\0\0" * 1600, sample_rate=16000, is_last=True
        )


class FakeSTT:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.delay = 0.0
        self.down = False

    def budget_ms(self, _ms: int) -> int:
        return 1

    async def transcribe(self, pcm, *, lang, final=True) -> Transcript:
        await asyncio.sleep(self.delay)
        if self.down:
            raise RuntimeError("stt down")
        return Transcript(
            text=self.texts.pop(0), lang="en" if lang == "auto" else lang, is_final=final
        )


class Call:
    """One simulated call, and the ways a test drives it."""

    def __init__(self, pipe, room, tts, stt, store) -> None:
        self.p, self.room, self.tts, self.stt, self.store = pipe, room, tts, stt, store
        self.events: list = []
        self.task: asyncio.Task | None = None

    async def start(self, *, known: bool = True, **meta) -> None:
        self.room.join("caller-1", json.dumps({"lang": "en", **meta}))
        self.task = asyncio.create_task(self.p.run())
        await self.until(lambda: self.p.voice_ready and not self.p.speaker.speaking)
        await self.p._lock_language("en", "test")
        self.p.speaker.stop()
        if known:
            self.p.ctx_engine.caller_known = True
            self.p.ctx_engine.caller_patient_id = "pat_lakshmi"

    def says(self, text: str, seconds: float = 1.0) -> None:
        self.stt.texts.append(text)
        self.p._turns.put_nowait((b"\0\0" * int(16000 * seconds), 0.0))

    def speaks(self, text: str, seconds: float = 1.0) -> None:
        """As the voice detector does it: cut Anshin off, then hear them at once."""
        self.starts_speaking()
        self.p._in_speech = False
        self.stt.texts.append(text)
        heard = asyncio.create_task(self.p._hear(b"\0\0" * int(16000 * seconds), 0.0))
        self.p._turns.put_nowait((heard, 0.0))

    def starts_speaking(self) -> None:
        self.p._in_speech = True
        if self.p.speaker.speaking:
            self.p._barged = True
            self.p.speaker.stop()

    def llm(self, *rounds) -> ScriptedLLM:
        self.p.llm = ScriptedLLM(list(rounds))
        return self.p.llm

    def verified(self) -> None:
        """After "verify_caller": Lakshmi herself, ready to book."""
        ctx = self.p.ctx_engine
        ctx.caller_verified, ctx.patient_id = True, "pat_lakshmi"
        ctx.can_book_for, ctx.relations = frozenset({"pat_lakshmi"}), {"pat_lakshmi": "self"}

    async def until(self, cond, timeout: float = 3.0) -> None:
        async def wait() -> None:
            while not cond():
                await asyncio.sleep(0.005)

        await asyncio.wait_for(wait(), timeout)

    async def idle(self) -> None:
        await asyncio.sleep(0.02)
        await self.until(
            lambda: not (self.p._busy or self.p._turns.qsize() or self.p.speaker.speaking)
        )

    async def hang_up(self) -> None:
        self.room.leave("caller-1")
        await asyncio.wait_for(self.task, 5)

    @property
    def heard(self) -> str:
        """Everything the caller heard after the greeting. (``tts.lines`` also has lines that
        were only made in advance, and not the ones that came from the cache.)"""
        return " ".join(e.payload["text"] for e in self.events if e.type == "turn.reply")

    def spoken(self, key: str) -> int:
        from agent.lines import LINES

        return self.tts.lines.count(LINES[key]["en"])

    @property
    def outcome(self) -> str:
        return next(e.payload["outcome"] for e in self.events if e.type == "call.ended")


@pytest_asyncio.fixture
async def call(monkeypatch):
    room, tts, stt, store = FakeRoom(), FakeTTS(), FakeSTT(), demo_store()
    settings = Settings(_env_file=None, staff_wait_s=60, sarvam_api_key="", llm_api_key="")
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(pl, "get_settings", lambda: settings)
    monkeypatch.setattr(pl.aioredis, "from_url", lambda *a, **k: redis)
    monkeypatch.setattr(pl, "get_agent_stt", lambda s: stt)
    monkeypatch.setattr(pl, "get_fallback_stt", lambda s: None)
    monkeypatch.setattr(pl, "get_agent_tts", lambda s: tts)
    monkeypatch.setattr(pl, "HttpEngineStore", lambda *a, **k: store)
    monkeypatch.setattr("agent.speaker.rtc.AudioSource", lambda *a: FakeSource())
    monkeypatch.setattr(
        "agent.speaker.rtc.LocalAudioTrack",
        SimpleNamespace(create_audio_track=lambda *a: None),
    )
    monkeypatch.setattr(staff_mod, "REJOIN_GRACE_S", 0.02)

    async def ready():
        return {"status": "ready"}

    async def caller():
        return next(iter(room.remote_participants.values()))

    monkeypatch.setattr(pl, "speech_status", ready)
    pipe = pl.CallPipeline(SimpleNamespace(room=room, wait_for_participant=caller), vad=None)
    c = Call(pipe, room, tts, stt, store)

    async def record(_redis, event) -> None:
        c.events.append(event)

    async def no_early_events() -> None:
        pipe._unbound = []

    monkeypatch.setattr(pl, "publish", record)
    monkeypatch.setattr(pipe, "_flush_unbound", no_early_events)
    c.hospital = FakeHospital()
    pipe.ctx_engine.http = c.hospital.client()
    pipe.ctx_engine.classify = classifier("ok", "LOW")
    yield c
    pipe._ended.set()
    if c.task:
        await asyncio.wait([c.task], timeout=5)
    for t in pipe._tasks:
        t.cancel()
