from anshin_core.journey import JourneySnapshot
from anshin_core.journey import JourneyState as S
from anshin_core.journey.states import Channel
from anshin_core.models import ToolProposal
from anshin_core.tools.context import CallContext
from anshin_core.tools.guards import guard_book_slot, guard_reschedule
from anshin_core.tools.idempotency import idempotency_key
from anshin_core.tools.registry import run_tool, tool_specs


def ctx(**kw):
    async def free(slot_id: str) -> bool:
        return slot_id != "slot_taken"

    base = dict(
        hospital_id="h",
        journey=JourneySnapshot("j1", state=S.OFFER_AND_BOOK),
        channel=Channel.VOICE,
        caller_verified=True,
        caller_patient_id="pat_ravi",
        can_book_for=frozenset({"pat_lakshmi"}),
        slot_is_free=free,
        slots_heard={"slot_1": 1, "slot_taken": 1},
        caller_turns=2,
    )
    base.update(kw)
    return CallContext(**base)


async def test_book_slot_passes_all_checks():
    g = await guard_book_slot(ctx(), "pat_lakshmi", "slot_1")
    assert g.ok and g.idempotency_key and g.duplicate_result is None


async def test_wrong_state_denied():
    g = await guard_book_slot(ctx(journey=JourneySnapshot("j1")), "pat_lakshmi", "slot_1")
    assert not g.ok and "not allowed" in g.reason


async def test_unverified_caller_denied():
    g = await guard_book_slot(ctx(caller_verified=False), "pat_lakshmi", "slot_1")
    assert not g.ok and "verify_caller" in g.reason


async def test_family_without_can_book_denied():
    g = await guard_book_slot(ctx(can_book_for=frozenset()), "pat_lakshmi", "slot_1")
    assert not g.ok and "not linked" in g.reason


async def test_taken_slot_denied():
    g = await guard_book_slot(ctx(), "pat_lakshmi", "slot_taken")
    assert not g.ok and "check_slots" in g.reason


async def test_a_time_the_caller_has_not_heard_is_denied():
    for turns in ({"slot_1": 2}, {}):  # found in this same turn, or never
        g = await guard_book_slot(ctx(slots_heard=turns), "pat_lakshmi", "slot_1")
        assert not g.ok and "has not chosen this time" in g.reason
        booked = ctx(slots_heard=turns, journey=JourneySnapshot("j1", state=S.REMIND_RESCHEDULE))
        g = await guard_reschedule(booked, "pat_lakshmi", "appt_1", "slot_1")
        assert not g.ok and "Nothing was booked or moved" in g.reason


async def test_repeat_returns_previous_result():
    c = ctx()
    key = idempotency_key("j1", "book_slot", {"patient_id": "pat_lakshmi", "slot_id": "slot_1"})
    await c.idempotency.put(key, {"appointment_id": "appt_1"})
    g = await guard_book_slot(c, "pat_lakshmi", "slot_1")
    assert g.ok and g.duplicate_result == {"appointment_id": "appt_1"}


async def test_run_tool_reports_reason_never_raises():
    res = await run_tool(ToolProposal(tool_call_id="t1", tool="book_slot", args={}), ctx())
    assert not res.ok and "Bad arguments" in res.reason
    res = await run_tool(ToolProposal(tool_call_id="t2", tool="nope"), ctx())
    assert not res.ok and "Unknown tool" in res.reason
    res = await run_tool(
        ToolProposal(
            tool_call_id="t3",
            tool="book_slot",
            args={"patient_id": "pat_lakshmi", "slot_id": "slot_1"},
        ),
        ctx(),
    )
    # no hospital mocks reachable in unit tests: a reason for the LLM, never an exception
    assert not res.ok and "did not respond" in res.reason


def test_llm_only_sees_allowed_tools():
    names = {t.name for t in tool_specs(ctx(journey=JourneySnapshot("j", state=S.ESCALATED)))}
    assert names == {"create_callback", "hospital_info"}  # read-only lookup is fine
