"""Streaming voice pipeline for one call. OWNER: Role A.

    caller audio -> LiveKit Silero VAD (turn-taking, barge-in)
      -> while speaking (only if STT_PARTIAL_INTERVAL_MS > 0): re-transcribe the growing
         buffer for live captions (each one is a paid Sarvam request, so off by default)
      -> end of turn: Sarvam Saaras STT, one request (SARVAM_STT_TIMEOUT_MS)
           -> on timeout or error: keypad, then callback
      -> safety (keywords + classifier) -> orchestrator.handle_turn (LLM proposes,
         state machine decides) -> output filter -> Sarvam Bulbul TTS, sentence by sentence

Transcription and safety start the moment the caller stops speaking (``_hear``), even while an
earlier reply is still being worked out, and an emergency is acted on without waiting for it.
Replies always come after safety, in order (``_turn_worker``). If the caller goes on speaking,
the pieces are answered together; if a cough cut Anshin off, she finishes her sentence.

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
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import lru_cache, partial
from importlib import import_module

import httpx
import redis.asyncio as aioredis
from anshin_core.config import get_settings, key_status
from anshin_core.events.journey_events import publish
from anshin_core.identity.caller_number import number_key
from anshin_core.identity.resolver import apply_caller, resolve_caller_hash
from anshin_core.journey import JourneySnapshot
from anshin_core.journey.states import Channel, Urgency
from anshin_core.journey.unfinished import unfinished_call
from anshin_core.keypad import keypad_prompt
from anshin_core.llm import LLMMessage
from anshin_core.models import Event, SafetySignal, Turn
from anshin_core.orchestrator import apply_safety, handle_turn, safety_signals, save_journey
from anshin_core.resilience import chaos
from anshin_core.resilience.fallbacks import FallbackAction, on_stt_timeout
from anshin_core.resilience.timeouts import StageTimeout
from anshin_core.safety.classifier_client import classify_sentence
from anshin_core.safety.keywords import KeywordRules
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.speech import SpeechNotReady, speech_status
from anshin_core.speech.fallback_stt import get_fallback_stt
from anshin_core.speech.stt_base import Transcript
from anshin_core.store_http import HttpEngineStore, encode
from anshin_core.tools.context import CallContext
from anshin_core.tools.fhir import upcoming_appointments
from anshin_core.tools.idempotency import RedisIdempotencyStore
from anshin_core.tracing.stage_timer import StageTimer
from livekit import rtc
from livekit.agents import vad as lk_vad

from .barge_in import SpokenText, trim_to_spoken
from .holding import holding_line
from .keypad import DTMF_TOPIC, CodeKeys, parse_keypad
from .line_cache import LineCache, fixed_lines
from .lines import ONE_MOMENT, line
from .net import get_agent_llm, get_agent_stt, http_client, tls
from .replies import (
    ReplyTidy,
    claims_booking,
    claims_staff_joined,
    is_recording_notice,
    only_filler,
    plain,
    tidy_history,
    vary_one_moment,
    words,
)
from .speaker import Speaker
from .staff import HANDOFF_TOPIC, StaffHandoff, is_staff
from .streaming_tts import get_agent_tts

log = logging.getLogger("anshin.pipeline")
IN_SR = 16000
MIN_PARTIAL_AUDIO_S = 0.5
SPEECH_POLL_S = 2.0
LANGS = ("kn", "hi", "en")
NO_VOICE = "Anshin's voice is not working right now. Please read the captions."
KEYPAD_LANG = {"1": "kn", "2": "hi", "3": "en"}
#: fixed lines synthesised once per call, so safety handoffs and holding lines play at once
WARM_LINES = (
    ("nurse_transfer", "calm"),
    ("front_desk", "calm"),
    ("waiting_nurse_voice_1", "calm"),  # said on every turn after an escalation (C-04)
    ("waiting_nurse_voice_2", "calm"),
    ("one_moment", "normal"),
    ("checking_timings", "normal"),
    ("booking", "normal"),
)
#: the first two of them, synthesised before the language is known (in the call's hint)
URGENT_LINES = WARM_LINES[:2]
SETTLE_S = 8.0  # after a hang-up: let an escalation or booking under way finish
SILENCE_PROMPT_S = 12.0  # nobody speaks for this long -> "are you still there?"
CALLS_AGAIN_S = 1.5  # to look for an unfinished call, before the greeting
WAKE_TRIES = 10  # requests to the safety classifier at the start of a call
MAX_REPROMPTS = 2  # in a row, for silence and for speech we could not make out
MIN_UNHEARD_S = 0.6  # shorter sounds without words are noise, not a caller to ask again
MAX_KEYPAD_PROMPTS = 2  # speech recognition fails more often than this in a row -> callback
FIRST_WORD_S = 2.5  # nothing to say for this long -> "one moment"; a typing sound plays before it
STILL_WORKING_S = 6.0  # no word of the answer for this long -> "I'm still checking"
WAIT_FOR_CALLER_S = 5.0  # a line that is not an answer waits for the caller to finish
#: speech without a pause for this long is checked for an emergency at once; after twice this
#: long it is answered (a speech-to-text request takes at most 30 s of sound)
LONG_SPEECH_S = 15.0
RECONNECT_S = 6.0  # a caller whose connection dropped (not hung up) may come back
#: LiveKit's reasons for a lost connection. Hanging up is CLIENT_INITIATED.
DROPPED = frozenset(
    {
        rtc.DisconnectReason.DUPLICATE_IDENTITY,
        rtc.DisconnectReason.STATE_MISMATCH,
        rtc.DisconnectReason.MIGRATION,
        rtc.DisconnectReason.SIGNAL_CLOSE,
        rtc.DisconnectReason.CONNECTION_TIMEOUT,
        rtc.DisconnectReason.MEDIA_FAILURE,
    }
)


@lru_cache
def keyword_rules() -> KeywordRules:
    rules = KeywordRules.load()
    for lang in LANGS:  # a wrong DATA_DIR gives empty rules, without any error
        if not rules.rules.get(lang, {}).get("high"):
            log.critical("NO EMERGENCY PHRASES for %s: check data/safety and DATA_DIR", lang)
    return rules


def load_early() -> None:
    """Files that would otherwise be read during the first call (worker prewarm)."""
    tls()
    keyword_rules()
    fixed_lines()
    load_http()


def load_http() -> None:
    """httpx loads httpcore with the first client, and anyio its asyncio part with the first
    request. During a call that blocks the event loop just before the greeting."""
    try:
        http_client()  # never connected, so there is nothing to close
        import_module("anyio._backends._asyncio")
    except Exception:  # noqa: BLE001 - only slower: they are then loaded in the call
        log.warning("could not preload the HTTP libraries", exc_info=True)


@dataclass
class Heard:
    """One utterance: transcribed and through safety, nothing done about it yet."""

    timer: StageTimer
    seconds: float
    text: str = ""
    signals: list[SafetySignal] = field(default_factory=list)
    classifier: bool = True
    stt_failed: bool = False


@dataclass
class Reply:
    """One engine turn, and what became of each of its sentences."""

    turn: Turn
    timer: StageTimer
    queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    said: list[str] = field(default_factory=list)  # as spoken; not holding lines
    written: dict[str, str] = field(default_factory=dict)  # as spoken -> as the LLM wrote it
    blocked: list[str] = field(default_factory=list)  # unconfirmed "it is booked"
    dropping: bool = False  # ... and what follows it, until a tool has answered
    mark: int = 0  # where the turn starts in the LLM history
    handoff: str | None = None  # the LLM handed the caller to this target
    one_moment: bool = False  # the caller has been asked to wait: once per reply
    task: asyncio.Task | None = None


class CallPipeline:
    def __init__(self, ctx, *, vad) -> None:  # ctx: livekit.agents.JobContext
        self.ctx = ctx
        self.room: rtc.Room = ctx.room
        self.vad = vad
        self.s = get_settings()
        self.redis = aioredis.from_url(self.s.redis_url, decode_responses=True)
        self.stt = get_agent_stt(self.s)
        self.stt_fallback = get_fallback_stt(self.s)  # None for Sarvam: STT fails -> keypad
        self.tts = get_agent_tts(self.s)
        self.llm = get_agent_llm(self.s)
        lines = LineCache(self.s) if self.s.sarvam_api_key else None
        self.speaker = Speaker(self.room, self.tts, lines)
        self.lang = "kn"  # hint until locked
        self.lang_locked = False
        self.call_id = self.room.name
        self.voice_ready = False
        self.turn_index = 0
        self._started = time.monotonic()
        self._in_speech = False
        self._buffer = bytearray()
        #: spoken turns (being heard, or pcm; ended_at), keypad digits (digit, None) and other
        #: things to do in order with them (async function, None)
        self._turns: asyncio.Queue[
            tuple[asyncio.Task | bytes | str | Callable[[], Awaitable], float | None]
        ] = asyncio.Queue()
        self._busy = False
        self._last_activity = time.monotonic()
        self._silence_prompts = 0
        self._unheard = 0
        self._ended = asyncio.Event()  # the caller has gone
        self._tasks: list[asyncio.Task] = []
        # A2.2: the same engine store as WhatsApp, over HTTP (the agent has no database).
        # The journey is provisional until verify_caller binds the patient's real journey.
        self.store = HttpEngineStore(
            self.s.api_internal_url,
            client=http_client(
                self.s.api_internal_url.rstrip("/"), self.s.engine_store_timeout_ms / 1000
            ),
        )
        self.ctx_engine = CallContext(
            hospital_id=self.s.hospital_id,
            journey=JourneySnapshot(journey_id=f"call:{self.call_id}"),
            channel=Channel.VOICE,
            call_id=self.call_id,
            store=self.store,
            redis=self.redis,
            idempotency=RedisIdempotencyStore(self.redis),
            classify=partial(classify_sentence, client=http_client(self.s.safety_url)),
            http=http_client(timeout=self.s.fhir_timeout_ms / 1000),
        )
        self.caller_masked = "unknown number"
        #: a WhatsApp call through LiveKit's connector: the caller has no keypad for us
        self.whatsapp = False
        self._long_parts = 0  # of speech that does not end: already sent to speech recognition
        self._stt_failures = 0
        self._code_keys = CodeKeys()  # a code from an SMS, typed on the keypad
        self._mute = False  # text-to-speech is failing, and the browser has been told
        self.caller_identity: str | None = None
        #: staff are on the call: Anshin stays silent until they leave
        self.handed_over = False
        self.staff = StaffHandoff(self)
        self._safety_task: asyncio.Task | None = None
        #: events from before the call knew its journey; stored once it binds
        self._unbound: list[Event] = []
        self._outcome: str | None = None
        self._reply: Reply | None = None
        #: said while the caller was still going on: answered with what comes next
        self._pending: list[str] = []
        #: the caller cut Anshin off: (sentences not heard, language, style)
        self._unsaid: tuple[list[str], str, str] | None = None
        self._barged = False
        self._resumed = 0
        #: set while an emergency that was heard is waiting to be acted on
        self._urgent = asyncio.Event()
        self._emergencies = 0
        self._away = False  # the caller's connection dropped; they may come back
        self._greeted = False
        self._notice_given = False  # "this call is recorded"
        self._one_moments = 0
        #: the last book/reschedule of this call: None = not tried, else whether it worked
        self._booked: bool | None = None

    # ------------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        # First of all: LiveKit's WhatsApp connector only picks the call up once the agent
        # is in the room and publishing, so waiting for the caller here could wait forever.
        await self.speaker.publish()
        participant = await self.ctx.wait_for_participant()
        self.caller_identity = participant.identity
        # Before anything is said: a caller may hang up during the greeting.
        self.room.on("disconnected", lambda *_: self._ended.set())
        self.room.on("participant_disconnected", self._on_participant_left)
        if self.caller_identity not in self.room.remote_participants:
            self._ended.set()
        meta: dict = {}
        with contextlib.suppress(ValueError, AttributeError):
            meta = json.loads(participant.metadata or "{}")
        self.lang = meta.get("lang", "kn")
        self.ctx_engine.lang = self.lang
        self.whatsapp = meta.get("channel") == "whatsapp"
        self.ctx_engine.keypad = not self.whatsapp
        await self._resolve_caller(meta)
        await self._calls_again()
        self.room.on("track_subscribed", self._on_track)
        self.room.on("data_received", self._on_data)
        self.room.on("participant_connected", self._on_participant)
        self.room.on("track_published", self._on_track_published)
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
        self._tasks.append(asyncio.create_task(self._open_call()))
        self._tasks.append(asyncio.create_task(self._wake_classifier()))
        self._tasks.append(asyncio.create_task(self._watch_silence()))
        await self._ended.wait()
        self.speaker.stop()
        await self._settle()
        await self.staff.caller_left()
        for t in self._tasks:
            t.cancel()
        outcome = self._outcome or ("info" if self.turn_index else "abandoned")
        escalated = self.ctx_engine.journey.state.value == "ESCALATED"
        if self.ctx_engine.journey.urgency is Urgency.HIGH or escalated:
            outcome = "escalated"
        duration_s = int(time.monotonic() - self._started)
        await self._event("call.ended", {"duration_s": duration_s, "outcome": outcome})
        clients = (self.store, self.stt, self.tts, self.llm)
        for close in [c.aclose for c in clients if hasattr(c, "aclose")]:
            with contextlib.suppress(Exception):
                await close()

    async def _open_call(self) -> None:
        """Greeting and language menu. Its own task, so a hang-up ends the call at once."""
        try:
            await self._wait_for_voice()
            self._tasks.append(asyncio.create_task(self.speaker.warm(URGENT_LINES, self.lang)))
            key = "greeting_again" if self.ctx_engine.calls_again else "greeting"
            greeting = await self._say([holding_line(key, self.lang)])
            self._greeted = bool(greeting.sentences)
            started = self.lang_locked or greeting.interrupted or self._caller_active()
            if not (started or self.whatsapp):
                await self._language_menu()
        except Exception:  # noqa: BLE001 - the caller can still speak first
            log.exception("greeting failed")

    async def _wake_classifier(self) -> None:
        """The safety classifier misses its 150 ms limit on its first requests after a
        pause. Spend those now, not on the caller's first words, which may be the emergency."""
        for _ in range(WAKE_TRIES):
            result = await (self.ctx_engine.classify or classify_sentence)("hello", "en")
            if result.available:
                return
        log.warning("safety classifier did not answer; keyword rules only for now")

    async def _settle(self) -> None:
        """The caller has gone, but what they said must still be acted on: someone who says
        "chest pain" and is cut off still needs the nurse. No new LLM reply is started."""
        self._flush_speech()  # cut off mid-sentence: check what we have of it
        deadline = time.monotonic() + SETTLE_S
        while time.monotonic() < deadline:
            tasks = (self._safety_task, self._reply and self._reply.task)
            if not (self._busy or self._turns.qsize() or any(t and not t.done() for t in tasks)):
                return
            await asyncio.sleep(0.02)
        log.error("call %s ended with actions unfinished", self.call_id)

    def _on_participant_left(self, participant) -> None:
        identity = getattr(participant, "identity", None) or ""
        if identity == self.caller_identity:  # only the caller hanging up ends the call
            if getattr(participant, "disconnect_reason", None) in DROPPED:
                self._tasks.append(asyncio.create_task(self._caller_dropped()))
            else:
                self._ended.set()
        elif is_staff(identity) and self.handed_over:
            self._tasks.append(asyncio.create_task(self.staff.left()))

    async def _caller_dropped(self) -> None:
        """The connection broke; nobody hung up. Wait a moment, and say nothing meanwhile."""
        log.info("caller lost the connection to call %s", self.call_id)
        self._away = True
        self.speaker.stop()
        await asyncio.sleep(RECONNECT_S)
        if self.caller_identity not in self.room.remote_participants:
            self._ended.set()
        elif self._away:
            self._back()

    def _back(self) -> None:
        self._away = False
        self._last_activity = time.monotonic()
        if not (self.handed_over or self.staff.waiting):
            self.enqueue(lambda: self.say_line(line("reconnected", self.lang)))

    def _caller_active(self) -> bool:
        """The caller is speaking, or has said something that is not dealt with yet."""
        return self._in_speech or self._busy or not self._turns.empty()

    def quiet_for(self) -> float:
        """Seconds since anybody spoke."""
        return time.monotonic() - self._last_activity

    def touch(self) -> None:
        self._last_activity = time.monotonic()

    def no_more_prompts(self) -> None:
        self._silence_prompts = MAX_REPROMPTS

    def staff_present(self) -> bool:
        return any(is_staff(p.identity) for p in self.room.remote_participants.values())

    def staff_audible(self) -> bool:
        """Staff send sound. Being in the room is not enough for the caller to hear them."""
        return any(
            getattr(pub, "kind", None) == rtc.TrackKind.KIND_AUDIO
            for p in self.room.remote_participants.values()
            if is_staff(p.identity)
            for pub in p.track_publications.values()
        )

    async def _watch_silence(self) -> None:
        """Ask a silent caller if they are still there, twice at most. Not while they wait
        for staff (staff.py talks to them then) or while a person has the call."""
        while True:
            await asyncio.sleep(1)
            quiet = not (self._busy or self._in_speech or self.speaker.speaking)
            if not quiet or not self.voice_ready or not self._turns.empty() or self._away:
                self._last_activity = time.monotonic()
                continue
            if self.handed_over or self.staff.waiting or self._silence_prompts >= MAX_REPROMPTS:
                continue
            if time.monotonic() - self._last_activity >= SILENCE_PROMPT_S:
                self._silence_prompts += 1
                self._last_activity = time.monotonic()
                self.enqueue(lambda: self.say_line(line("still_there", self.lang)))

    async def _resolve_caller(self, meta: dict) -> None:
        """Caller ID (demo: the 'Calling from' picker; the api sends only the number's
        hash). Known number -> the caller and their family links, not verified yet. The number
        itself is in Redis for a while, so a new caller does not have to say it."""
        with contextlib.suppress(Exception):
            number = await self.redis.get(number_key(self.room.name))
            self.ctx_engine.caller_phone = number or None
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

    async def _calls_again(self) -> None:
        """The last call from this number stopped in the middle: greet them in its language,
        and go on from there. Any problem here only means the usual greeting."""
        ctx = self.ctx_engine
        if not ctx.caller_known:
            return
        try:
            async with asyncio.timeout(CALLS_AGAIN_S):
                journey = await unfinished_call(
                    self.store, self.s.hospital_id, sorted(ctx.can_book_for), datetime.now(UTC)
                )
        except Exception as exc:  # noqa: BLE001 - api slow or down
            log.warning("could not look for an unfinished call: %r", exc)
            return
        if journey is not None:
            ctx.calls_again = True
            log.info("the last call on journey %s stopped in the middle", journey.journey_id)
            await self._lock_language(journey.lang or self.lang, "the last call")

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
    async def _status(self, voice: str | None = None, message: str | None = None) -> None:
        await self._data(
            "agent_status",
            {
                "voice": voice or ("ready" if self.voice_ready else "loading"),
                "llm": key_status(self.s)["LLM"].set,
                "lang": self.lang if self.lang_locked else None,
                "lang_locked": self.lang_locked,
                "message": message or (None if self.voice_ready else self._voice_message()),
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
            if self.lang_locked or self._caller_active():
                return
            if (await self._say([holding_line("language_menu", lang)], lang=lang)).interrupted:
                return  # the caller is talking: their language is detected from that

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
        self._tasks.append(asyncio.create_task(self._warm(lang)))

    async def _warm(self, lang: str) -> None:
        """The fixed lines this call may need. After the first calls all come from disk."""
        await self.speaker.warm(WARM_LINES, lang)
        known = self.ctx_engine.caller_known
        trouble = line("voice_trouble" if known else "voice_trouble_call_again", lang)
        later = [trouble, line("still_working", lang), *ONE_MOMENT[lang][1:]]
        await self.speaker.warm_texts([(text, "normal") for text in later], lang)

    def _on_track(self, track, publication, participant) -> None:
        # Only the caller is transcribed: a nurse who joins is never a 'caller turn'.
        if track.kind == rtc.TrackKind.KIND_AUDIO and participant.identity == self.caller_identity:
            self._tasks.append(asyncio.create_task(self._listen(track)))
            if self._away:
                self._back()

    def _on_participant(self, participant) -> None:
        """Staff joined (nurse / front desk, J3.1): hand over. Anshin stops speaking at
        once and stays silent while they are on the call (staff.py: what happens after)."""
        if not is_staff(participant.identity) or self.handed_over:
            return
        self.handed_over = True
        self.staff.joined()
        self.speaker.stop()
        log.info("staff joined (%s): handing over, Anshin goes silent", participant.identity)
        self._tasks.append(asyncio.create_task(self._staff_status(self.staff_audible())))

    def _on_track_published(self, _publication, participant) -> None:
        if is_staff(participant.identity) and self.staff_audible():
            self._tasks.append(asyncio.create_task(self._staff_status(True)))

    async def _staff_status(self, audible: bool) -> None:
        """ "Has joined" is only said once their microphone is on the call."""
        await self._data(
            "agent_status",
            {
                "voice": "ready",
                "llm": True,
                "lang": self.lang,
                "lang_locked": self.lang_locked,
                "message": (
                    "A person from the hospital has joined."
                    if audible
                    else "A person from the hospital is connecting."
                ),
            },
        )

    async def _listen(self, track: rtc.Track) -> None:
        audio = rtc.AudioStream(track, sample_rate=IN_SR, num_channels=1)
        vad_stream = self.vad.stream()

        async def feed() -> None:
            async for ev in audio:
                if self._in_speech or self._long_parts:
                    self._buffer.extend(bytes(ev.frame.data))
                    if len(self._buffer) >= IN_SR * 2 * LONG_SPEECH_S:
                        self._long_speech()
                vad_stream.push_frame(ev.frame)

        feeder = asyncio.create_task(feed())
        partials: asyncio.Task | None = None
        try:
            async for ev in vad_stream:
                if ev.type == lk_vad.VADEventType.START_OF_SPEECH:
                    self._in_speech, self._long_parts = True, 0
                    self._silence_prompts = 0
                    self._buffer = bytearray()
                    if self.speaker.speaking:  # barge-in
                        self._barged = True
                        self.speaker.stop()
                    partials = asyncio.create_task(self._partials())
                elif ev.type == lk_vad.VADEventType.END_OF_SPEECH:
                    self._in_speech = False
                    if partials:
                        partials.cancel()
                    pcm = b"".join(bytes(f.data) for f in ev.frames)
                    if self._long_parts or not pcm:  # the parts before were heard already
                        pcm, self._long_parts = bytes(self._buffer), 0
                    ended_at = time.perf_counter() - float(getattr(ev, "silence_duration", 0.0))
                    # Heard at once, whatever the turn worker is busy with.
                    heard = asyncio.create_task(self._hear(pcm, ended_at))
                    self._turns.put_nowait((heard, ended_at))
        finally:
            feeder.cancel()
            self._flush_speech()  # the track ended in the middle of a sentence

    def _long_speech(self) -> None:
        """Somebody talks and talks, or the noise around them counts as speech. The end may
        never come, and an emergency in it must not wait for that. The first part is only
        checked, because they are still talking; from the second on, Anshin answers."""
        pcm, self._buffer = bytes(self._buffer), bytearray()
        self._long_parts += 1
        if self._long_parts > 1:
            self._in_speech = False
        now = time.perf_counter()
        self._turns.put_nowait((asyncio.create_task(self._hear(pcm, now)), now))

    def _flush_speech(self) -> None:
        if (self._in_speech or self._long_parts) and len(self._buffer) >= IN_SR * 2 * MIN_UNHEARD_S:
            self._turns.put_nowait((bytes(self._buffer), time.perf_counter()))
        self._in_speech = False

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
        if packet.topic == HANDOFF_TOPIC and packet.participant is None:  # only our api
            with contextlib.suppress(ValueError, AttributeError):
                self.staff.ladder(str(json.loads(packet.data).get("state")))
            return
        if packet.topic != DTMF_TOPIC:
            return
        if key := parse_keypad(packet.data):
            self._tasks.append(asyncio.create_task(self._keypad(*key)))

    async def _keypad(self, digit: str, language: bool = False) -> None:
        code_key = self.ctx_engine.code_pending and self._code_keys.takes(digit)
        if code_key and not language and not self.handed_over:
            self.touch()  # typing is not silence
            self.speaker.stop()
            if code := self._code_keys.press(digit):
                await self._turns.put((code, None))
            return
        # 1 ಕನ್ನಡ, 2 हिंदी, 3 English at any point in the call, except while a keypad
        # prompt is open (then 1 and 2 answer it, A4.1). A language button always switches.
        if digit in KEYPAD_LANG and (language or not self.ctx_engine.keypad_open):
            lang = KEYPAD_LANG[digit]
            if self.lang_locked and lang == self.lang:
                return
            first = self.turn_index == 0
            self.speaker.stop()
            await self._lock_language(lang, "keypad", switch=True)
            await self._say([holding_line("greeting" if first else "language_switched", lang)])
            return
        if digit == "0":  # a person, please -> front desk (nurse if urgency is HIGH)
            if self.handed_over:
                return
            signal = SafetySignal(
                source="human_request", urgency=Urgency.MEDIUM, detail="pressed 0"
            )
            if self.staff.waiting:  # only a spoken answer: in order with the turns
                self.enqueue(lambda: self._safety_actions([signal], True))
            else:
                await self._safety_actions([signal], True)
            return
        if self.ctx_engine.keypad_open:  # answering the keypad prompt (STT failed, A4.1)
            self.speaker.stop()
            await self._turns.put((digit, None))

    # ------------------------------------------------------------------- turns
    def enqueue(self, action: Callable[[], Awaitable]) -> None:
        """Do ``action`` in order with the caller's turns, so it never talks over one."""
        self._turns.put_nowait((action, None))

    async def say_line(self, text: str, *, style="normal") -> None:
        """A fixed line outside a turn: spoken, shown, and known to the LLM."""
        spoken = await self._say([text], style=style)
        if spoken.text and self.ctx_engine.history:  # a history starts with the caller
            self.ctx_engine.history.append(LLMMessage(role="assistant", content=spoken.text))
        await self._reply_event(spoken.text, spoken.interrupted)

    async def _turn_worker(self) -> None:
        while True:
            item, ended_at = await self._turns.get()
            self._busy = True
            try:
                if ended_at is not None:
                    if not isinstance(item, asyncio.Task):
                        item = asyncio.create_task(self._hear(item, ended_at))
                    await self._handle(await item)
                elif callable(item):
                    await self._caller_pause()
                    await item()
                else:  # a keypad digit, in order with spoken turns
                    await self._handle_keypad(item)
            except Exception:  # noqa: BLE001 - one bad turn must not end the call
                log.exception("turn failed")
            finally:
                self._busy = False

    async def _caller_pause(self) -> None:
        """Lines that are not an answer don't start while the caller is speaking."""
        deadline = time.monotonic() + WAIT_FOR_CALLER_S
        while self._in_speech and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

    def _hint(self) -> str:
        """Fixed language once locked; ``auto`` (detect) only until then."""
        return self.lang if self.lang_locked else "auto"

    async def _hear(self, pcm: bytes, ended_at: float) -> Heard:
        """Transcribe one utterance and run safety on it. Runs beside the turn worker, so it
        changes nothing in the conversation (it only fixes the language, on the first words)."""
        timer = StageTimer(0, self.s.latency_budget_ms, t0=ended_at)
        timer.mark("end_of_turn")
        heard = Heard(timer=timer, seconds=len(pcm) / 2 / IN_SR)
        if not self.voice_ready or self.handed_over:
            return heard
        try:
            transcript = await self._transcribe_final(pcm)
        except SpeechNotReady:
            self.voice_ready = False
            self._tasks.append(asyncio.create_task(self._wait_for_voice()))
            return heard
        except Exception as exc:  # noqa: BLE001
            log.warning("stt failed: %s", exc)
            heard.stt_failed = True
            return heard
        text = plain(transcript.text)
        if not words(text):
            return heard
        heard.text = text
        timer.mark("transcript")
        if not self.lang_locked and not only_filler(text):
            await self._lock_language(transcript.lang, "detected on first utterance")
        heard.signals, heard.classifier = await self._signals(text)
        timer.mark("safety")
        if self._emergency(heard.signals, heard.classifier):
            self._emergencies += 1
            self._urgent.set()
        return heard

    async def _signals(self, text: str) -> tuple[list[SafetySignal], bool]:
        """Keywords and classifier, through the same engine code as text channels. If that
        breaks, the keyword rules alone: no utterance skips safety."""
        try:
            return await safety_signals(self.ctx_engine, text)
        except Exception:  # noqa: BLE001
            log.exception("safety check failed; keyword rules only")
            return list(keyword_rules().match(text)), False

    @staticmethod
    def _emergency(signals: list[SafetySignal], classifier: bool) -> bool:
        """Will the engine call the nurse? (Without the classifier, MEDIUM words count too.)"""
        return any(
            s.urgency is Urgency.HIGH
            or (not classifier and s.source == "keyword" and s.urgency is Urgency.MEDIUM)
            for s in signals
        )

    async def _transcribe_final(self, pcm: bytes) -> Transcript:
        """STT -> (fallback STT, if one is configured). Raises if there is no transcript."""
        providers = [p for p in (self.stt, self.stt_fallback) if p is not None]
        for i, provider in enumerate(providers):
            try:
                if await chaos.is_failing(self.redis, chaos.FailureFlag.STT):
                    budget_ms = self.stt.budget_ms(len(pcm) // 32)
                    await asyncio.sleep(budget_ms / 1000)
                    raise StageTimeout("stt", budget_ms)
                return await provider.transcribe(pcm, lang=self._hint(), final=True)
            except SpeechNotReady:
                raise
            except Exception as exc:  # noqa: BLE001
                action = on_stt_timeout(
                    fallback_available=self.stt_fallback is not None, fallback_already_tried=i == 1
                )
                log.warning("stt failed (%s) -> %s", exc, action)
                if action is FallbackAction.KEYPAD or i + 1 == len(providers):
                    raise
        raise StageTimeout("stt", 0)

    async def _stt_failed(self) -> None:
        """No transcript: the keypad (failure table row 1), where there is one. If it goes on
        failing, a callback instead of the same prompt for ever."""
        self._stt_failures += 1
        if self.whatsapp or self._stt_failures > MAX_KEYPAD_PROMPTS:
            await self._cannot_hear()
            return
        spoken = await self._say([keypad_prompt(self.ctx_engine)])
        await self._reply_event(spoken.text, spoken.interrupted)

    async def _cannot_hear(self) -> None:
        """There is no keypad (WhatsApp) or it did not help: ask again once, then a callback
        (only promised if the caller's number is on record)."""
        if self._stt_failures == 1:
            await self.say_line(line("not_heard", self.lang))
            return
        ticket = await self.staff.open_ticket("Anshin could not hear the caller")
        call_back = ticket and self.ctx_engine.caller_known
        await self.say_line(line("cannot_hear" if call_back else "call_again", self.lang))

    async def _handle_keypad(self, digit: str) -> None:
        """A digit answering the keypad prompt, or a typed code, goes to the engine like a
        spoken turn."""
        if not self.voice_ready or self.handed_over:
            return
        self.turn_index += 1
        self._stt_failures = 0
        self._pending, self._unsaid = [], None
        timer = StageTimer(self.turn_index, self.s.latency_budget_ms)
        timer.mark("end_of_turn")
        text = f"[keypad {digit if len(digit) == 1 else '•' * len(digit)}]"
        await self._data("captions", {"speaker": "caller", "text": text, "final": True})
        await self._event(
            "turn.transcript",
            {"turn": self.turn_index, "text": text, "lang": self.lang, "final": True},
            actor="caller",
        )
        turn = self._turn(text="", keypad=digit)
        await self._reply_to(turn, timer)

    async def _handle(self, heard: Heard) -> None:
        try:
            await self._answer(heard)
        finally:
            if self._emergency(heard.signals, heard.classifier):
                self._emergency_handled()

    def _emergency_handled(self) -> None:
        self._emergencies = max(0, self._emergencies - 1)
        if not self._emergencies:
            self._urgent.clear()

    async def _answer(self, heard: Heard) -> None:
        if not self.voice_ready or self.handed_over:
            self._pending, self._unsaid = [], None
            return
        self.turn_index += 1
        timer, text = heard.timer, heard.text
        timer.turn = self.turn_index
        filler = bool(text) and only_filler(text) and not heard.signals
        if not self._pending and (not text or filler):
            if heard.stt_failed:
                await self._stt_failed()
                return
            if self._unsaid and self._resumed < MAX_REPROMPTS:  # a cough, or "hmm"
                await self._resume()
                return
            if not text:
                await self._not_heard(heard.seconds)
                return
        self._unsaid, self._resumed = None, 0
        if text:
            self._unheard = self._stt_failures = 0
            self.ctx_engine.keypad_open = False  # heard again: digits go back to usual
            await self._data("captions", {"speaker": "caller", "text": text, "final": True})
            await self._event(
                "turn.transcript",
                {"turn": self.turn_index, "text": text, "lang": self.lang, "final": True},
                actor="caller",
            )
        signals, available = heard.signals, heard.classifier
        if self._pending and text:
            # "My father is not" ... "breathing": the pieces together can be the emergency.
            text = " ".join([*self._pending, text])
            more, also = await self._signals(text)
            signals, available = [*signals, *more], available and also
        elif self._pending:
            text = " ".join(self._pending)

        # In the history while safety acts, so the nurse's summary has the very words that
        # raised the alarm. handle_turn adds them itself when the turn goes on to the LLM.
        said = LLMMessage(role="user", content=text)
        self.ctx_engine.history.append(said)
        if await self._safety_actions(signals, available, timer=timer):
            self._pending = []
            await self._event("stage.timing", timer.result().model_dump())
            return
        if self.ctx_engine.history and self.ctx_engine.history[-1] is said:
            self.ctx_engine.history.pop()
        if self._ended.is_set():
            return
        if self._in_speech or self._more_speech():  # still talking: don't talk over them
            self._pending = [text]
            return
        self._pending = []
        await self._reply_to(self._turn(text=text), timer)
        await self._event("stage.timing", timer.result().model_dump())

    def _more_speech(self) -> bool:
        return any(ended_at is not None for _, ended_at in self._turns._queue)

    async def _reply_to(self, turn: Turn, timer: StageTimer) -> None:
        if self.handed_over or self._ended.is_set():
            return
        calm = self.ctx_engine.journey.urgency is not Urgency.LOW
        sentences = self._reply_sentences(turn, timer)
        spoken = await self._say(sentences, style="calm" if calm else "normal", timer=timer)
        self._notice_given |= any(is_recording_notice(s) for s in spoken.sentences)
        await self._reply_event(spoken.text, spoken.interrupted)
        reply = self._reply
        if reply is None or reply.turn is not turn:
            return
        if spoken.interrupted:
            await self._finish_interrupted_turn(reply, spoken)
        elif reply.task is not None:
            await asyncio.wait({reply.task})

    async def _resume(self) -> None:
        """Nothing was said after all: go on from the sentence that was cut off."""
        assert self._unsaid is not None
        (sentences, lang, style), self._unsaid = self._unsaid, None
        self._resumed += 1
        spoken = await self._say(sentences, style=style, lang=lang)
        if spoken.text and self.ctx_engine.history:
            self.ctx_engine.history.append(LLMMessage(role="assistant", content=spoken.text))
        await self._reply_event(spoken.text, spoken.interrupted)

    async def _not_heard(self, seconds: float) -> None:
        """Speech recognition found no words: ask again, but not for every little noise."""
        if seconds < MIN_UNHEARD_S or self._unheard >= MAX_REPROMPTS or self.staff.waiting:
            return
        self._unheard += 1
        await self.say_line(line("not_heard", self.lang))

    async def _safety_actions(
        self, signals, classifier_available: bool, *, timer: StageTimer | None = None
    ) -> bool:
        """Run the engine's safety decision. Returns True if the caller was handed to a
        person (no LLM reply this turn). It runs in its own task: a hang-up or a cancelled
        turn never stops an escalation that is being written (see _settle)."""
        if self.staff.waiting and any(s.source == "human_request" for s in signals):
            # Asked again while waiting: no second case. Anything clinical still goes on.
            signals = [s for s in signals if s.source != "human_request"]
            if not signals:
                await self.say_line(line("staff_already_asked", self.lang), style="calm")
                return True
        if self.staff.nurse_called and self._emergency(signals, classifier_available):
            # More about the emergency, and the nurse has the case: code answers, not the LLM.
            await self.say_line(line("staff_already_asked", self.lang), style="calm")
            return True
        self._safety_task = asyncio.create_task(
            self._run_safety(signals, classifier_available, timer)
        )
        return await asyncio.shield(self._safety_task)

    async def _run_safety(
        self, signals, classifier_available: bool, timer: StageTimer | None
    ) -> bool:
        """HIGH: stop speaking mid-sentence, escalate (bookings paused) and say the nurse
        line in the calm voice."""
        speaking: asyncio.Task | None = None
        handed_off = False
        case: dict | None = None
        try:
            async for out in apply_safety(
                self.ctx_engine, signals, classifier_available=classifier_available
            ):
                if out.kind == "event" and out.event is not None:
                    if out.event.type == "escalation.created":
                        self._outcome = "escalated"
                        case = out.event.payload
                    await self._emit(out.event)
                elif out.kind == "stop_speaking":
                    self.speaker.stop()
                    handed_off = True
                elif out.kind == "sentence" and out.text and speaking is None:
                    # speak now, while the escalation is written and staff are paged
                    speaking = asyncio.create_task(self._say([out.text], style="calm", timer=timer))
        except Exception:  # noqa: BLE001 - staff must still hear about it, see below
            # The store can fail before the engine has said or done anything.
            if not handed_off and self.ctx_engine.journey.urgency is not Urgency.HIGH:
                raise
            log.exception("escalation failed")
            self.speaker.stop()
            handed_off = True
        if handed_off:
            high = self.ctx_engine.journey.urgency is Urgency.HIGH
            target = (case or {}).get("target") or ("duty_nurse" if high else "front_desk")
            reached = await self.staff.requested(target, (case or {}).get("escalation_id"))
            if not reached or speaking is None:
                self.enqueue(self.staff.tell_caller)
        if speaking is not None:
            spoken = await speaking
            await self._reply_event(spoken.text, spoken.interrupted)
            if spoken.failed and not spoken.interrupted:
                # No audio for the one line that matters most (_say has shown it): try again.
                text = " ".join(spoken.failed)
                self.enqueue(lambda: self.say_line(text, style="calm"))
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

    def _reply_sentences(self, turn: Turn, timer: StageTimer) -> AsyncIterator[str]:
        """LLM reply sentence by sentence, each through the output filter.

        The engine turn runs in its own task, started here: a barge-in stops the *audio* but
        never the turn, so a booking that is under way still finishes and is recorded. What
        was not heard is trimmed from the history afterwards."""
        previous = self._reply.task if self._reply else None
        reply = self._reply = Reply(turn, timer)
        reply.task = asyncio.create_task(self._run_engine(reply, previous))
        return self._from_queue(reply)

    async def _from_queue(self, reply: Reply) -> AsyncIterator[str]:
        """The sentences as they come. In a long gap, say that work is still going on. The
        engine's own "one moment" starts counting again with every request to the LLM, so a
        turn with a tool in it could leave the caller in silence for 3 to 4 seconds."""
        waits, first = 0, True
        while True:
            try:
                wait_s = FIRST_WORD_S if first else STILL_WORKING_S
                text = await asyncio.wait_for(reply.queue.get(), wait_s)
                first = False
            except TimeoutError:
                if first:
                    first = False
                    reply.timer.mark("llm_first_sentence")
                    if text := self._one_moment(reply):
                        yield text
                    continue
                waits += 1
                if waits <= MAX_REPROMPTS:
                    yield line("still_working", self.lang)
                continue
            if text is None:
                return
            reply.timer.mark("llm_first_sentence")
            yield text

    def _one_moment(self, reply: Reply) -> str:
        """In other words every time, and only once in a reply (then: "")."""
        if reply.one_moment:
            return ""
        reply.one_moment = True
        self._one_moments += 1
        return vary_one_moment(
            holding_line("one_moment", self.lang), self.lang, self._one_moments - 1
        )

    async def _run_engine(self, reply: Reply, previous: asyncio.Task | None) -> None:
        ctx = self.ctx_engine
        try:
            if previous is not None and not previous.done():
                await asyncio.wait({previous})  # one engine turn at a time
            tidy_history(ctx.history)
            reply.mark = len(ctx.history)
            if self.llm is None and not self.s.demo_script:
                await self._put(reply, holding_line("llm_key_not_set", self.lang))
                return
            tidy = ReplyTidy(greeted=self._greeted, notice_given=self._notice_given)
            # Safety already ran in _hear, so the engine skips its own pass.
            async for out in handle_turn(
                ctx, reply.turn, settings=self.s, llm=self.llm, run_safety=False
            ):
                if out.kind == "event" and out.event is not None:
                    self._note_outcome(out.event)
                    if out.event.type == "tool.result":
                        reply.dropping = False  # the LLM knows better now
                    await self._emit(out.event)
                    await self._note_handoff(out.event, reply)
                    continue
                if out.kind == "stop_speaking":
                    self.speaker.stop()
                    return
                if out.kind not in ("sentence", "holding_line") or not out.text:
                    continue
                filtered = filter_sentence(out.text, lang=self.lang)
                if out.kind == "holding_line":
                    plain_wait = filtered.text.strip() == holding_line("one_moment", self.lang)
                    if plain_wait and not reply.said:
                        continue  # _from_queue says it, if there is no word after FIRST_WORD_S
                    text = self._one_moment(reply) if plain_wait else filtered.text
                    if text:
                        await reply.queue.put(text)
                    continue
                if text := tidy(filtered.text):
                    await self._put_checked(reply, text, out.text)
                if not filtered.allowed:
                    break
            if reply.dropping:
                await self._put(reply, line("not_confirmed", self.lang))
            elif not reply.said and tidy.held:
                await self._put(reply, tidy.held)
            elif not reply.said:
                await self._put(reply, self._no_answer(reply))
            self._correct_history(reply)
        except Exception:  # noqa: BLE001 - one failed turn must not end the call
            log.exception("engine turn failed")
            await self._put(reply, await self._engine_failed())
        finally:
            reply.queue.put_nowait(None)

    async def _put(self, reply: Reply, text: str) -> None:
        reply.said.append(text)
        await reply.queue.put(text)

    async def _put_checked(self, reply: Reply, text: str, written: str) -> None:
        """Queue a sentence, unless it says that a booking was made and the hospital's system
        has not confirmed one. After such a sentence the rest of the reply builds on it ("the
        details are on WhatsApp"), so it is dropped too, until a tool has answered."""
        if reply.dropping:
            reply.blocked.append(written)
            return
        if claims_staff_joined(text):
            log.error("blocked a claim that staff have joined")
            asked = self.staff.waiting or reply.handoff
            text = line("staff_already_asked", self.lang) if asked else ""
            if text and text not in reply.said:
                await self._put(reply, text)
            return
        claim = claims_booking(text)
        if claim and not await self._booking_exists(claim):
            log.error("blocked an unconfirmed booking claim (%s)", claim)
            reply.blocked.append(written)
            reply.dropping = True
            return
        reply.written[text] = written.strip()
        await self._put(reply, text)

    async def _booking_exists(self, claim: str) -> bool:
        """Did this call's booking go through? A sentence about an *existing* appointment is
        checked against the hospital's records. Whatever cannot be checked is not said."""
        ctx = self.ctx_engine
        if self._booked is not None:
            return self._booked
        if claim == "done" or ctx.offered or not (ctx.caller_verified and ctx.patient_id):
            return False
        try:
            return bool(await upcoming_appointments(ctx, ctx.patient_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("could not check the appointment: %r", exc)
            return False

    def _no_answer(self, reply: Reply) -> str:
        """The turn ended without a word to say. Never leave the caller in silence."""
        if reply.handoff:
            key = "nurse_transfer" if reply.handoff == "duty_nurse" else "front_desk"
            return holding_line(key, self.lang)
        log.warning("the engine gave no answer")
        return line("try_again", self.lang)

    async def _engine_failed(self) -> str:
        """A call back is only promised if there is a ticket for it and a number to call."""
        ticket = await self.staff.open_ticket("Anshin could not answer (technical failure)")
        if ticket and self.ctx_engine.caller_known:
            return holding_line("engine_not_ready", self.lang)
        return line("try_again", self.lang)

    def _correct_history(self, reply: Reply) -> None:
        """The LLM must not go on believing a booking that was never made."""
        if not reply.blocked:
            return
        last = None
        for msg in self.ctx_engine.history[reply.mark :]:
            if msg.role == "assistant" and msg.content:
                text = str(msg.content)
                for sentence in reply.blocked:
                    text = text.replace(sentence.strip(), "", 1)
                msg.content, last = " ".join(text.split()), msg
        if last is not None and reply.dropping:
            last.content = f"{last.content} {line('not_confirmed', self.lang)}".strip()

    async def _finish_interrupted_turn(self, reply: Reply, spoken: SpokenText) -> None:
        """After a barge-in: let the engine turn finish (its tools and events count), then
        keep in the LLM history only what the caller actually heard. An emergency does not
        wait for that."""
        assert reply.task is not None
        urgent = asyncio.create_task(self._urgent.wait())
        await asyncio.wait({reply.task, urgent}, return_when=asyncio.FIRST_COMPLETED)
        urgent.cancel()
        if not reply.task.done():
            log.warning("emergency: not waiting for the reply under way")
            return
        heard = {s.strip() for s in spoken.sentences}
        if self._barged:
            left = [s for s in reply.said if s.strip() not in heard]
            self._unsaid = (left, self.lang, "normal") if left else None
        # compare in the LLM's own words
        spoken.sentences = [reply.written.get(s.strip(), s) for s in spoken.sentences]
        spoken.current = reply.written.get(spoken.current.strip(), spoken.current)
        said = [reply.written.get(s, s) for s in reply.said]
        last = None
        for msg in self.ctx_engine.history[reply.mark :]:
            if msg.role == "assistant" and msg.content:
                msg.content = trim_to_spoken(str(msg.content), said, spoken)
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

        while self._away and not self._ended.is_set():  # nobody is there to hear it
            await asyncio.sleep(0.05)
        if self.handed_over or self._ended.is_set():  # a person has the call, or it is over
            return SpokenText()
        self._barged = False
        lang = lang or self.lang
        spoken = await self.speaker.say(
            sentences, lang=lang, style=style, on_first_audio=first_audio
        )
        if spoken.interrupted and self._barged and isinstance(sentences, list):
            left = [s for s in sentences if s not in spoken.sentences]
            self._unsaid = (left, lang, style) if left else None
        await self._report_unspoken(spoken)
        return spoken

    async def _report_unspoken(self, spoken: SpokenText) -> None:
        """Text-to-speech failed (for example a refused key): never leave the caller with
        nothing at all. The browser shows what could not be said, and why it is silent."""
        if spoken.interrupted or self.handed_over or self._ended.is_set():
            return
        if spoken.failed:
            log.error("%d sentence(s) could not be spoken", len(spoken.failed))
            text = " ".join(spoken.failed)
            await self._data("captions", {"speaker": "agent", "text": text, "final": True})
            if not self._mute:
                self._mute = True
                await self._status("down", NO_VOICE)
                if not spoken.text and not self.staff.waiting:
                    await self._voice_trouble()
        elif spoken.text and self._mute:
            self._mute = False
            await self._status()

    async def _voice_trouble(self) -> None:
        """A whole reply had no sound. On a phone there are no captions, so say so with a line
        made on an earlier call, if there is one, and give staff a ticket."""
        ticket = await self.staff.open_ticket("Anshin's voice failed on a call")
        call_back = ticket and self.ctx_engine.caller_known
        text = line("voice_trouble" if call_back else "voice_trouble_call_again", self.lang)
        if await self.speaker.ready_made(text, self.lang, "normal"):
            await self.speaker.say([text], lang=self.lang)

    async def _reply_event(self, text: str, interrupted: bool) -> None:
        if not text and (self.handed_over or self._ended.is_set()):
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

    async def say_beside_staff(self, text: str) -> None:
        """The one thing Anshin says while staff are in the room: that they can't be heard."""
        if self.handed_over and not self._ended.is_set():
            await self.speaker.say([text], lang=self.lang, style="calm")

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
            async with http_client(
                self.s.api_internal_url, self.s.engine_store_timeout_ms / 1000
            ) as client:
                await client.post(
                    "/internal/engine/persist_events",
                    json=[encode(e.model_dump(mode="json")) for e in events],
                )
        except httpx.HTTPError as exc:
            log.warning("could not store %d early events: %s", len(events), exc)

    async def _note_handoff(self, event: Event, reply: Reply) -> None:
        """The LLM's own ``escalate`` proposal went through: wait for staff as well."""
        p = event.payload
        if event.type == "tool.result" and p.get("ok") and p.get("tool") == "escalate":
            result = p.get("result") or {}
            reply.handoff = result.get("target") or "front_desk"
            reached = await self.staff.requested(
                result.get("target") or "front_desk", result.get("escalation_id")
            )
            if not reached:
                self.enqueue(self.staff.tell_caller)

    def _note_outcome(self, event: Event) -> None:
        """What the tools actually did in this call: for call.ended, and for what may be said."""
        if event.type == "tool.result" and event.payload.get("tool") in ("book_slot", "reschedule"):
            self._booked = bool(event.payload.get("ok"))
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
