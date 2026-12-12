"""Streaming voice pipeline for one call. OWNER: Role A.

    caller audio -> LiveKit Silero VAD (turn-taking, barge-in)
      -> while speaking (only if STT_PARTIAL_INTERVAL_MS > 0): re-transcribe the growing
         buffer for live captions (each one is a paid Sarvam request, so off by default)
      -> end of turn: Sarvam Saaras STT, one request (SARVAM_STT_TIMEOUT_MS)
           -> on timeout or error: keypad, then callback
      -> safety (keywords + classifier) -> orchestrator.handle_turn (LLM proposes,
         state machine decides) -> output filter -> Sarvam Bulbul TTS, sentence by sentence

Stage timings are recorded per turn (end_of_turn, transcript, safety, llm_first_sentence,
filter_first_audio) and published as ``stage.timing``.

Language: the greeting is in the room's language hint, followed by a keypad menu
("1 ಕನ್ನಡ, 2 हिंदी, 3 English"). A key press, or else the language detected on the first
utterance, locks it; pressing 1, 2 or 3 later switches it. STT always gets that fixed
language (never re-detected), and prompts and TTS use it. It is stored on the journey
snapshot and in Redis (``anshin:call:<room>:lang``).

Browser data topics: ``captions`` {speaker, text, final},
``agent_status`` {voice, llm, lang, lang_locked, message}.
Keypad: topic ``dtmf`` {digit} (see keypad.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import replace

import httpx
import redis.asyncio as aioredis
from anshin_core.config import get_settings, key_status
from anshin_core.events.journey_events import publish
from anshin_core.identity.resolver import apply_caller, resolve_caller_hash
from anshin_core.journey import JourneySnapshot
from anshin_core.journey.states import Channel, Urgency
from anshin_core.keypad import keypad_prompt
from anshin_core.models import Event, SafetySignal, Turn
from anshin_core.orchestrator import apply_safety, handle_turn, safety_signals, save_journey
from anshin_core.resilience import chaos
from anshin_core.resilience.fallbacks import FallbackAction, on_stt_timeout
from anshin_core.resilience.timeouts import StageTimeout
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.speech import SpeechNotReady, get_stt, get_tts, speech_status
from anshin_core.speech.fallback_stt import get_fallback_stt
from anshin_core.speech.stt_base import Transcript
from anshin_core.store_http import HttpEngineStore, encode
from anshin_core.tools.context import CallContext
from anshin_core.tools.idempotency import RedisIdempotencyStore
from anshin_core.tracing.stage_timer import StageTimer
from livekit import rtc
from livekit.agents import vad as lk_vad

from .barge_in import SpokenText, trim_to_spoken
from .holding import holding_line
from .keypad import DTMF_TOPIC, parse_keypad
from .speaker import Speaker

log = logging.getLogger("anshin.pipeline")
IN_SR = 16000
MIN_PARTIAL_AUDIO_S = 0.5
SPEECH_POLL_S = 2.0
LANGS = ("kn", "hi", "en")
KEYPAD_LANG = {"1": "kn", "2": "hi", "3": "en"}
#: fixed lines synthesised once per call, so safety handoffs and holding lines play at once
WARM_LINES = (
    ("nurse_transfer", "calm"),
    ("front_desk", "calm"),
    ("one_moment", "normal"),
    ("checking_timings", "normal"),
    ("booking", "normal"),
)


class CallPipeline:
    def __init__(self, ctx, *, vad) -> None:  # ctx: livekit.agents.JobContext
        self.ctx = ctx
        self.room: rtc.Room = ctx.room
        self.vad = vad
        self.s = get_settings()
        self.redis = aioredis.from_url(self.s.redis_url, decode_responses=True)
        self.stt = get_stt(self.s)
        self.stt_fallback = get_fallback_stt(self.s)  # None for Sarvam: STT fails -> keypad
        self.tts = get_tts(self.s)
        self.speaker = Speaker(self.room, self.tts)
        self.lang = "kn"  # hint until locked
        self.lang_locked = False
        self.call_id = self.room.name
        self.voice_ready = False
        self.turn_index = 0
        self._started = time.monotonic()
        self._in_speech = False
        self._buffer = bytearray()
        self._turns: asyncio.Queue[tuple[bytes, float]] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        # A2.2: the same engine store as WhatsApp, over HTTP (the agent has no database).
        # The journey is provisional until verify_caller binds the patient's real journey.
        self.store = HttpEngineStore(
            self.s.api_internal_url, timeout_s=self.s.engine_store_timeout_ms / 1000
        )
        self.ctx_engine = CallContext(
            hospital_id=self.s.hospital_id,
            journey=JourneySnapshot(journey_id=f"call:{self.call_id}"),
            channel=Channel.VOICE,
            call_id=self.call_id,
            store=self.store,
            redis=self.redis,
            idempotency=RedisIdempotencyStore(self.redis),
        )
        self.caller_masked = "unknown number"
        self.caller_identity: str | None = None
        #: staff joined the room: Anshin stays silent from then on
        self.handed_over = False
        #: events from before the call knew its journey; stored once it binds
        self._unbound: list[Event] = []
        self._outcome: str | None = None
        self._engine_task: asyncio.Task | None = None
        self._said: list[str] = []  # LLM sentences of the current reply (not holding lines)
        self._history_mark = 0

    # ------------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        participant = await self.ctx.wait_for_participant()
        self.caller_identity = participant.identity
        meta: dict = {}
        with contextlib.suppress(ValueError, AttributeError):
            meta = json.loads(participant.metadata or "{}")
        self.lang = meta.get("lang", "kn")
        self.ctx_engine.lang = self.lang
        await self._resolve_caller(meta)
        await self.speaker.publish()
        self.room.on("track_subscribed", self._on_track)
        self.room.on("data_received", self._on_data)
        self.room.on("participant_connected", self._on_participant)
        for p in self.room.remote_participants.values():
            self._on_participant(p)
        for pub in participant.track_publications.values():
            if pub.track and pub.track.kind == rtc.TrackKind.KIND_AUDIO:
                self._on_track(pub.track, pub, participant)

        self._started = time.monotonic()
        await self._event(
            "call.started",
            {
                "channel": "voice",
                "lang": self.lang,
                "room": self.room.name,
                "caller_masked": self.caller_masked,
            },
        )
        self._tasks.append(asyncio.create_task(self._turn_worker()))
        await self._wait_for_voice()
        await self._say([holding_line("greeting", self.lang)])
        if not self.lang_locked:
            await self._language_menu()

        done = asyncio.Event()
        self.room.on("disconnected", lambda *_: done.set())

        def _left(p) -> None:  # only the caller hanging up ends the call (not staff)
            if getattr(p, "identity", None) == self.caller_identity:
                done.set()

        self.room.on("participant_disconnected", _left)
        await done.wait()
        for t in self._tasks:
            t.cancel()
        outcome = self._outcome or "info"
        escalated = self.ctx_engine.journey.state.value == "ESCALATED"
        if self.ctx_engine.journey.urgency is Urgency.HIGH or escalated:
            outcome = "escalated"
        duration_s = int(time.monotonic() - self._started)
        await self._event("call.ended", {"duration_s": duration_s, "outcome": outcome})
        with contextlib.suppress(Exception):
            await self.store.aclose()

    async def _resolve_caller(self, meta: dict) -> None:
        """Caller ID (demo: the 'Calling from' picker; the api sends only the number's
        hash). Known number -> the caller and their family links, not verified yet."""
        try:
            caller = await resolve_caller_hash(
                self.store, self.s.hospital_id, "phone", meta.get("caller_hash")
            )
        except Exception as exc:  # noqa: BLE001 - api down: treat as an unknown number
            log.warning("caller lookup failed: %s", exc)
            return
        apply_caller(self.ctx_engine, caller)
        if caller.known:
            self.caller_masked = meta.get("caller_masked") or "known number"
        log.info("caller %s", "known" if caller.known else "unknown number")

    async def _wait_for_voice(self) -> None:
        """Never crash while speech is down (no SARVAM_API_KEY): tell the browser and keep
        polling, so the call starts talking as soon as speech is ready."""
        while True:
            status = (await speech_status()).get("status")
            self.voice_ready = status == "ready"
            await self._status(status)
            if self.voice_ready:
                return
            await asyncio.sleep(SPEECH_POLL_S)

    # ------------------------------------------------------------------ audio in
    async def _status(self, voice: str | None = None) -> None:
        await self._data(
            "agent_status",
            {
                "voice": voice or ("ready" if self.voice_ready else "loading"),
                "llm": key_status(self.s)["LLM"].set,
                "lang": self.lang if self.lang_locked else None,
                "lang_locked": self.lang_locked,
                "message": None if self.voice_ready else self._voice_message(),
            },
        )

    def _voice_message(self) -> str:
        if not key_status(self.s)["SARVAM"].set:
            return "Key not set: SARVAM. Anshin cannot hear or speak on this call."
        return "Voice loading…"

    # ---------------------------------------------------------------- language
    async def _language_menu(self) -> None:
        """'1 ಕನ್ನಡ, 2 हिंदी, 3 English': each option spoken in its own language."""
        for lang in LANGS:
            if self.lang_locked:
                return
            await self._say([holding_line("language_menu", lang)], lang=lang)

    async def _lock_language(self, lang: str, source: str, *, switch: bool = False) -> None:
        """Fix the caller's language (never re-detected). Only a key press (``switch``)
        changes it again later in the call; speech recognition then gets the new one."""
        if self.lang_locked and not switch:
            return
        if lang not in LANGS:
            lang = self.lang if self.lang in LANGS else "kn"
        self.lang, self.lang_locked = lang, True
        self.ctx_engine.lang = lang
        self.ctx_engine.journey = replace(self.ctx_engine.journey, lang=lang)
        with contextlib.suppress(Exception):
            await self.redis.set(f"anshin:call:{self.call_id}:lang", lang, ex=86400)
        # Stored on the journey when the call binds to it (bind_journey); if it is bound
        # already, save it now.
        if self.ctx_engine.journey_persisted:
            with contextlib.suppress(Exception):
                await save_journey(self.ctx_engine)
        log.info("language locked to %s (%s)", lang, source)
        await self._status()
        self._tasks.append(asyncio.create_task(self.speaker.warm(WARM_LINES, lang)))

    def _on_track(self, track, publication, participant) -> None:
        # Only the caller is transcribed: a nurse who joins is never a 'caller turn'.
        if track.kind == rtc.TrackKind.KIND_AUDIO and participant.identity == self.caller_identity:
            self._tasks.append(asyncio.create_task(self._listen(track)))

    def _on_participant(self, participant) -> None:
        """Staff joined (nurse / front desk, J3.1): hand over. Anshin stops speaking at
        once and stays silent for the rest of the call; the person takes it from here."""
        if not participant.identity.startswith("staff-") or self.handed_over:
            return
        self.handed_over = True
        self.speaker.stop()
        log.info("staff joined (%s): handing over, Anshin goes silent", participant.identity)
        self._tasks.append(
            asyncio.create_task(
                self._data(
                    "agent_status",
                    {
                        "voice": "ready",
                        "llm": True,
                        "lang": self.lang,
                        "lang_locked": self.lang_locked,
                        "message": "A person from the hospital has joined.",
                    },
                )
            )
        )

    async def _listen(self, track: rtc.Track) -> None:
        audio = rtc.AudioStream(track, sample_rate=IN_SR, num_channels=1)
        vad_stream = self.vad.stream()

        async def feed() -> None:
            async for ev in audio:
                if self._in_speech:
                    self._buffer.extend(bytes(ev.frame.data))
                vad_stream.push_frame(ev.frame)

        feeder = asyncio.create_task(feed())
        partials: asyncio.Task | None = None
        try:
            async for ev in vad_stream:
                if ev.type == lk_vad.VADEventType.START_OF_SPEECH:
                    self._in_speech = True
                    self._buffer = bytearray()
                    if self.speaker.speaking:  # barge-in
                        self.speaker.stop()
                    partials = asyncio.create_task(self._partials())
                elif ev.type == lk_vad.VADEventType.END_OF_SPEECH:
                    self._in_speech = False
                    if partials:
                        partials.cancel()
                    pcm = b"".join(bytes(f.data) for f in ev.frames) or bytes(self._buffer)
                    ended_at = time.perf_counter() - float(getattr(ev, "silence_duration", 0.0))
                    await self._turns.put((pcm, ended_at))
        finally:
            feeder.cancel()

    async def _partials(self) -> None:
        """Live captions: re-transcribe the growing utterance every STT_PARTIAL_INTERVAL_MS.
        0 (the default) turns them off: on Sarvam each partial is a paid request."""
        interval = self.s.stt_partial_interval_ms / 1000
        if interval <= 0:
            return
        while self._in_speech:
            await asyncio.sleep(interval)
            # Before the language is locked, partials would need detection + a model per
            # second and would queue in front of the first final transcript: skip them.
            if not self.voice_ready or not self.lang_locked:
                continue
            if len(self._buffer) < IN_SR * 2 * MIN_PARTIAL_AUDIO_S:
                continue
            try:
                t = await self.stt.transcribe(bytes(self._buffer), lang=self._hint(), final=False)
            except Exception as exc:  # noqa: BLE001 - captions are best effort
                log.warning("partial transcript failed: %r", exc)
                continue
            log.info("partial (%d ms audio): %s", t.audio_ms or 0, t.text[:80])
            if self._in_speech and t.text:
                await self._data("captions", {"speaker": "caller", "text": t.text, "final": False})

    def _on_data(self, packet: rtc.DataPacket) -> None:
        if packet.topic != DTMF_TOPIC:
            return
        digit = parse_keypad(packet.data)
        if digit is not None:
            self._tasks.append(asyncio.create_task(self._keypad(digit)))

    async def _keypad(self, digit: str) -> None:
        # 1 ಕನ್ನಡ, 2 हिंदी, 3 English at any point in the call, except while a keypad
        # prompt is open (then 1 and 2 answer it, A4.1).
        if digit in KEYPAD_LANG and not self.ctx_engine.keypad_open:
            lang = KEYPAD_LANG[digit]
            if self.lang_locked and lang == self.lang:
                return
            first = self.turn_index == 0
            self.speaker.stop()
            await self._lock_language(lang, "keypad", switch=True)
            await self._say([holding_line("greeting" if first else "language_switched", lang)])
            return
        if digit == "0":  # a person, please -> front desk (nurse if urgency is HIGH)
            signal = SafetySignal(
                source="human_request", urgency=Urgency.MEDIUM, detail="pressed 0"
            )
            await self._safety_actions([signal], True)
            return
        if self.ctx_engine.keypad_open:  # answering the keypad prompt (STT failed, A4.1)
            self.speaker.stop()
            await self._turns.put((digit, None))

    # ------------------------------------------------------------------- turns
    async def _turn_worker(self) -> None:
        while True:
            pcm, ended_at = await self._turns.get()
            try:
                if ended_at is None:  # a keypad digit, in order with spoken turns
                    await self._handle_keypad(pcm)
                else:
                    await self._handle(pcm, ended_at)
            except Exception:  # noqa: BLE001 - one bad turn must not end the call
                log.exception("turn failed")

    def _hint(self) -> str:
        """Fixed language once locked; ``auto`` (detect) only until then."""
        return self.lang if self.lang_locked else "auto"

    async def _transcribe_final(self, pcm: bytes) -> Transcript | None:
        """STT -> (fallback STT, if one is configured) -> keypad (failure table row 1)."""
        providers = [self.stt, self.stt_fallback]
        tried_fallback = False
        for i, provider in enumerate(providers):
            if provider is None:
                continue
            if await chaos.is_failing(self.redis, chaos.FailureFlag.STT):
                await asyncio.sleep(self.stt.budget_ms(len(pcm) // 32) / 1000)
                err: Exception = StageTimeout("stt", self.stt.budget_ms(len(pcm) // 32))
            else:
                try:
                    return await provider.transcribe(pcm, lang=self._hint(), final=True)
                except SpeechNotReady:
                    self.voice_ready = False
                    self._tasks.append(asyncio.create_task(self._wait_for_voice()))
                    return None
                except Exception as exc:  # noqa: BLE001
                    err = exc
            tried_fallback = i == 1
            action = on_stt_timeout(
                fallback_available=self.stt_fallback is not None,
                fallback_already_tried=tried_fallback,
            )
            log.warning("stt failed (%s) -> %s", err, action)
            if action is FallbackAction.KEYPAD:
                break
        spoken = await self._say([keypad_prompt(self.ctx_engine)])
        await self._reply_event(spoken.text, spoken.interrupted)
        return None

    async def _handle_keypad(self, digit: str) -> None:
        """A digit answering the keypad prompt goes to the engine like a spoken turn."""
        if not self.voice_ready or self.handed_over:
            return
        self.turn_index += 1
        timer = StageTimer(self.turn_index, self.s.latency_budget_ms)
        timer.mark("end_of_turn")
        text = f"[keypad {digit}]"
        await self._data("captions", {"speaker": "caller", "text": text, "final": True})
        await self._event(
            "turn.transcript",
            {"turn": self.turn_index, "text": text, "lang": self.lang, "final": True},
            actor="caller",
        )
        turn = self._turn(text="", keypad=digit)
        spoken = await self._say(self._reply_sentences(turn, timer), timer=timer)
        await self._reply_event(spoken.text, spoken.interrupted)

    async def _handle(self, pcm: bytes, ended_at: float) -> None:
        if not self.voice_ready or self.handed_over:
            return
        self.turn_index += 1
        timer = StageTimer(self.turn_index, self.s.latency_budget_ms, t0=ended_at)
        timer.mark("end_of_turn")

        transcript = await self._transcribe_final(pcm)
        if transcript is None or not transcript.text:
            return
        timer.mark("transcript")
        self.ctx_engine.keypad_open = False  # heard again: digits go back to their usual use
        if not self.lang_locked:
            await self._lock_language(transcript.lang, "detected on first utterance")
        await self._data("captions", {"speaker": "caller", "text": transcript.text, "final": True})
        await self._event(
            "turn.transcript",
            {
                "turn": self.turn_index,
                "text": transcript.text,
                "lang": transcript.lang,
                "final": True,
            },
            actor="caller",
        )

        # Safety beside every turn, through the same engine code as text channels:
        # keywords always, classifier if it answers; urgency only rises on the journey.
        signals, available = await safety_signals(self.ctx_engine, transcript.text)
        timer.mark("safety")
        if await self._safety_actions(signals, available, timer=timer):
            await self._event("stage.timing", timer.result().model_dump())
            return

        calm = self.ctx_engine.journey.urgency is not Urgency.LOW
        style = "calm" if calm else "normal"
        turn = self._turn(text=transcript.text)
        spoken = await self._say(self._reply_sentences(turn, timer), style=style, timer=timer)
        await self._reply_event(spoken.text, spoken.interrupted)
        await self._event("stage.timing", timer.result().model_dump())
        if spoken.interrupted:
            await self._finish_interrupted_turn(spoken)

    async def _safety_actions(
        self, signals, classifier_available: bool, *, timer: StageTimer | None = None
    ) -> bool:
        """Run the engine's safety decision. HIGH: stop speaking mid-sentence, escalate
        (bookings paused) and say the nurse line in the calm voice. Returns True if the
        caller was handed to a person (no LLM reply this turn)."""
        speaking: asyncio.Task | None = None
        handed_off = False
        async for out in apply_safety(
            self.ctx_engine, signals, classifier_available=classifier_available
        ):
            if out.kind == "event" and out.event is not None:
                if out.event.type == "escalation.created":
                    self._outcome = "escalated"
                await self._emit(out.event)
            elif out.kind == "stop_speaking":
                self.speaker.stop()
                handed_off = True
            elif out.kind == "sentence" and out.text and speaking is None:
                # speak now, while the escalation is written and staff are paged
                speaking = asyncio.create_task(self._say([out.text], style="calm", timer=timer))
        if speaking is not None:
            spoken = await speaking
            await self._reply_event(spoken.text, spoken.interrupted)
        return handed_off

    def _turn(self, *, text: str, keypad: str | None = None) -> Turn:
        return Turn(
            journey_id=self.ctx_engine.journey.journey_id,
            channel=Channel.VOICE,
            index=self.turn_index,
            text=text,
            keypad=keypad,
            call_id=self.call_id,
        )

    async def _reply_sentences(self, turn: Turn, timer: StageTimer) -> AsyncIterator[str]:
        """LLM reply sentence by sentence, each through the output filter.

        The engine turn runs in its own task: a barge-in stops the *audio* (this generator
        is closed) but never the turn, so a booking that is under way still finishes and
        is recorded. What was not heard is trimmed from the history afterwards."""
        if not key_status(self.s)["LLM"].set and not self.s.demo_script:
            timer.mark("llm_first_sentence")
            yield holding_line("llm_key_not_set", self.lang)
            return
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._said = []
        self._history_mark = len(self.ctx_engine.history)
        self._engine_task = asyncio.create_task(self._run_engine(turn, queue))
        while (text := await queue.get()) is not None:
            timer.mark("llm_first_sentence")
            yield text

    async def _run_engine(self, turn: Turn, queue: asyncio.Queue) -> None:
        try:
            # Safety already ran beside STT, so the engine skips its own pass.
            async for out in handle_turn(self.ctx_engine, turn, settings=self.s, run_safety=False):
                if out.kind == "event" and out.event is not None:
                    self._note_outcome(out.event)
                    await self._emit(out.event)
                    continue
                if out.kind == "stop_speaking":
                    self.speaker.stop()
                    break
                if out.kind not in ("sentence", "holding_line") or not out.text:
                    continue
                filtered = filter_sentence(out.text, lang=self.lang)
                if out.kind == "sentence":
                    self._said.append(filtered.text)
                await queue.put(filtered.text)
                if not filtered.allowed:
                    break
        except Exception:  # noqa: BLE001 - one failed turn must not end the call
            log.exception("engine turn failed")
            await queue.put(holding_line("engine_not_ready", self.lang))
        finally:
            await queue.put(None)

    async def _finish_interrupted_turn(self, spoken) -> None:
        """After a barge-in: let the engine turn finish (its tools and events count), then
        keep in the LLM history only what the caller actually heard."""
        task = getattr(self, "_engine_task", None)
        if task is not None:
            with contextlib.suppress(Exception):
                await task
        last = None
        for msg in self.ctx_engine.history[self._history_mark :]:
            if msg.role == "assistant" and msg.content:
                msg.content = trim_to_spoken(str(msg.content), self._said, spoken)
                last = msg
        if last is not None:
            last.content = f"{last.content} (the caller interrupted here)".strip()

    # ------------------------------------------------------------------ output
    async def _say(
        self,
        sentences,
        *,
        style="normal",
        timer: StageTimer | None = None,
        lang: str | None = None,
    ):
        def first_audio() -> None:
            if timer:
                timer.mark("filter_first_audio")

        if self.handed_over:  # a person has the call now
            return SpokenText()
        return await self.speaker.say(
            sentences, lang=lang or self.lang, style=style, on_first_audio=first_audio
        )

    async def _reply_event(self, text: str, interrupted: bool) -> None:
        if not text and self.handed_over:
            return
        if text:  # nothing heard (cut off before the first word): no empty caption
            await self._data("captions", {"speaker": "agent", "text": text, "final": True})
        await self._event(
            "turn.reply",
            {
                "turn": self.turn_index,
                "text": text,
                "interrupted": interrupted,
                "sources": list(self.ctx_engine.turn_sources),
            },
            actor="agent",
        )

    async def _data(self, topic: str, payload: dict) -> None:
        with contextlib.suppress(Exception):
            await self.room.local_participant.publish_data(
                json.dumps(payload, ensure_ascii=False), reliable=True, topic=topic
            )

    async def _event(self, type_: str, payload: dict, actor: str = "system") -> None:
        bound = self.ctx_engine.journey_persisted
        await self._emit(
            Event(
                type=type_,
                hospital_id=self.s.hospital_id,
                journey_id=self.ctx_engine.journey.journey_id if bound else None,
                call_id=self.call_id,
                channel=Channel.VOICE,
                actor=actor,
                payload=payload,
            )
        )

    async def _emit(self, event: Event) -> None:
        """Publish live. Events from before the journey is known are kept, and stored on
        the journey as soon as the call binds to it, so the call detail shows the whole
        call (they are not broadcast twice)."""
        if self.ctx_engine.journey_persisted and self._unbound:
            await self._flush_unbound()  # first, so the stored order matches the call
        await publish(self.redis, event)
        if not self.ctx_engine.journey_persisted:
            self._unbound.append(event)

    async def _flush_unbound(self) -> None:
        jid = self.ctx_engine.journey.journey_id
        events = [e.model_copy(update={"journey_id": jid}) for e in self._unbound]
        self._unbound = []
        try:
            async with httpx.AsyncClient(
                base_url=self.s.api_internal_url,
                timeout=self.s.engine_store_timeout_ms / 1000,
            ) as client:
                await client.post(
                    "/internal/engine/persist_events",
                    json=[encode(e.model_dump(mode="json")) for e in events],
                )
        except httpx.HTTPError as exc:
            log.warning("could not store %d early events: %s", len(events), exc)

    def _note_outcome(self, event: Event) -> None:
        """call.ended outcome from what the tools actually did in this call."""
        if event.type != "tool.result" or not event.payload.get("ok"):
            return
        tool = event.payload.get("tool")
        if tool == "book_slot":
            self._outcome = "booked"
        elif tool == "reschedule":
            self._outcome = "rescheduled"
        elif tool == "escalate":
            self._outcome = "escalated"
        elif tool == "create_callback" and self._outcome is None:
            self._outcome = "callback"
