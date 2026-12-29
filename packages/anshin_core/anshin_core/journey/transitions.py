"""The tables the state machine enforces. Small on purpose: both devs depend on them.

* ``ALLOWED_TOOLS``: which tools the LLM may *propose* in each state. Anything else is
  refused with a reason that goes back to the LLM.
* ``TRANSITIONS``: which state changes code may make. ``ESCALATED`` is reachable from
  every state; leaving ``ESCALATED`` needs a person (``Actor.STAFF``).
* ``TOOL_ADVANCES``: a successful tool result in a state moves the journey forward.
"""

from __future__ import annotations

from .states import JourneyState as S

# Tools that are available in every state except ESCALATED: the safety net, and questions a
# caller can ask at any time. They change nothing in the journey.
ALWAYS_ALLOWED: frozenset[str] = frozenset(
    {"escalate", "create_callback", "hospital_info", "report_status", "bill_estimate"}
)

ALLOWED_TOOLS: dict[S, frozenset[str]] = {
    S.VERIFY_CALLER: frozenset({"verify_caller", "lookup_patient", "register_patient"})
    | ALWAYS_ALLOWED,
    S.COLLECT_DETAILS: frozenset({"lookup_patient", "check_slots"}) | ALWAYS_ALLOWED,
    S.OFFER_AND_BOOK: frozenset({"check_slots", "book_slot"}) | ALWAYS_ALLOWED,
    S.CONFIRM_WHATSAPP: frozenset({"send_confirmation"}) | ALWAYS_ALLOWED,
    S.REMIND_RESCHEDULE: frozenset({"check_slots", "reschedule", "send_confirmation"})
    | ALWAYS_ALLOWED,
    S.QUEUE_VISIT_DAY: frozenset({"queue_status", "send_confirmation"}) | ALWAYS_ALLOWED,
    S.FOLLOW_UP: frozenset({"send_confirmation", "check_slots"}) | ALWAYS_ALLOWED,
    # Bookings are paused once escalated; a callback ticket or a document lookup only.
    S.ESCALATED: frozenset({"create_callback", "hospital_info"}),
}

TRANSITIONS: dict[S, frozenset[S]] = {
    S.VERIFY_CALLER: frozenset({S.COLLECT_DETAILS}),
    S.COLLECT_DETAILS: frozenset({S.OFFER_AND_BOOK}),
    S.OFFER_AND_BOOK: frozenset({S.CONFIRM_WHATSAPP}),
    S.CONFIRM_WHATSAPP: frozenset({S.REMIND_RESCHEDULE}),
    # reschedule re-confirms on WhatsApp; a full re-book goes back to OFFER_AND_BOOK
    S.REMIND_RESCHEDULE: frozenset({S.QUEUE_VISIT_DAY, S.CONFIRM_WHATSAPP, S.OFFER_AND_BOOK}),
    S.QUEUE_VISIT_DAY: frozenset({S.FOLLOW_UP}),
    S.FOLLOW_UP: frozenset({S.OFFER_AND_BOOK}),
    # Leaving ESCALATED is a staff decision; staff may resume at any non-escalated state.
    S.ESCALATED: frozenset(s for s in S if s is not S.ESCALATED),
}

TOOL_ADVANCES: dict[tuple[S, str], S] = {
    (S.VERIFY_CALLER, "verify_caller"): S.COLLECT_DETAILS,
    (S.VERIFY_CALLER, "register_patient"): S.COLLECT_DETAILS,
    (S.COLLECT_DETAILS, "check_slots"): S.OFFER_AND_BOOK,
    (S.OFFER_AND_BOOK, "book_slot"): S.CONFIRM_WHATSAPP,
    (S.CONFIRM_WHATSAPP, "send_confirmation"): S.REMIND_RESCHEDULE,
    (S.REMIND_RESCHEDULE, "reschedule"): S.CONFIRM_WHATSAPP,
    (S.FOLLOW_UP, "check_slots"): S.OFFER_AND_BOOK,
}
