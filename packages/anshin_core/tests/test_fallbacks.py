import asyncio

import fakeredis.aioredis
import pytest
from anshin_core.resilience import chaos
from anshin_core.resilience.fallbacks import (
    FallbackAction as A,
)
from anshin_core.resilience.fallbacks import (
    on_booking_failure,
    on_llm_timeout,
    on_safety_classifier_down,
    on_stt_timeout,
    on_whatsapp_undelivered,
)
from anshin_core.resilience.timeouts import StageTimeout, first_item_within, with_timeout
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.tracing.stage_timer import StageTimer


def test_failure_table():
    assert (
        on_stt_timeout(fallback_available=True, fallback_already_tried=False) is A.USE_FALLBACK_STT
    )
    assert on_stt_timeout(fallback_available=False, fallback_already_tried=False) is A.KEYPAD
    assert on_stt_timeout(fallback_available=True, fallback_already_tried=True) is A.KEYPAD
    assert on_llm_timeout(retries_done=0) is A.HOLDING_LINE_AND_RETRY
    assert on_llm_timeout(retries_done=1) is A.CREATE_CALLBACK
    assert on_booking_failure(consecutive_failures=1) is A.RETRY
    assert on_booking_failure(consecutive_failures=2) is A.CALLBACK_NEVER_CONFIRM
    assert on_whatsapp_undelivered() is A.SEND_SMS
    assert on_safety_classifier_down() is A.RULES_ONLY_LOWER_BAR


async def test_with_timeout_raises_stage_timeout():
    with pytest.raises(StageTimeout) as e:
        await with_timeout(asyncio.sleep(1), 20, "stt")
    assert e.value.stage == "stt"


async def test_first_token_timeout():
    async def slow():
        await asyncio.sleep(1)
        yield "late"

    async def fast():
        yield "a"
        await asyncio.sleep(0.05)  # later tokens may be slower; only the first is timed
        yield "b"

    with pytest.raises(StageTimeout):
        async for _ in first_item_within(slow(), 20, "llm"):
            pass
    assert [x async for x in first_item_within(fast(), 200, "llm")] == ["a", "b"]


async def test_chaos_flags_roundtrip():
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    assert await chaos.is_failing(r, "booking") is False
    await chaos.set_flag(r, "booking", True)
    assert await chaos.is_failing(r, chaos.FailureFlag.BOOKING) is True
    flags = await chaos.all_flags(r)
    assert flags["booking"] and not flags["llm"]
    await chaos.set_flag(r, "booking", False)
    assert await chaos.is_failing(r, "booking") is False


def test_output_filter_blocks_doses_and_diagnoses():
    assert not filter_sentence("Take 500 mg paracetamol twice a day").allowed
    assert filter_sentence("You probably have a heart problem").reason == "diagnosis"
    assert filter_sentence("OPD opens at 8 am.").allowed
    assert filter_sentence("OPD opens at 8 am.", has_source=False).open_ticket


def test_stage_timer_deltas():
    t = StageTimer(turn=1, t0=0.0)
    t.marks = {
        "end_of_turn": 200,
        "transcript": 450,
        "safety": 480,
        "llm_first_sentence": 900,
        "filter_first_audio": 1050,
    }
    r = t.result()
    assert (r.end_of_turn_ms, r.transcript_ms, r.safety_ms) == (200, 250, 30)
    assert r.total_ms == 1050 and r.total_ms <= r.budget_ms


async def test_slow_first_item_says_holding_line_and_keeps_waiting():
    """DECISIONS #27: 1.2 s -> holding line, same request goes on; only the hard limit
    raises."""
    from anshin_core.resilience.timeouts import first_item_with_holding

    said = []

    async def hold():
        said.append("one moment")

    async def slowish():
        await asyncio.sleep(0.05)
        yield "a"
        yield "b"

    got = [x async for x in first_item_with_holding(slowish(), 10, 500, hold, "llm")]
    assert got == ["a", "b"] and said == ["one moment"]

    said.clear()

    async def stuck():
        await asyncio.sleep(1)
        yield "never"

    with pytest.raises(StageTimeout):
        async for _ in first_item_with_holding(stuck(), 10, 40, hold, "llm"):
            pass
    assert said == ["one moment"]

    async def fast():
        yield "x"

    said.clear()
    assert [x async for x in first_item_with_holding(fast(), 100, 500, hold, "llm")] == ["x"]
    assert said == []
