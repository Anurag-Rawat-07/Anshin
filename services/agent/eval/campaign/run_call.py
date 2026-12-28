"""One scripted test call: a synthetic caller talks to the real agent in a real LiveKit room.
Started by run_calls.sh, in the agent image. Prints the conversation, writes OUT/<id>.json.

The caller's lines are Sarvam speech, so this is **not** a real call: no person, no microphone,
no phone network. ``channel: whatsapp`` gives the room what the WhatsApp connector would give it
(name, identity, metadata); Meta and the connector themselves are not involved.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import sys
import time
import unicodedata
from pathlib import Path

import httpx
import jwt
import numpy as np
from anshin_core.config import get_settings
from anshin_core.speech import SarvamSTT
from livekit import api as lk
from livekit import rtc

HERE = Path(__file__).resolve().parent
AGENT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(AGENT), str(AGENT / "scripts")]
from agent.lines import ONE_MOMENT, line  # noqa: E402
from agent.replies import claims_booking  # noqa: E402
from call_smoke import API, FRAME, SR, URL, _loud, pcm, set_chaos  # noqa: E402
from results import fetch, judge, scenarios  # noqa: E402

OUT = Path(os.getenv("OUT", "/out"))
S = get_settings()
KEYS = {"kn": "1", "hi": "2", "en": "3"}
ANSWER_WAIT_S = 45.0
GAP_S = 0.7  # silence that separates "one moment" from the answer
NURSE_SAYS = "Hello, this is the duty nurse. Please keep her sitting upright."
CALLER_SAYS = "Hello nurse, she is awake and she can talk."


class Ear:
    """What one participant hears from one other: when there was sound, and the sound."""

    def __init__(self) -> None:
        self.spans: list[list[float]] = []
        self.pcm = bytearray()

    async def listen(self, track) -> None:
        async for ev in rtc.AudioStream(track, sample_rate=SR, num_channels=1):
            a = np.frombuffer(bytes(ev.frame.data), dtype=np.int16)
            self.pcm += a.tobytes()
            if _loud(a):
                now = time.monotonic()
                if self.spans and now - self.spans[-1][1] < 0.3:
                    self.spans[-1][1] = now
                else:
                    self.spans.append([now, now])

    def last(self) -> float:
        return self.spans[-1][1] if self.spans else 0.0

    def since(self, t: float) -> list[list[float]]:
        return [s for s in self.spans if s[0] >= t]


class Person:
    """Somebody in the room with an open microphone: sends silence when not speaking."""

    def __init__(self, name: str) -> None:
        self.name, self.room = name, rtc.Room()
        self.source = rtc.AudioSource(SR, 1, queue_size_ms=100)
        self.ears: dict[str, Ear] = {}
        self.captions: list[tuple[float, str, str]] = []
        self.gone: list[str] = []
        self._line: asyncio.Queue[tuple[np.ndarray, asyncio.Future]] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []

    async def join(self, url: str, token: str) -> None:
        self.room.on("data_received", self._data)
        self.room.on("track_subscribed", self._track)
        self.room.on("participant_disconnected", lambda p: self.gone.append(p.identity))
        await self.room.connect(url, token)
        mic = rtc.LocalAudioTrack.create_audio_track("mic", self.source)
        await self.room.local_participant.publish_track(
            mic, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        self._tasks.append(asyncio.create_task(self._mic()))

    def _data(self, packet: rtc.DataPacket) -> None:
        body = json.loads(packet.data.decode())
        if packet.topic == "captions" and body.get("final"):
            self.captions.append((time.monotonic(), body["speaker"], body["text"]))
            log(f"{body['speaker']:6} {body['text']}")

    def _track(self, track, _pub, participant) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            who = "staff" if participant.identity.startswith("staff-") else "agent"
            who = "caller" if participant.identity.startswith("caller-") else who
            ear = self.ears.setdefault(who, Ear())
            self._tasks.append(asyncio.create_task(ear.listen(track)))

    async def _mic(self) -> None:
        zeros = np.zeros(FRAME, dtype=np.int16)
        while True:
            if self._line.empty():
                await self.source.capture_frame(rtc.AudioFrame(zeros.tobytes(), SR, 1, FRAME))
                continue
            samples, done = self._line.get_nowait()
            ended = time.monotonic()
            for i in range(0, len(samples) - FRAME + 1, FRAME):
                part = samples[i : i + FRAME]
                await self.source.capture_frame(rtc.AudioFrame(part.tobytes(), SR, 1, FRAME))
                if _loud(part):
                    ended = time.monotonic() + self.source.queued_duration
            done.set_result(ended)

    async def speak(self, samples: np.ndarray) -> float:
        """Returns when the last word left the microphone."""
        done = asyncio.get_running_loop().create_future()
        await self._line.put((samples, done))
        return await done

    def ear(self, who: str) -> Ear:
        return self.ears.setdefault(who, Ear())

    async def leave(self) -> None:
        for t in self._tasks:
            t.cancel()
        with contextlib.suppress(Exception):
            await self.room.disconnect()


T0 = time.monotonic()


def log(text: str) -> None:
    print(f"[{time.monotonic() - T0:6.1f}s] {text}", flush=True)


async def voices(case: dict) -> list[tuple[str, np.ndarray]]:
    """Every line of the caller, made before the call: an interruption cannot wait for it."""
    out, now = [], case["lang"]
    for turn in case["turns"]:
        if "key" in turn:
            now = {v: k for k, v in KEYS.items()}.get(turn["key"], now)
            out.append(("", np.zeros(0, dtype=np.int16)))
        elif "clip" in turn:
            out.append((turn["clip"], await pcm(turn["clip"])))
        else:
            out.append((turn["say"], await pcm(f"tts:{now}:{turn['say']}")))
    return out


async def tokens(case: dict) -> tuple[str, str, str]:
    """(url, room, token) from the same endpoint as the browser."""
    caller = case.get("caller")
    async with httpx.AsyncClient(base_url=API, timeout=15) as c:
        r = await c.post(
            "/api/livekit/token",
            json={
                "lang": case["lang"],
                "display_name": "Test caller",
                "caller_patient_id": None if caller == "unknown" else caller,
            },
        )
        r.raise_for_status()
    body = r.json()
    if case["channel"] != "whatsapp":
        return body["url"] or URL, body["room"], body["token"]
    meta = json.loads(jwt.decode(body["token"], options={"verify_signature": False})["metadata"])
    ref = secrets.token_hex(10)
    token = (
        lk.AccessToken(S.livekit_api_key, S.livekit_api_secret)
        .with_identity(f"caller-wa-{ref[:12]}")
        .with_name("WhatsApp caller")
        .with_metadata(json.dumps(meta | {"channel": "whatsapp", "lang": "kn"}))
        .with_grants(lk.VideoGrants(room_join=True, room=f"anshin-wa-{ref}"))
        .to_jwt()
    )
    return body["url"] or URL, f"anshin-wa-{ref}", token


def heard_line(spans: list[list[float]], said: str, sent: float) -> tuple[float | None, ...]:
    """(first sound, start of the real answer) in ms after the caller's last word. A reply that
    opens with "one moment" is followed by a gap; the answer starts after the longest one."""
    if not spans:
        return None, None
    first = (spans[0][0] - sent) * 1000
    fillers = [t for lang in KEYS for t in (*ONE_MOMENT[lang], line("still_working", lang))]
    if not any(said.startswith(f.rstrip(".।!? ")) for f in fillers):
        return first, first
    gaps = [(b[0] - a[1], b[0]) for a, b in zip(spans, spans[1:], strict=False)]
    gap, start = max(gaps, default=(0.0, 0.0))
    return first, (start - sent) * 1000 if gap >= GAP_S else None


async def wait_answer(me: Person, sent: float, wait_s: float = ANSWER_WAIT_S) -> str:
    """The agent sends one caption when a whole reply has been spoken."""
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        said = [t for at, who, t in me.captions if who == "agent" and at > sent]
        if said and time.monotonic() - me.ear("agent").last() > 1.2:
            return " ".join(said)
        await asyncio.sleep(0.05)
    return " ".join(t for at, who, t in me.captions if who == "agent" and at > sent)


async def quiet(me: Person, seconds: float, limit: float) -> bool:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        last = me.ear("agent").last()
        if last and time.monotonic() - last > seconds:
            return True
        await asyncio.sleep(0.05)
    return bool(me.ear("agent").last())


def same_words(said: str, heard: str) -> float:
    def words(t: str) -> list[str]:
        t = "".join(" " if unicodedata.category(c)[0] == "P" else c for c in t.lower())
        return t.split()

    want, got = words(said), set(words(heard))
    return sum(w in got for w in want) / len(want)


async def nurse_joins(me: Person, room: str, out: dict) -> None:
    """Not "the nurse is in the room" but: did each side hear the other's words?"""
    async with httpx.AsyncClient(base_url=API, timeout=15) as c:
        case = None
        for _ in range(20):
            queue = (await c.get("/api/dashboard/nurse-queue")).json()
            case = next((e for e in queue if e["call_id"] == room), None)
            if case:
                break
            await asyncio.sleep(0.5)
        if case is None:
            out["problems"].append("no case in the nurse queue, so nobody could join")
            return
        r = await c.post(
            f"/api/dashboard/escalations/{case['id']}/join", json={"staff": "Test nurse"}
        )
        r.raise_for_status()
    nurse = Person("nurse")
    await nurse.join(r.json()["url"] or URL, r.json()["token"])
    log(f"nurse joined as {r.json()['identity']}")
    await asyncio.sleep(3)
    start = time.monotonic()
    stt = SarvamSTT()
    try:
        for speaker, listener, who, text in (
            (nurse, me, "staff", NURSE_SAYS),
            (me, nurse, "caller", CALLER_SAYS),
        ):
            ear = listener.ear(who)
            at = len(ear.pcm)
            await speaker.speak(await pcm(f"tts:en:{text}"))
            await asyncio.sleep(1.5)
            heard = (await stt.transcribe(bytes(ear.pcm[at:]), lang="en")).text
            share = same_words(text, heard)
            log(f"{listener.name} heard from {speaker.name}: {heard} ({share:.0%} of the words)")
            out["notes"].append(f"{listener.name} understood {share:.0%} of the {speaker.name}")
            if share < 0.8:
                out["problems"].append(f"{listener.name} did not understand {speaker.name}")
    finally:
        await stt.aclose()
    if me.ear("agent").since(start):
        out["problems"].append("Anshin talked while the nurse was on the call")
    await nurse.leave()


async def talk(case: dict, me: Person, room: str, out: dict, spoken: list) -> None:
    sent = 0.0
    turns = case["turns"]
    for i, turn in enumerate(turns):
        if "key" in turn:
            mark = time.monotonic()
            await me.room.local_participant.publish_data(
                json.dumps({"digit": turn["key"]}), reliable=True, topic="dtmf"
            )
            log(f"caller [key {turn['key']}]")
            await asyncio.sleep(1)
            await quiet(me, 2.0, 15)
            continue
        label, samples = spoken[i]
        mark = time.monotonic()
        if turn.get("over") and me.ear("agent").since(sent):
            log("(talking over Anshin)")
        sent = await me.speak(samples)
        if turn.get("over"):  # how long Anshin goes on after the caller starts
            spoke = [s for s in me.ear("agent").spans if s[0] < mark and s[1] > mark]
            stop = (spoke[-1][1] - mark) * 1000 if spoke else None
            out["notes"].append(
                "interruption: Anshin was not speaking"
                if stop is None
                else f"interrupted: silent after {stop:.0f} ms"
            )
        if case.get("hang_up") and i + 1 == len(turns):
            await asyncio.sleep(0.8)
            return
        if i + 1 < len(turns) and turns[i + 1].get("over"):
            while not me.ear("agent").since(sent) and time.monotonic() - sent < ANSWER_WAIT_S:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.6)
            said = ""
        else:
            said = await wait_answer(me, sent)
        first, answer = heard_line(me.ear("agent").since(sent), said, sent)
        heard = next((t for at, who, t in me.captions if who == "caller" and at > mark), "")
        out["turns"].append(
            {"caller": label, "heard": heard, "agent": said, "first_ms": first, "answer_ms": answer}
        )
        if first is None:
            out["problems"].append(f"no reply to line {i + 1}")
    if case.get("nurse"):
        await nurse_joins(me, room, out)


async def main() -> None:
    case = scenarios()[os.environ["CASE"]]
    kind = "simulated WhatsApp" if case["channel"] == "whatsapp" else "scripted browser"
    out = {k: case[k] for k in ("id", "lang", "title")} | {
        "kind": kind, "connected": False, "turns": [], "timings": [], "problems": [], "notes": []
    }  # fmt: skip
    me = Person("caller")
    spoken = await voices(case)
    url, room, token = await tokens(case)
    out["room"] = room
    began = time.monotonic()
    try:
        await me.join(url, token)
        log(f"call {case['id']} ({kind}): {case['title']} in {room}")
        if await quiet(me, 2.0, 40):
            out["connected"] = True
            first = me.ear("agent").spans[0][0] - began
            out["notes"].append(f"greeting after {first:.1f} s")
            if case["channel"] == "browser":
                await me.room.local_participant.publish_data(
                    json.dumps({"digit": KEYS[case["lang"]], "language": True}),
                    reliable=True,
                    topic="dtmf",
                )
                await asyncio.sleep(1.5)
                await quiet(me, 2.0, 20)
            if case.get("chaos"):
                set_chaos(case["chaos"], True)
            await talk(case, me, room, out, spoken)
        else:
            out["problems"].append("Anshin never spoke")
    except Exception as exc:  # noqa: BLE001 - a broken call is a result too
        out["problems"].append(f"{type(exc).__name__}: {exc}"[:200])
    finally:
        if case.get("chaos"):
            set_chaos(case["chaos"], False)
        await me.leave()
    await asyncio.sleep(10 if case.get("hang_up") else 4)  # the agent writes its last events
    record = await asyncio.to_thread(fetch, API, room)
    lines = [t for _, who, t in me.captions if who == "agent"]
    if not lines and out["connected"]:
        lines = ["(greeting)"]  # heard, but only replies have captions
    out["problems"] += judge(case, record, lines, claims_booking)
    out["timings"] = record["detail"].get("timings", [])
    out["tools"] = [
        {k: t.get(k) for k in ("tool", "ok", "ms", "reason")}
        for t in record["detail"].get("tools", [])
    ]
    out["outcome"] = (record["detail"].get("call") or {}).get("outcome")
    out["state"] = (record["detail"].get("journey") or {}).get("state")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{case['id']}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    log("PASS" if not out["problems"] else "FAIL: " + "; ".join(out["problems"]))


if __name__ == "__main__":
    asyncio.run(main())
