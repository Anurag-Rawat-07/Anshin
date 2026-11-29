import pytest
from anshin_core.journey import (
    Actor,
    JourneySnapshot,
    TransitionError,
    Urgency,
    allowed_tools,
    apply_tool_result,
    can_transition,
    raise_urgency,
    tool_denial_reason,
    transition,
)
from anshin_core.journey import (
    JourneyState as S,
)
from anshin_core.journey.states import HAPPY_PATH
from anshin_core.journey.transitions import ALLOWED_TOOLS, TRANSITIONS


def test_every_state_has_tables():
    for s in S:
        assert s in ALLOWED_TOOLS
        assert s in TRANSITIONS


def test_happy_path_is_walkable():
    snap = JourneySnapshot("j1")
    for nxt in HAPPY_PATH[1:]:
        snap, ev = transition(snap, nxt)
        assert ev["to"] == nxt.value
    assert snap.state is S.FOLLOW_UP
    assert snap.version == len(HAPPY_PATH)


@pytest.mark.parametrize("state", [s for s in S if s is not S.ESCALATED])
def test_escalated_reachable_from_every_state(state):
    assert can_transition(state, S.ESCALATED)
    snap, _ = transition(JourneySnapshot("j", state=state), S.ESCALATED, reason="test")
    assert snap.state is S.ESCALATED
    assert snap.previous_state is state


def test_cannot_skip_states():
    with pytest.raises(TransitionError):
        transition(JourneySnapshot("j"), S.OFFER_AND_BOOK)


def test_only_staff_leaves_escalated():
    snap = JourneySnapshot("j", state=S.ESCALATED)
    with pytest.raises(TransitionError):
        transition(snap, S.OFFER_AND_BOOK, actor=Actor.AGENT)
    new, ev = transition(snap, S.OFFER_AND_BOOK, actor=Actor.STAFF)
    assert new.state is S.OFFER_AND_BOOK and ev["actor"] == "staff"


def test_allowed_tools_per_state():
    assert "book_slot" in allowed_tools(S.OFFER_AND_BOOK)
    assert "book_slot" not in allowed_tools(S.VERIFY_CALLER)
    assert allowed_tools(S.ESCALATED) == frozenset({"create_callback", "hospital_info"})
    for s in S:
        assert "create_callback" in allowed_tools(s)


def test_denial_reason_is_actionable():
    assert tool_denial_reason(S.OFFER_AND_BOOK, "book_slot") is None
    reason = tool_denial_reason(S.VERIFY_CALLER, "book_slot")
    assert reason and "VERIFY_CALLER" in reason and "verify_caller" in reason
    assert "nurse" in tool_denial_reason(S.ESCALATED, "book_slot")


def test_tool_results_advance_state():
    snap = JourneySnapshot("j")
    snap, ev = apply_tool_result(snap, "verify_caller", ok=True)
    assert snap.state is S.COLLECT_DETAILS and ev
    same, ev = apply_tool_result(snap, "check_slots", ok=False)
    assert same is snap and ev is None
    snap, _ = apply_tool_result(snap, "check_slots", ok=True)
    snap, _ = apply_tool_result(snap, "book_slot", ok=True)
    assert snap.state is S.CONFIRM_WHATSAPP
    snap, _ = apply_tool_result(snap, "escalate", ok=True)
    assert snap.state is S.ESCALATED


def test_urgency_never_goes_down_and_high_escalates():
    snap = JourneySnapshot("j", state=S.OFFER_AND_BOOK)
    snap, evs = raise_urgency(snap, Urgency.MEDIUM, reason="dizzy")
    assert snap.urgency is Urgency.MEDIUM and [t for t, _ in evs] == ["urgency.changed"]
    snap2, evs = raise_urgency(snap, Urgency.LOW)
    assert snap2 is snap and evs == []
    snap, evs = raise_urgency(snap, Urgency.HIGH, reason="chest pain")
    assert snap.urgency is Urgency.HIGH and snap.state is S.ESCALATED
    assert [t for t, _ in evs] == ["urgency.changed", "journey.state_changed"]
