"""Turn-taking, bookings and failures inside one simulated call (scripted LLM, fake audio)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest
from agent import pipeline as pl
from agent import staff as staff_mod
from agent.line_cache import LineCache
from agent.lines import LINES, ONE_MOMENT
from agent.speaker import Speaker
from anshin_core.config import Settings
from anshin_core.journey.states import JourneyState
from anshin_core.llm import LLMError
from anshin_core.models import Event
from anshin_core.prompts import load_holding_line
from anshin_core.speech.tts_base import AudioChunk
from anshin_core.tools.common import now_ist
from conftest import FakeRoom, FakeTTS
from fakes import call as tool
from fakes import last_tool_result, say
from livekit import rtc

PAIN = "I have severe chest pain"


def asked(llm) -> list[str]:
    """The caller's words in each LLM request."""
    return [
        " | ".join(m.content for m in c["messages"] if m.role == "user" and m.content)
        for c in llm.calls
    ]


def slow(seconds: float, text: str):
    """A reply the LLM takes ``seconds`` to start."""

    class Slow:
        name = model = "slow"
        calls = 0

        async def stream(self, messages, tools=(), **_k):
            Slow.calls += 1
            await asyncio.sleep(seconds)
            for chunk in say(text):
                yield chunk

        async def aclose(self): ...

    return Slow()


# ------------------------------------------------------------------------- turn-taking
async def test_pieces_of_a_sentence_are_answered_together(call):
    await call.start()
    llm = call.llm(say("Sure. What is her date of birth?"))
    call.stt.delay = 0.03
    call.speaks("I want to book an appointment")
    call.speaks("for my mother")
    await call.idle()
    assert asked(llm) == ["I want to book an appointment for my mother"]


async def test_no_reply_while_the_caller_is_still_speaking(call):
    await call.start()
    llm = call.llm(say("Of course."))
    call.speaks("I want to book")
    call.p._in_speech = True  # they go on straight away
    await asyncio.sleep(0.1)
    assert not llm.calls
    call.speaks("a check-up")
    await call.idle()
    assert asked(llm) == ["I want to book a check-up"]


async def test_a_noise_after_the_first_piece_does_not_lose_it(call):
    await call.start()
    llm = call.llm(say("Of course."))
    call.speaks("I want to book")
    call.p._in_speech = True
    await asyncio.sleep(0.05)
    call.speaks("", seconds=0.2)
    await call.idle()
    assert asked(llm) == ["I want to book"]


async def test_an_emergency_split_over_two_pieces_is_one_emergency(call):
    await call.start()
    call.stt.delay = 0.03
    call.speaks("My father is not")
    call.speaks("breathing")
    await call.until(lambda: call.p.staff.waiting)
    (case,) = call.store.escalations.values()
    assert "My father is not breathing" in str(case["summary"])


@pytest.mark.parametrize("sound", ["", "Hmm."])
async def test_a_cough_does_not_leave_silence(call, sound):
    await call.start()
    call.llm(say("Dr. Rao is free on Monday. Would 10:30 suit you?"))
    hold = call.p.speaker.source.hold = asyncio.Event()
    call.says("I need an appointment")
    await call.until(lambda: call.p.speaker.source.playing)
    call.speaks(sound, seconds=0.3)
    hold.set()
    await call.until(lambda: "Would 10:30 suit you?" in call.tts.lines[-1])
    await call.idle()
    replies = [e.payload for e in call.events if e.type == "turn.reply"]
    assert replies[-1]["text"].endswith("Would 10:30 suit you?")
    assert not replies[-1]["interrupted"]


async def test_real_words_after_an_interruption_are_answered(call):
    await call.start()
    llm = call.llm(say("Dr. Rao is free on Monday."), say("Tuesday is fine too."))
    hold = call.p.speaker.source.hold = asyncio.Event()
    call.says("I need an appointment")
    await call.until(lambda: call.p.speaker.source.playing)
    call.speaks("No, Tuesday")
    hold.set()
    await call.until(lambda: len(llm.calls) == 2)
    await call.idle()
    assert call.p._unsaid is None and call.tts.lines[-1] == "Tuesday is fine too."


async def test_endless_noise_does_not_repeat_the_sentence_for_ever(call):
    await call.start()
    call.p._unsaid = (["Which day suits you?"], "en", "normal")
    for _ in range(5):
        call.says("", seconds=0.2)
        await call.idle()
        call.p._unsaid = (["Which day suits you?"], "en", "normal")
    assert call.tts.lines.count("Which day suits you?") == pl.MAX_REPROMPTS


async def test_two_lines_never_play_at_the_same_time(call):
    await call.start()
    await asyncio.gather(*(call.p._say([f"Line {n}."]) for n in range(4)))
    assert call.p.speaker.source.most_at_once == 1


async def test_stop_also_drops_lines_that_wait_their_turn(call):
    await call.start()
    call.p.speaker.source.hold = asyncio.Event()
    says = [asyncio.create_task(call.p._say([f"Line {n}."])) for n in range(3)]
    await call.until(lambda: call.p.speaker.source.playing)
    call.p.speaker.stop()
    results = await asyncio.wait_for(asyncio.gather(*says), 1)
    assert all(r.interrupted for r in results) and "Line 2." not in call.tts.lines


async def test_a_line_of_our_own_waits_for_the_caller(call):
    await call.start()
    call.p._in_speech = True
    call.p.enqueue(lambda: call.p.say_line("Are you there?"))
    await asyncio.sleep(0.15)
    assert "Are you there?" not in call.tts.lines
    call.p._in_speech = False
    await call.until(lambda: "Are you there?" in call.tts.lines)


async def test_a_cancelled_wait_is_not_swallowed(call):
    await call.start()
    call.p.speaker.source.hold = asyncio.Event()
    task = asyncio.create_task(call.p._say(["Hello."]))
    await call.until(lambda: call.p.speaker.source.playing)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)


async def test_voice_detector_events_reach_safety_and_the_queue(call, monkeypatch):
    """``_listen`` itself, with a scripted voice detector."""
    kinds = pl.lk_vad.VADEventType

    def frame():
        return rtc.AudioFrame(b"\0\0" * 160, 16000, 1, 160)

    class Audio:
        async def __aiter__(self):
            for _ in range(3):
                yield SimpleNamespace(frame=frame())
            await asyncio.sleep(10)

    class Vad:
        def push_frame(self, _f): ...

        async def __aiter__(self):
            yield SimpleNamespace(type=kinds.START_OF_SPEECH)
            yield SimpleNamespace(
                type=kinds.END_OF_SPEECH, frames=[frame()] * 100, silence_duration=0.55
            )

    await call.start()
    monkeypatch.setattr(pl.rtc, "AudioStream", lambda *a, **k: Audio())
    call.p.vad = SimpleNamespace(stream=Vad)
    call.stt.texts.append(PAIN)
    await call.p._listen(None)
    await call.until(lambda: call.store.escalations)


async def test_an_emergency_in_speech_that_does_not_end(call, monkeypatch):
    """A loud room counts as speech and the turn never ends. It is cut and checked anyway."""
    kinds = pl.lk_vad.VADEventType
    monkeypatch.setattr(pl, "LONG_SPEECH_S", 0.2)
    more = asyncio.Event()

    class Audio:
        async def __aiter__(self):
            await asyncio.sleep(0.01)
            for i in range(50):
                if i == 25:
                    await more.wait()
                yield SimpleNamespace(frame=rtc.AudioFrame(b"\1\0" * 160, 16000, 1, 160))
            await asyncio.sleep(10)

    class Vad:
        def push_frame(self, _f): ...

        async def __aiter__(self):
            yield SimpleNamespace(type=kinds.START_OF_SPEECH)
            await asyncio.sleep(10)

    await call.start()
    llm = call.llm(say("Which day suits you?"))
    monkeypatch.setattr(pl.rtc, "AudioStream", lambda *a, **k: Audio())
    call.p.vad = SimpleNamespace(stream=Vad)
    call.stt.texts += ["I need an appointment", "for tomorrow"]
    listening = asyncio.create_task(call.p._listen(None))
    await call.until(lambda: call.p._pending)
    assert not llm.calls  # they are still talking: checked, not answered
    more.set()
    await call.until(lambda: llm.calls)
    assert llm.calls[0]["messages"][-1].content == "I need an appointment for tomorrow"
    listening.cancel()

    call.p._long_parts = 0
    call.stt.texts.append(PAIN)
    listening = asyncio.create_task(call.p._listen(None))
    await call.until(lambda: call.store.escalations)
    listening.cancel()


# ------------------------------------------------------------------------------ safety
async def test_an_emergency_does_not_wait_for_a_slow_reply(call):
    await call.start()
    call.p.llm = slow(2.0, "What day suits you?")
    call.says("I need an appointment")
    await call.until(lambda: type(call.p.llm).calls)  # the LLM is at work on it
    started = asyncio.get_running_loop().time()
    call.speaks(PAIN)
    await call.until(lambda: call.store.escalations)
    assert asyncio.get_running_loop().time() - started < 0.5
    assert call.p.ctx_engine.journey.state is JourneyState.ESCALATED
    await call.until(lambda: load_holding_line("nurse_transfer", "en").strip() in call.heard)
    await call.until(lambda: not call.p._urgent.is_set())


async def test_the_llm_never_sees_an_emergency_before_the_nurse(call):
    """However quickly transcripts come: no LLM request for a turn that raised HIGH."""
    await call.start()
    llm = call.llm()
    for text in (PAIN, "ಅಪ್ಪ ಉಸಿರಾಡುತ್ತಿಲ್ಲ"):
        call.speaks(text)
    await call.until(lambda: LINES["staff_already_asked"]["en"] in call.heard)
    assert not llm.calls and len(call.store.escalations) == 1


async def test_every_utterance_is_checked_before_the_llm(call, monkeypatch):
    order = []
    real = pl.safety_signals

    async def checked(ctx, text):
        order.append(("safety", text))
        return await real(ctx, text)

    monkeypatch.setattr(pl, "safety_signals", checked)
    await call.start()
    for text in ("Hello there", "I want a check-up"):
        call.p.llm = slow(0, "Sure.")
        inner = call.p.llm.stream

        def stream(messages, tools=(), _inner=inner, **k):
            order.append(("llm", messages[-1].content))
            return _inner(messages, tools, **k)

        call.p.llm.stream = stream
        call.speaks(text)
        await call.idle()
    assert order == [
        ("safety", "Hello there"),
        ("llm", "Hello there"),
        ("safety", "I want a check-up"),
        ("llm", "I want a check-up"),
    ]


async def test_safety_check_crash_falls_back_to_the_keyword_rules(call, monkeypatch):
    async def broken(*_a):
        raise RuntimeError("redis is gone")

    monkeypatch.setattr(pl, "safety_signals", broken)
    await call.start()
    call.speaks("I can’t breathe")  # with the apostrophe speech recognition may write
    await call.until(lambda: call.store.escalations)


async def test_emergency_while_text_to_speech_is_down_still_reaches_staff(call):
    await call.start()
    call.p.speaker._cache.clear()
    call.tts.fail = 10_000
    call.speaks(PAIN)
    await call.until(lambda: call.store.escalations)


# ----------------------------------------------------------------------------- booking
def slot(messages):
    options = last_tool_result(messages, "check_slots")["options"]
    return [tool("book_slot", patient_id="pat_lakshmi", slot_id=options[0]["slot_id"])]


def times():
    day = (now_ist().date() + timedelta(days=1)).isoformat()
    return [tool("check_slots", department="General Medicine", date_from=day)]


async def ready_to_book(call) -> None:
    from anshin_core.orchestrator import bind_journey

    await call.start()
    call.verified()
    await bind_journey(call.p.ctx_engine, "pat_lakshmi")
    call.p.ctx_engine.journey = pl.replace(
        call.p.ctx_engine.journey, state=JourneyState.OFFER_AND_BOOK
    )
    # the caller heard the times before this turn, so they can choose one now
    call.p.ctx_engine.slots_heard = dict.fromkeys(call.hospital.slots, -1)


async def test_a_real_booking_is_announced(call):
    await ready_to_book(call)
    call.llm(times(), slot, say("Done, it's booked. See you then."))
    call.says("The first one is fine")
    await call.idle()
    assert len(call.hospital.appointments) == 1
    assert "Done, it's booked." in call.tts.lines and "See you then." in call.tts.lines
    assert not call.spoken("not_confirmed")


async def test_a_booking_nobody_made_is_never_announced(call):
    await ready_to_book(call)
    call.llm(say("I've booked it for Monday. The details are on WhatsApp."))
    call.says("Yes, book it")
    await call.idle()
    said = " ".join(call.tts.lines)
    assert "booked it" not in said and "WhatsApp" not in said
    assert call.spoken("not_confirmed") == 1
    remembered = " ".join(str(m.content) for m in call.p.ctx_engine.history)
    assert "booked it" not in remembered and LINES["not_confirmed"]["en"] in remembered


async def test_a_failed_booking_is_never_announced(call):
    await ready_to_book(call)
    call.hospital.booking_down = True
    call.llm(times(), slot, say("Your appointment is booked."))
    call.says("The first one is fine")
    await call.idle()
    assert not call.hospital.appointments
    assert "Your appointment is booked." not in call.tts.lines
    assert call.spoken("not_confirmed") == 1


async def test_a_claim_before_the_booking_waits_for_it(call):
    """The model says "booked" and only then proposes it: said once it is true."""
    await ready_to_book(call)

    def early(messages):
        return [*say("I've booked it for you. "), *slot(messages)]

    call.llm(times(), early, say("It's booked now."))
    call.says("The first one")
    await call.idle()
    assert "I've booked it for you." not in call.tts.lines
    assert "It's booked now." in call.tts.lines and not call.spoken("not_confirmed")


async def test_the_truth_after_an_early_claim_is_heard(call):
    await ready_to_book(call)
    call.hospital.booking_down = True

    def early(messages):
        return [*say("I've booked it for you. "), *slot(messages)]

    call.llm(times(), early, say("Sorry, that did not go through. The front desk will call you."))
    call.says("The first one")
    await call.idle()
    assert "booked it" not in call.heard and "The front desk will call you." in call.heard
    assert "booked it" not in " ".join(str(m.content) for m in call.p.ctx_engine.history)


async def test_an_existing_appointment_may_be_confirmed(call, monkeypatch):
    found = [{"id": "a1"}]

    async def upcoming(_ctx, _pid):
        return found

    monkeypatch.setattr(pl, "upcoming_appointments", upcoming)
    await call.start()
    call.verified()
    call.llm(say("Your appointment is booked for Monday."), say("Your appointment is booked."))
    call.says("When is my appointment?")
    await call.idle()
    assert "Your appointment is booked for Monday." in call.tts.lines
    found.clear()
    call.says("And now?")
    await call.idle()
    assert call.spoken("not_confirmed") == 1


async def test_nobody_is_said_to_have_joined_before_they_have(call):
    await call.start()
    call.llm(say("The nurse is on the line now. Anything else?"))
    call.says("What about my report?")
    await call.idle()
    assert "The nurse is on the line now." not in call.tts.lines
    assert "Anything else?" in call.tts.lines


# ---------------------------------------------------------------------------- failures
async def test_an_empty_answer_is_not_silence(call):
    await call.start()
    call.llm(say(""))
    call.says("Hello?")
    await call.idle()
    assert call.spoken("try_again") == 1


async def test_a_crash_only_promises_a_call_with_a_ticket(call, monkeypatch):
    async def crash(*_a, **_k):
        raise RuntimeError("bug")
        yield

    monkeypatch.setattr(pl, "handle_turn", crash)
    await call.start()
    call.says("I need an appointment")
    await call.idle()
    assert len(call.store.callbacks) == 1
    assert load_holding_line("engine_not_ready", "en").strip() in call.tts.lines
    call.p.staff._tickets.clear()

    async def down(*_a, **_k):
        raise RuntimeError("api down")

    monkeypatch.setattr(call.store, "create_callback", down)
    call.says("Hello?")
    await call.idle()
    assert call.spoken("try_again") == 1


async def test_llm_errors_end_in_a_callback_not_silence(call):
    await call.start()
    call.llm([LLMError("429")], [LLMError("429")])
    call.says("I need an appointment")
    await call.idle()
    assert load_holding_line("front_desk_callback", "en").strip() in call.tts.lines
    assert len(call.store.callbacks) == 1


async def test_a_long_wait_is_explained_twice_at_most(call, monkeypatch):
    monkeypatch.setattr(pl, "FIRST_WORD_S", 0.05)
    monkeypatch.setattr(pl, "STILL_WORKING_S", 0.05)
    await call.start()
    call.p.llm = slow(0.5, "Monday is free.")
    call.says("When is the doctor free?")
    await call.until(lambda: "Monday is free." in call.heard)
    assert call.heard.count(LINES["still_working"]["en"]) == pl.MAX_REPROMPTS


async def test_a_slow_turn_with_a_tool_is_not_silence(call, monkeypatch):
    """The engine's timer starts again after a tool: ours counts from the caller's last word."""
    monkeypatch.setattr(pl, "FIRST_WORD_S", 0.05)
    await call.start()
    call.p.s.llm_first_token_timeout_ms = 100  # the engine says it too: heard only once
    call.p.llm = slow(0.3, "Monday is free.")
    call.says("When is the doctor free?")
    await call.until(lambda: "Monday is free." in call.heard)
    assert call.heard.count(ONE_MOMENT["en"][0]) == 1
    assert not any(other in call.heard for other in ONE_MOMENT["en"][1:])


async def test_a_quick_answer_has_no_one_moment(call):
    await call.start()
    call.p.llm = slow(0.01, "Monday is free.")
    call.says("When is the doctor free?")
    await call.until(lambda: "Monday is free." in call.heard)
    assert not any(wait in call.heard for wait in ONE_MOMENT["en"])


async def test_one_moment_is_not_always_the_same(call, monkeypatch):
    monkeypatch.setattr(pl, "FIRST_WORD_S", 0.01)
    await call.start()
    for n in range(2):
        call.p.llm = slow(0.05, f"Answer {n}.")
        call.says(f"Question {n}")
        await call.idle()
    assert ONE_MOMENT["en"][0] in call.heard and ONE_MOMENT["en"][1] in call.heard


async def test_speech_recognition_down_ends_in_a_callback(call):
    await call.start()
    call.stt.down = True
    for _ in range(pl.MAX_KEYPAD_PROMPTS + 1):
        call.says("x")
        await call.idle()
    assert len(call.store.callbacks) == 1 and call.spoken("cannot_hear") == 1


async def test_slow_text_to_speech_is_not_tried_again(call, monkeypatch):
    monkeypatch.setattr("agent.speaker.RETRY_WITHIN_S", 0.01)
    await call.start()
    await call.idle()
    await asyncio.sleep(0.05)
    call.tts.fail, call.tts.delay, before = 10_000, 0.05, call.tts.requests
    spoken = await call.p.speaker.say(["One.", "Two.", "Three."], lang="en")
    assert spoken.failed == ["One.", "Two.", "Three."]
    assert call.tts.requests - before == 1


async def test_a_line_kept_from_an_earlier_call_is_heard_when_the_voice_is_down(call, tmp_path):
    cache = LineCache(Settings(_env_file=None), tmp_path)
    trouble = LINES["voice_trouble"]["en"]
    cache.save(trouble, "en", "normal", [AudioChunk(pcm=b"\1\0" * 800, sample_rate=cache.rate)])
    await call.start()
    call.p.speaker._lines = cache
    call.p.speaker._cache.clear()
    call.tts.fail = 10_000
    played = []
    real = call.p.speaker.source.capture_frame

    async def capture(frame):
        played.append(frame)
        await real(frame)

    call.p.speaker.source.capture_frame = capture
    await call.p.say_line("Something new.")
    assert played and len(call.store.callbacks) == 1


async def test_fixed_lines_are_paid_for_once(tmp_path):
    greeting = load_holding_line("greeting", "en")
    tts, requests = FakeTTS(), []
    for _ in range(3):  # three calls, three processes
        speaker = Speaker(FakeRoom(), tts, LineCache(Settings(_env_file=None), tmp_path))
        speaker.source = SimpleNamespace(
            capture_frame=lambda _f: asyncio.sleep(0),
            wait_for_playout=lambda: asyncio.sleep(0),
            queued_duration=0.0,
            clear_queue=lambda: None,
        )
        assert (await speaker.say([greeting], lang="en")).text
        requests.append(tts.requests)
    assert requests == [1, 1, 1]


# ------------------------------------------------------------- the caller's connection
async def test_a_dropped_connection_is_not_a_hang_up(call, monkeypatch):
    monkeypatch.setattr(pl, "RECONNECT_S", 0.3)
    await call.start()
    call.room.leave("caller-1", rtc.DisconnectReason.SIGNAL_CLOSE)
    await asyncio.sleep(0.05)
    waiting = asyncio.create_task(call.p._say(["Not to nobody."]))
    await asyncio.sleep(0.05)
    assert not call.task.done() and "Not to nobody." not in call.tts.lines
    call.room.join("caller-1")
    await call.until(lambda: call.spoken("reconnected") == 1)
    await waiting
    assert not call.task.done()


async def test_a_caller_who_does_not_come_back_has_left(call, monkeypatch):
    monkeypatch.setattr(pl, "RECONNECT_S", 0.05)
    await call.start()
    call.says(PAIN)
    await call.until(lambda: call.store.escalations)
    call.room.leave("caller-1", rtc.DisconnectReason.CONNECTION_TIMEOUT)
    await asyncio.wait_for(call.task, 5)
    assert call.outcome == "escalated" and len(call.store.callbacks) == 1


# ----------------------------------------------------------------- a nurse without sound
async def test_staff_without_a_microphone_are_not_called_joined(call, monkeypatch):
    monkeypatch.setattr(staff_mod, "AUDIO_WAIT_S", 0.05)
    call.p.s.staff_wait_s = 0.05
    await call.start()
    nurse = call.room.join("staff-nurse")
    await call.until(lambda: call.spoken("staff_not_audible") == 1)
    messages = [d.get("message") for t, d in call.room.data if t == "agent_status"]
    assert not any("has joined" in (m or "") for m in messages)
    await call.until(lambda: call.store.callbacks)
    nurse.track_publications["t"] = SimpleNamespace(kind=rtc.TrackKind.KIND_AUDIO, track=None)
    call.room.fire("track_published", nurse.track_publications["t"], nurse)
    await call.until(lambda: "has joined" in (call.room.data[-1][1].get("message") or ""))


async def test_staff_with_a_microphone_are_not_talked_over(call, monkeypatch):
    monkeypatch.setattr(staff_mod, "AUDIO_WAIT_S", 0.05)
    await call.start()
    nurse = SimpleNamespace(
        identity="staff-nurse",
        track_publications={"t": SimpleNamespace(kind=rtc.TrackKind.KIND_AUDIO)},
    )
    call.room.remote_participants["staff-nurse"] = nurse
    call.room.fire("participant_connected", nurse)
    await asyncio.sleep(0.15)
    assert not call.spoken("staff_not_audible")
    assert "has joined" in call.room.data[-1][1]["message"]


# ------------------------------------------------------------------------------- setup
def test_a_call_loads_no_http_library():
    """httpx, httpcore and anyio load parts of themselves at the first client and the first
    request. In a new process, as for a call: all of that has happened before it."""
    code = """
import asyncio, sys
from agent import net, pipeline
pipeline.load_early()
before = set(sys.modules)

async def answer(reader, writer):
    await reader.readuntil(b"\\r\\n\\r\\n")
    writer.write(b"HTTP/1.1 200 OK\\r\\nContent-Length: 2\\r\\n\\r\\nok")
    await writer.drain()

async def main():
    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with net.http_client(f"http://127.0.0.1:{port}") as client:
        assert (await client.get("/")).text == "ok"
    server.close()

asyncio.run(main())
late = {m for m in set(sys.modules) - before if m.split(".")[0] in HTTP}
print("late:", sorted(late))
""".replace("HTTP}", "('httpx', 'httpcore', 'anyio', 'h11', 'sniffio')}")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "late: []", done.stdout + done.stderr


def test_a_failed_preload_does_not_stop_the_agent(monkeypatch, caplog):
    def broken(*_a, **_k):
        raise ImportError("moved in a new version")

    monkeypatch.setattr(pl, "import_module", broken)
    pl.load_early()
    assert "could not preload the HTTP libraries" in caplog.text


def test_connections_outlive_a_pause_between_turns():
    from agent import net

    s = Settings(
        _env_file=None,
        sarvam_api_key="x",
        llm_provider="gemini",
        gemini_api_key="x",
        llm_api_key="",
    )
    llm = net.get_agent_llm(s)
    clients = [net.http_client(), net.get_agent_stt(s)._client]
    clients += [llm.first._client, llm.second._client]
    for c in clients:
        assert c._transport._pool._keepalive_expiry == net.KEEP_OPEN_S
    assert not net.get_agent_llm(Settings(_env_file=None, gemini_api_key="", llm_api_key=""))


def test_outcomes_follow_the_tools(call):
    def result(ok):
        return Event(type="tool.result", hospital_id="h", payload={"tool": "book_slot", "ok": ok})

    assert call.p._booked is None
    call.p._note_outcome(result(False))
    assert call.p._booked is False
    call.p._note_outcome(result(True))
    assert call.p._booked is True and call.p._outcome == "booked"


# ------------------------------------------------------------------------- a code by SMS
def press(call, digit: str, **extra) -> None:
    data = json.dumps({"digit": digit, **extra}).encode()
    call.room.fire("data_received", SimpleNamespace(topic="dtmf", data=data, participant=None))


async def test_a_code_typed_on_the_keypad_is_one_turn(call):
    await call.start(known=False)
    ctx = call.p.ctx_engine
    ctx.pending_otp = {"otp_id": "x", "patient_id": "pat_asha"}
    llm = call.llm(say("Thank you."))
    for digit in "99*12":  # a wrong start, and then the code
        press(call, digit)
    press(call, "2", language=True)  # the page's Hindi button is not a digit of the code
    await call.until(lambda: call.p.lang == "hi")
    assert not llm.calls
    for digit in "0012":  # neither a language nor "a person, please"
        press(call, digit)
    await call.until(lambda: llm.calls)
    assert "120012" in llm.calls[0]["messages"][-1].content
    shown = [m["text"] for topic, m in call.room.data if topic == "captions"]
    assert "[keypad ••••••]" in shown and not any("120012" in t for t in shown)
    assert not call.store.escalations and call.p.lang == "hi"

    press(call, "0")  # no code starts with it: a person, please
    await call.until(lambda: call.store.escalations)


async def test_keys_mean_the_same_as_before_without_a_code(call):
    await call.start()
    press(call, "2")
    await call.until(lambda: call.p.lang == "hi")
    press(call, "0")
    await call.until(lambda: call.store.escalations)


async def test_the_number_of_the_call_is_known_to_the_engine(call):
    """So a new caller does not have to say ten digits."""
    await call.p.redis.set("anshin:caller-number:call-test", "919800000001")
    await call.start(known=False, channel="whatsapp")
    assert call.p.ctx_engine.caller_phone == "919800000001"
    assert not call.p.ctx_engine.keypad and not call.p.ctx_engine.caller_known
    assert not any("9800000001" in json.dumps(m) for _, m in call.room.data)
