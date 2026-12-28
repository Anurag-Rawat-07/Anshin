"""What happens on a call between "a person will join" and that person joining, leaving,
or never coming. OWNER: Role A.

The engine decides *that* a call goes to staff (``apply_safety``, the ``escalate`` tool).
This follows it up on the live call, so the caller is never left in silence:

* no nurse-queue case could be saved -> an urgent callback ticket, so staff see something;
* the api is ringing the nurse and the backup (B-07) -> tell a quiet caller every 10 seconds
  that we are still with them;
* nobody joins within ``STAFF_WAIT_S`` -> tell the caller, and open a callback ticket;
* staff are in the room without a microphone -> tell the caller, then a callback ticket;
* staff leave -> resume if they released the case, otherwise ask again and wait again.

Rule 3 holds: only staff leave ``ESCALATED``. This reads the journey, it never changes it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from anshin_core.handoff.waiting import waiting_line
from anshin_core.journey.states import JourneyState, Urgency
from anshin_core.orchestrator import refresh_journey

from .lines import line

if TYPE_CHECKING:
    from .pipeline import CallPipeline

log = logging.getLogger("anshin.staff")
AUDIO_WAIT_S = 8.0  # staff joined, but no microphone yet
REJOIN_GRACE_S = 5.0  # a dropped connection often comes back; don't talk over it
STILL_TRYING_S = 10.0  # nobody has said anything for this long while people are being rung
HANDOFF_TOPIC = "handoff"  # from the api: docs/CONTRACTS.md
RINGING = frozenset({"ringing_nurse", "ringing_backup", "late"})
URGENT_CALLBACK_MIN = 5
ROUTINE_CALLBACK_MIN = 30


def is_staff(identity: str) -> bool:
    return identity.startswith("staff-")


class StaffHandoff:
    def __init__(self, call: CallPipeline) -> None:
        self.call = call
        #: a person was asked for and has not joined yet
        self.waiting = False
        self.target = "front_desk"
        #: staff can see this call in their queue
        self.has_case = False
        self._tickets: set[bool] = set()  # urgent? -> one ticket each per call
        self._timer: asyncio.Task | None = None
        #: the api is ringing people for this call
        self.ringing = False
        self._company: asyncio.Task | None = None

    # -------------------------------------------------------------------- asking
    async def requested(self, target: str, escalation_id: str | None) -> bool:
        """The engine handed the call to staff. ``escalation_id`` is None when no case
        could be saved (an unidentified caller, or the store is down). False if staff have
        nothing at all to see: the caller must be told (``tell_caller``)."""
        self.target = target
        self.has_case = self.has_case or escalation_id is not None
        self.waiting = not self.call.handed_over
        self._start_timer()
        if escalation_id is not None:
            return True
        log.error("no nurse-queue case for call %s: opening a ticket", self.call.call_id)
        return await self.open_ticket("Person needed on a live call, no case in the queue")

    @property
    def urgent(self) -> bool:
        ctx = self.call.ctx_engine
        return self.target == "duty_nurse" or ctx.journey.urgency is Urgency.HIGH

    @property
    def nurse_called(self) -> bool:
        """The duty nurse was asked for and has not joined yet."""
        escalated = self.call.ctx_engine.journey.state is JourneyState.ESCALATED
        return self.waiting and self.target == "duty_nurse" and escalated

    async def open_ticket(self, why: str) -> bool:
        """One urgent and one routine callback ticket per call at most. True if staff have
        a ticket. Tried again without the call id if the api has no row for the call yet."""
        urgent = self.urgent
        if urgent in self._tickets:
            return True
        ctx = self.call.ctx_engine
        if ctx.store is None:
            return False
        said = [m.content for m in ctx.history if m.role == "user" and m.content][-3:]
        who = ctx.patient_id or ctx.caller_patient_id
        details = (
            f"Call {self.call.call_id}, {self.call.caller_masked}, language {ctx.lang}"
            + (f", patient {who}" if who else ", caller not identified")
            + (f". Said: {' / '.join(said)}" if said else "")
        )
        minutes = URGENT_CALLBACK_MIN if urgent else ROUTINE_CALLBACK_MIN
        for call_id in (ctx.call_id, None):
            try:
                await ctx.store.create_callback(
                    ctx.hospital_id,
                    ctx.journey.journey_id if ctx.journey_persisted else None,
                    call_id,
                    f"URGENT: {why}" if urgent else why,
                    details,
                    datetime.now(UTC) + timedelta(minutes=minutes),
                )
            except Exception as exc:  # noqa: BLE001 - tell the caller the truth instead
                log.warning("callback ticket (call_id=%s) failed: %r", call_id, exc)
                continue
            self._tickets.add(urgent)
            return True
        return False

    # ------------------------------------------------------------------- waiting
    def _start_timer(self) -> None:
        self.stop_timer()
        if self.waiting:
            self._timer = asyncio.create_task(self._wait())

    def ladder(self, state: str) -> None:
        """What the api's handoff ladder is doing (topic ``handoff``)."""
        self.ringing = state in RINGING
        if state == "closed":
            self.call.enqueue(self._case_closed)
        elif self.ringing and (self._company is None or self._company.done()):
            self._company = asyncio.create_task(self._keep_company())

    async def _keep_company(self) -> None:
        """Never leave a caller in silence while people are being rung."""
        while self.ringing and self.waiting and not self.call.handed_over:
            await asyncio.sleep(STILL_TRYING_S / 10)
            if self.call.quiet_for() >= STILL_TRYING_S:
                self.call.touch()  # one line at a time, also if it cannot be spoken
                self.call.enqueue(self._still_here)

    async def _still_here(self) -> None:
        if self.ringing and self.waiting and not self.call.handed_over:
            await self.call.say_line(waiting_line(self.call.ctx_engine), style="calm")

    async def _case_closed(self) -> None:
        """Staff closed the case without joining the call."""
        if self.waiting and not self.call.handed_over:
            outcome = await self._outcome()
            if outcome != "open":
                self.waiting = False
                self.stop_timer()
                await self._resolved(outcome)

    def stop_timer(self) -> None:
        if self._timer is not None and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = None

    async def _wait(self) -> None:
        await asyncio.sleep(self.call.s.staff_wait_s)
        self.call.enqueue(self.tell_caller)

    async def tell_caller(self) -> None:
        """Nobody has joined: say truthfully what staff know, and give them a ticket."""
        if not self.waiting or self.call.handed_over:
            return
        if self.call.ctx_engine.journey.state is JourneyState.ESCALATED:
            outcome = await self._outcome()  # staff may have dealt with it without joining
            if outcome != "open":
                self.waiting = False
                self.stop_timer()
                await self._resolved(outcome)
                return
        ticket = await self.open_ticket("Nobody joined a call that was handed to staff")
        ctx = self.call.ctx_engine
        if ticket and ctx.caller_known:
            key = "staff_will_call"
        elif ticket or self.has_case:
            key = "staff_stay_on_line"
        else:
            key = "staff_unreachable"
        log.warning("nobody joined call %s (%s)", self.call.call_id, key)
        if self.waiting and not self.call.handed_over:  # they may have joined meanwhile
            await self.call.say_line(line(key, ctx.lang), style="calm")

    # ----------------------------------------------------------- joining, leaving
    def joined(self) -> None:
        self.waiting = False
        self.stop_timer()
        self._timer = asyncio.create_task(self._check_audio())

    async def _check_audio(self) -> None:
        """In the room is not the same as heard."""
        call = self.call
        await asyncio.sleep(AUDIO_WAIT_S)
        if not call.staff_present() or call.staff_audible():
            return
        log.warning("staff joined call %s without a microphone", call.call_id)
        await call.say_beside_staff(line("staff_not_audible", call.ctx_engine.lang))
        await asyncio.sleep(call.s.staff_wait_s)
        if call.staff_present() and not call.staff_audible():
            await self.open_ticket("Staff joined a call but could not be heard")

    async def left(self) -> None:
        """A staff member dropped out. Runs as its own task."""
        await asyncio.sleep(REJOIN_GRACE_S)
        if not self.call.staff_present():
            self.call.enqueue(self._after_staff)

    async def _after_staff(self) -> None:
        call, ctx = self.call, self.call.ctx_engine
        if call.staff_present() or not call.handed_over:
            return
        outcome = await self._outcome()
        if call.staff_present():  # someone joined while we were checking
            return
        call.handed_over = False
        self.stop_timer()
        log.info("staff left call %s: %s", call.call_id, outcome)
        if outcome != "open":
            await self._resolved(outcome)
            return
        self.waiting = True
        self._start_timer()
        await self.open_ticket("Staff left a call that is still open")
        if not call.handed_over:
            await call.say_line(line("staff_left", ctx.lang), style="calm")

    async def _resolved(self, outcome: str) -> None:
        call, ctx = self.call, self.call.ctx_engine
        if outcome == "released":
            with contextlib.suppress(Exception):
                await refresh_journey(ctx)
            self.has_case = False
            self._tickets.clear()  # a later emergency on this call is a new one
            await call.say_line(line("anshin_back", ctx.lang))
        else:
            call.no_more_prompts()
            await call.say_line(line("case_closed", ctx.lang))

    async def caller_left(self) -> None:
        """The caller hung up before anyone joined: joining is no longer possible, so
        staff need a ticket to call back."""
        self.stop_timer()
        self.ringing = False
        if self.waiting:
            await self.open_ticket("Caller hung up before anybody joined")

    async def _outcome(self) -> str:
        """``released`` (Anshin carries on), ``closed`` (nothing more to do) or ``open``.
        Anything that cannot be checked counts as open: never drop a caller on a guess."""
        ctx = self.call.ctx_engine
        if ctx.journey.state is not JourneyState.ESCALATED:
            return "released"  # front desk: bookings were never paused
        if ctx.store is None:
            return "open"
        try:
            if not ctx.journey_persisted:  # never identified: only the case can be closed
                closed = ctx.case_id and await ctx.store.case_closed(ctx.case_id)
                return "released" if closed else "open"
            fresh = await ctx.store.get_journey(ctx.journey.journey_id)
            if fresh is None:
                return "open"
            if fresh.state is not JourneyState.ESCALATED:
                return "released"
            patient = ctx.patient_id or ctx.caller_patient_id
            if patient is None:
                return "open"
            active = await ctx.store.open_journey(ctx.hospital_id, patient)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not check the case after staff left: %r", exc)
            return "open"
        if active is None or active.journey_id != ctx.journey.journey_id:
            return "closed"
        return "open"
