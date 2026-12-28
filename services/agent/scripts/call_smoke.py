"""Phone-call smoke test without a browser (A2.x / A3.3).

Joins a fresh LiveKit room as the caller, presses a key to pick the language, speaks WAV
clips from data/eval_audio (one per turn) and prints what the agent sends back: captions,
agent_status, and how many seconds of audio the agent spoke after each clip.

Run with the agent image (it has the LiveKit SDK):
    make call-smoke CLIPS="kn/demo_01_book_bp kn/demo_05_chest_pain" LANG_KEY=1

Env:
  CLIPS      separated by '|': an eval clip path without .wav, 'tts:<lang>:<text>' to
             synthesise the line with Sarvam TTS, or 'key:<digit>' to press a key
  CALLER     seeded patient id the call comes from (api caller ID); empty = unknown number
  LANG_KEY   1 kn, 2 hi, 3 en; empty = detect
  WAIT_S     seconds to listen after each clip (default 20)
  QUIET_S    agent silence that ends a turn (default 3)
  CHAOS      a /dev failure flag to switch on before clip number CHAOS_AT (1-based), and
             off at the end
  BARGE_IN_S if set: speak the next clip this many seconds after the agent starts
             replying, to test barge-in (BARGE_IN_LAST: only over the last reply)
  REPEAT     play the clips this many times (latency: at least 30 turns in total)
  STAFF_JOIN if set: a nurse joins through the escalation's /join afterwards
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import time
import wave
from pathlib import Path

import httpx
import numpy as np
from livekit import rtc

SR = 16000
FRAME = SR // 100  # 10 ms
DATA = Path(os.getenv("DATA_DIR", "/data")) / "eval_audio"
URL = os.getenv("LIVEKIT_URL", "ws://livekit:7880")
API = os.getenv("API_INTERNAL_URL", "http://api:8000")


def _wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data)) as w:
        rate, a = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    if rate != SR:  # linear resample to 16 kHz
        x = np.linspace(0, len(a) - 1, int(len(a) * SR / rate))
        a = np.interp(x, np.arange(len(a)), a).astype(np.int16)
    return a


async def pcm(clip: str) -> np.ndarray:
    if clip.startswith("tts:"):  # needs SARVAM_API_KEY (the agent service's env has it)
        from anshin_core.speech import SarvamTTS

        _, lang, text = clip.split(":", 2)
        tts = SarvamTTS()
        try:
            return _wav(await tts.wav(text, lang=lang))
        finally:
            await tts.aclose()
    return _wav((DATA / f"{clip}.wav").read_bytes())


def _loud(a: np.ndarray) -> bool:
    """Speech energy, not silence."""
    return bool(a.size) and float(np.abs(a.astype(np.int32)).mean()) > 200


def summary(waits: list[float], silent: int) -> str:
    """What the caller waited, in ms, measured at the caller's end of the call."""
    if not waits:
        return f"latency: no reply was heard in {silent} turns"
    ms = np.array(waits) * 1000
    p50, p95 = np.percentile(ms, 50), np.percentile(ms, 95)
    return (
        f"latency from the caller's last word to the first audible reply, {len(ms)} turns: "
        f"p50 {p50:.0f} ms, p95 {p95:.0f} ms, max {ms.max():.0f} ms; no reply: {silent}"
    )


def label(clip: str) -> str:
    if clip.startswith("key:"):
        return f"[keypad {clip[4:]}]"
    if clip.startswith("tts:"):
        return clip.split(":", 2)[2]
    return (DATA / f"{clip}.txt").read_text(encoding="utf-8").strip()


class Caller:
    def __init__(self, lang: str) -> None:
        self.room = rtc.Room()
        self.source = rtc.AudioSource(SR, 1)
        self.lang = lang
        self.t0 = time.monotonic()
        self.agent_audio_s = 0.0
        self.agent_last_voice = 0.0
        self.agent_first_voice: float | None = None
        self.status: dict = {}

    def log(self, msg: str) -> None:
        print(f"[{time.monotonic() - self.t0:6.1f}s] {msg}", flush=True)

    async def join(self, caller: str | None) -> None:
        # The same token endpoint as the browser, so caller ID (metadata) is real.
        r = httpx.post(
            f"{API}/api/livekit/token",
            json={"lang": self.lang, "display_name": "Smoke caller", "caller_patient_id": caller},
            timeout=10,
        )
        r.raise_for_status()
        room, token = r.json()["room"], r.json()["token"]
        self.room_name = room

        @self.room.on("data_received")
        def _data(packet: rtc.DataPacket) -> None:
            body = json.loads(packet.data.decode())
            if packet.topic == "agent_status":
                self.status = body
            if packet.topic == "captions" and not body.get("final"):
                self.log(f"partial  {body['text']}")
                return
            self.log(f"{packet.topic:8} {json.dumps(body, ensure_ascii=False)}")

        @self.room.on("track_subscribed")
        def _track(track, *_):
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                asyncio.ensure_future(self._listen(track))

        await self.room.connect(URL, token)
        track = rtc.LocalAudioTrack.create_audio_track("mic", self.source)
        await self.room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        self.log(f"joined {room}")

    async def _listen(self, track) -> None:
        async for ev in rtc.AudioStream(track, sample_rate=SR, num_channels=1):
            a = np.frombuffer(bytes(ev.frame.data), dtype=np.int16)
            if _loud(a):
                now = time.monotonic()
                self.agent_audio_s += a.size / SR
                self.agent_last_voice = now
                if self.agent_first_voice is None:
                    self.agent_first_voice = now

    async def silence(self, seconds: float) -> None:
        zeros = np.zeros(FRAME, dtype=np.int16)
        for _ in range(int(seconds * 100)):
            await self.source.capture_frame(rtc.AudioFrame(zeros.tobytes(), SR, 1, FRAME))

    async def speak(self, samples: np.ndarray) -> None:
        for i in range(0, len(samples) - FRAME + 1, FRAME):
            chunk = samples[i : i + FRAME]
            await self.source.capture_frame(rtc.AudioFrame(chunk.tobytes(), SR, 1, FRAME))

    def speech_ends_at(self, samples: np.ndarray) -> float:
        """When the caller's last word leaves the microphone: call right after ``speak``."""
        voiced = [i for i in range(0, len(samples), FRAME) if _loud(samples[i : i + FRAME])]
        tail = len(samples) - (voiced[-1] + FRAME) if voiced else 0
        return time.monotonic() + self.source.queued_duration - max(tail, 0) / SR

    async def wait_quiet(self, timeout: float, quiet_s: float | None = None) -> None:
        """Keep the mic open (silence) until the agent has spoken and then been quiet for
        ``quiet_s`` (a reply can pause between sentences while the next one is made)."""
        end = time.monotonic() + timeout
        quiet_s = quiet_s if quiet_s is not None else float(os.getenv("QUIET_S") or 3)
        while time.monotonic() < end:
            await self.silence(0.5)
            spoke = self.agent_first_voice is not None
            if spoke and time.monotonic() - self.agent_last_voice > quiet_s:
                return

    async def key(self, digit: str) -> None:
        await self.room.local_participant.publish_data(
            json.dumps({"digit": digit}), reliable=True, topic="dtmf"
        )
        self.log(f"pressed  {digit}")


async def main() -> None:
    clips = [c.strip() for c in os.getenv("CLIPS", "kn/demo_01_book_bp").split("|") if c.strip()]
    clips *= int(os.getenv("REPEAT") or 1)
    lang_key = os.getenv("LANG_KEY", "1")
    wait_s = float(os.getenv("WAIT_S", "20"))
    barge_in = os.getenv("BARGE_IN_S")
    lang = {"1": "kn", "2": "hi", "3": "en"}.get(lang_key, "kn")
    c = Caller(lang)
    await c.join(os.getenv("CALLER") or None)

    for _ in range(180):  # the agent greets once the speech models are ready
        await c.silence(0.5)
        if c.agent_first_voice:
            break
    if lang_key:
        await c.key(lang_key)
        c.agent_first_voice = None  # wait for the greeting in the chosen language
    await c.wait_quiet(40)
    await c.silence(2.0)  # let the greeting fully finish before the first line

    chaos, chaos_at = os.getenv("CHAOS"), int(os.getenv("CHAOS_AT") or 1)
    try:
        await talk(c, clips, wait_s, barge_in, chaos, chaos_at)
    finally:
        if chaos:
            set_chaos(chaos, False)
    if os.getenv("STAFF_JOIN"):
        await staff_joins(c)
    await c.room.disconnect()


def set_chaos(flag: str, on: bool) -> None:
    httpx.put(f"{API}/api/chaos/{flag}", json={"enabled": on}, timeout=10).raise_for_status()
    print(f"chaos {flag} -> {'on' if on else 'off'}", flush=True)


async def talk(c, clips, wait_s, barge_in, chaos, chaos_at) -> None:
    waits, silent = [], 0
    for i, clip in enumerate(clips):
        if chaos and i + 1 == chaos_at:
            set_chaos(chaos, True)
        c.agent_audio_s, c.agent_first_voice = 0.0, None
        c.log(f"speaking: {label(clip)}")
        sent = time.monotonic()
        if clip.startswith("key:"):
            await c.key(clip[4:])
        else:
            samples = await pcm(clip)
            await c.speak(samples)
            sent = c.speech_ends_at(samples)
            await c.silence(1.0)  # end of turn for the VAD
        # BARGE_IN_LAST: only the last clip is spoken over the agent's reply
        barge_here = i + 1 < len(clips) and (not os.getenv("BARGE_IN_LAST") or i + 2 == len(clips))
        if barge_in and barge_here:
            while c.agent_first_voice is None and time.monotonic() - sent < wait_s:
                await c.silence(0.1)
            await c.silence(float(barge_in))
            c.log(f"agent spoke {c.agent_audio_s:.1f}s, now talking over it")
            continue
        await c.wait_quiet(wait_s)
        first = f"{c.agent_first_voice - sent:.2f}s" if c.agent_first_voice else "never"
        c.log(f"agent audio after clip: {c.agent_audio_s:.1f}s (first voice after {first})")
        if clip.startswith("key:"):
            continue
        if c.agent_first_voice:
            waits.append(c.agent_first_voice - sent)
        else:
            silent += 1
    c.log(summary(waits, silent))


async def staff_joins(c: Caller) -> None:
    """J3.1: a nurse joins through /join; after that the agent must stay silent."""
    esc = None
    for _ in range(30):  # the escalation appears once STT + safety have run
        queue = httpx.get(f"{API}/api/dashboard/nurse-queue", timeout=10).json()
        esc = next((e for e in queue if e["call_id"] == c.room_name), None)
        if esc:
            break
        await c.silence(1.0)
    if esc:
        s = esc["summary"]
        c.log(f"nurse queue: {s.get('patient_label')} | {s.get('reason')}")
    if esc is None:
        c.log("no escalation for this call, so no staff join")
        return
    r = httpx.post(
        f"{API}/api/dashboard/escalations/{esc['id']}/join", json={"staff": "Nurse Kavya"}
    )
    r.raise_for_status()
    nurse = rtc.Room()
    await nurse.connect(URL, r.json()["token"])
    c.log(f"staff joined as {r.json()['identity']} (escalation {esc['status']} -> joined)")
    await c.silence(2.0)
    c.agent_audio_s, c.agent_first_voice = 0.0, None
    await c.speak(await pcm("tts:en:Hello? Is anyone there? Please help my mother."))
    await c.silence(12.0)
    c.log(f"agent audio after staff joined: {c.agent_audio_s:.1f}s (expected 0)")
    await nurse.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
