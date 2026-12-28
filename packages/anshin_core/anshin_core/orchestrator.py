"""The one engine behind every channel (voice, WhatsApp, patient app, dashboard).

``handle_turn`` is called by the voice pipeline (services/agent) *and* by text channels
(services/api whatsapp_sim). It streams reply sentences and events.

Per turn (rule 1 propose / rule 2 decide / rule 3 confirm):
  1. safety (text channels; voice runs it beside STT in the agent): keyword rules ->
     urgency never goes down. HIGH -> ESCALATED, nurse handoff, no LLM reply.
     While the journey is ESCALATED the LLM is never called: the caller hears fixed lines
     (handoff/waiting.py) until staff take over or resolve the case.
  2. messages: system prompt (rules + language + state + caller facts) + history.
  3. LLM streams. Voice: no first token in 1.2 s -> holding line, keep waiting; an error
     or no token by LLM_HARD_TIMEOUT_MS (6 s) -> one retry, then callback.
  4. tool proposals -> tools.run_tool (state + guards). Reasons go back to the LLM.
     Successful results -> journey.apply_tool_result (state advances, saved with
     optimistic locking). verify_caller and register_patient bind the patient's journey.
     A tool may set ``ctx.closing_line``: code says that line and the turn ends.
  5. every sentence -> safety.output_filter before it is spoken/sent.
  6. events (tool.*, journey.state_changed, urgency.changed, escalation.created) are
     yielded; the channel adapter publishes them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from functools import lru_cache
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from .config import Settings, get_settings, key_status
from .handoff.waiting import next_waiting_line
from .journey.machine import JourneySnapshot, apply_tool_result, raise_urgency, transition
from .journey.states import Actor, Channel, JourneyState, Urgency
from .keypad import keypad_accept_text, keypad_prompt, remember_offers, typed_code_text
from .llm import KeyNotSet, LLMError, LLMMessage, get_llm
from .llm.base import LLMChunk, LLMProvider
from .llm.scripted import ScriptedProvider
from .models import Event, SafetySignal, ToolProposal, ToolResult, Turn
from .prompts import load_holding_line
from .prompts.builder import build_system_prompt
from .resilience import chaos
from .resilience.fallbacks import on_llm_timeout
from .resilience.timeouts import StageTimeout, first_item_with_holding
from .safety import KeywordRules, UrgencyScorer
from .safety.classifier_client import classify_sentence
from .safety.output_filter import filter_sentence
from .tools import escalate as escalate_tool
from .tools import fhir
from .tools.common import ToolError
from .tools.context import CallContext
from .tools.create_callback import open_ticket
from .tools.registry import TOOLS, run_tool, tool_specs

log = logging.getLogger("anshin.orchestrator")

MAX_TOOL_ROUNDS = 5  # LLM -> tools -> LLM ... per caller turn
ABBREVIATIONS = {"dr", "mr", "mrs", "ms", "st", "no", "vs", "etc", "e.g", "i.e"}


class OrchestratorOutput(BaseModel):
    kind: Literal["sentence", "event", "stop_speaking", "holding_line"]
    text: str = ""
    voice_style: Literal["normal", "calm"] = "normal"
    event: Event | None = None


@lru_cache
def _rules() -> KeywordRules:
    return KeywordRules.load()


# --------------------------------------------------------------------------- helpers


def split_sentences(buffer: str) -> tuple[list[str], str]:
    """Complete sentences (with their trailing whitespace) and the unfinished rest.

    Ends at . ! ? । followed by whitespace, or at a newline. "Dr. Rao" and "10.30" are
    not sentence ends. A danda always ends a sentence (models often omit the space after
    it); a space is added so sentences never run together.
    """
    out, start, i = [], 0, 0
    while i < len(buffer):
        ch = buffer[i]
        end = None
        if ch == "\n":
            end = i + 1
        elif ch == "।" and i + 1 < len(buffer) and not buffer[i + 1].isspace():
            out.append(buffer[start : i + 1] + " ")
            start = i = i + 1
            continue
        elif ch in ".!?।" and i + 1 < len(buffer) and buffer[i + 1].isspace():
            word = buffer[start:i].split()[-1].lower() if buffer[start:i].split() else ""
            if not (ch == "." and (word in ABBREVIATIONS or len(word) == 1)):
                end = i + 1
        if end is not None:
            while end < len(buffer) and buffer[end] in " \t":
                end += 1
            if buffer[start:end].strip():
                out.append(buffer[start:end])
                start = end
            i = end
            continue
        i += 1
    return out, buffer[start:]


def _event(ctx: CallContext, type_: str, payload: dict[str, Any], actor: str = "system"):
    return OrchestratorOutput(
        kind="event",
        event=Event(
            type=type_,
            hospital_id=ctx.hospital_id,
            journey_id=ctx.journey.journey_id if ctx.journey_persisted else None,
            call_id=ctx.call_id,
            channel=ctx.channel,
            actor=actor,
            payload=payload,
        ),
    )


async def save_journey(ctx: CallContext) -> None:
    """Persist the snapshot (optimistic lock). On a conflict, reload: someone else (staff)
    changed the journey, and their version wins."""
    if ctx.store is None or not ctx.journey_persisted:
        return
    if await ctx.store.save_journey(ctx.journey, ctx.journey_db_version):
        ctx.journey_db_version = ctx.journey.version
        return
    log.warning("journey %s changed elsewhere; reloading", ctx.journey.journey_id)
    fresh = await ctx.store.get_journey(ctx.journey.journey_id)
    if fresh is not None:
        ctx.journey, ctx.journey_db_version = replace(fresh, lang=ctx.lang), fresh.version


async def refresh_journey(ctx: CallContext) -> None:
    """Reload a persisted journey at the start of a text turn (staff may have changed it).
    A caller who was never identified has no journey: when staff close their case, they start
    again as a new caller."""
    if ctx.store is None:
        return
    if not ctx.journey_persisted:
        with_staff = ctx.journey.state is JourneyState.ESCALATED and ctx.case_id
        if with_staff and await ctx.store.case_closed(ctx.case_id):
            ctx.journey, ctx.case_id = (
                JourneySnapshot(ctx.journey.journey_id, lang=ctx.lang),
                None,
            )
        return
    fresh = await ctx.store.get_journey(ctx.journey.journey_id)
    if fresh is not None:
        ctx.journey, ctx.journey_db_version = replace(fresh, lang=ctx.lang), fresh.version


async def bind_journey(ctx: CallContext, patient_id: str) -> None:
    """After verification: continue the patient's open journey, or start one. Nothing
    is asked twice across channels because every channel lands on the same journey."""
    if ctx.store is None or ctx.journey_persisted:
        return
    snap = await ctx.store.open_journey(ctx.hospital_id, patient_id)
    if snap is None:
        snap = await ctx.store.create_journey(ctx.hospital_id, patient_id, ctx.lang)
    provisional = ctx.journey
    ctx.journey, ctx.journey_persisted = replace(snap, lang=ctx.lang), True
    ctx.journey_db_version = snap.version
    if provisional.urgency.rank > ctx.journey.urgency.rank:  # urgency never goes down
        ctx.journey, _ = raise_urgency(ctx.journey, provisional.urgency, reason="this call")
    await save_journey(ctx)


def _assistant_message(text: str, calls: list[LLMChunk]) -> LLMMessage:
    tool_calls = [
        {
            "id": c.tool_call_id,
            "type": "function",
            "function": {
                "name": c.tool_name,
                "arguments": json.dumps(c.tool_args or {}, ensure_ascii=False),
            },
            **(c.extra or {}),
        }
        for c in calls
    ]
    return LLMMessage(role="assistant", content=text, tool_calls=tool_calls or None)


def _tool_message(result: ToolResult) -> LLMMessage:
    body = result.result if result.ok else {"error": result.reason}
    return LLMMessage(
        role="tool",
        tool_call_id=result.tool_call_id,
        name=result.tool,
        content=json.dumps(body, ensure_ascii=False, default=str),
    )


# ---------------------------------------------------------------------------- safety


async def safety_signals(ctx: CallContext, text: str) -> tuple[list[SafetySignal], bool]:
    """Keyword rules (always) + the safety classifier (if it answers in time).

    Returns the signals and whether the classifier was available; when it is not, the
    scorer uses keyword rules alone with a lower bar (MEDIUM keyword -> HIGH)."""
    signals = list(_rules().match(text))
    down = ctx.redis is not None and await chaos.is_failing(
        ctx.redis, chaos.FailureFlag.SAFETY_CLASSIFIER
    )
    classify = ctx.classify or classify_sentence
    result = await classify(text, ctx.lang, chaos_down=down)
    if result.available and result.urgency and result.urgency is not Urgency.LOW:
        urgency, score = result.urgency, result.score or 0.0
        detail = f"classifier {score:.2f}"
        if urgency is Urgency.HIGH and score < get_settings().safety_high_min_score:
            # The head leans to HIGH for recall; an unsure HIGH (often garbled speech)
            # gets the MEDIUM response (calm voice, offer a person), not a nurse handoff.
            urgency, detail = Urgency.MEDIUM, f"classifier unsure, HIGH {score:.2f}"
        signals.append(
            SafetySignal(source="classifier", urgency=urgency, detail=detail, lang=ctx.lang)
        )
    return signals, result.available


async def apply_safety(
    ctx: CallContext, signals: list[SafetySignal], *, classifier_available: bool = True
) -> AsyncIterator[OrchestratorOutput]:
    """Code decides, for every channel: urgency only rises (journey urgency); HIGH ->
    stop speaking, ESCALATED (bookings paused), duty-nurse escalation with a summary, and
    the nurse line; a request for a person -> front-desk handoff. No LLM involved."""
    if not signals:
        return
    decision = UrgencyScorer(initial=ctx.journey.urgency).score(
        signals, classifier_available=classifier_available
    )
    top = decision.urgency
    reason = ", ".join(sorted({s.detail for s in decision.signals if s.urgency is top}))
    escalated = ctx.journey.state is JourneyState.ESCALATED
    with_nurse = escalated and ctx.journey.urgency is Urgency.HIGH
    if top.rank > ctx.journey.urgency.rank:
        ctx.journey, changes = raise_urgency(ctx.journey, top, reason=reason or top.value)
        await save_journey(ctx)
        for type_, payload in changes:
            if type_ == "urgency.changed":
                payload = payload | {
                    "signals": [sig.model_dump() for sig in decision.signals],
                    "rules_only": decision.rules_only,
                }
            yield _event(ctx, type_, payload)
    if decision.action == "stop_and_transfer_nurse":
        if with_nurse:
            return  # already with the nurse: no second escalation
        # A case that was only waiting for the front desk still goes to the nurse.
        yield OrchestratorOutput(kind="stop_speaking")
        async for out in _handoff(ctx, "duty_nurse", reason or "urgency HIGH", "nurse_transfer"):
            yield out
    elif decision.action == "transfer_front_desk":
        if escalated:
            return  # a person is already on the way
        yield OrchestratorOutput(kind="stop_speaking")
        async for out in _handoff(ctx, "front_desk", "caller asked for a person", "front_desk"):
            yield out


async def _handoff(
    ctx: CallContext, target: str, reason: str, line_key: str
) -> AsyncIterator[OrchestratorOutput]:
    """Say the handoff line first (the caller hears it at once), then escalate."""
    line = load_holding_line(line_key, ctx.lang)
    ctx.history.append(LLMMessage(role="assistant", content=line))
    yield OrchestratorOutput(kind="sentence", text=line, voice_style="calm")
    if not ctx.journey_persisted and ctx.caller_patient_id and ctx.store is not None:
        # Safety first: a known number that has not verified yet still gets an
        # escalation staff can see, on the caller's own journey; staff confirm who it is.
        with contextlib.suppress(Exception):
            await bind_journey(ctx, ctx.caller_patient_id)
            reason = f"{reason} (caller not verified yet)"
    try:  # code decides: the handoff does not wait for the LLM to propose it
        res = await escalate_tool.handler(ctx, target=target, reason=reason)
        if res.get("escalation_id"):
            yield _escalation_event(ctx, res)
    except ToolError as exc:
        log.warning("%s handoff: %s", target, exc.reason)


def _escalation_event(ctx: CallContext, res: dict[str, Any]) -> OrchestratorOutput:
    s = res.get("summary") or {}
    text = f"{s.get('patient_label', '')}. {s.get('reason', '')}. {s.get('what_was_happening', '')}"
    return _event(
        ctx,
        "escalation.created",
        {
            "escalation_id": res["escalation_id"],
            "urgency": ctx.journey.urgency.value,
            "target": res["target"],
            "summary": text.strip(" ."),
        },
    )


# ------------------------------------------------------------------------------ LLM


async def _stream_with_fallback(
    ctx: CallContext,
    llm: LLMProvider,
    messages: list[LLMMessage],
    s: Settings,
    out: asyncio.Queue,
) -> None:
    """Stream one LLM round into ``out``: text chunks, ``("holding", line)``, and finally
    ``("done", calls)``. ``calls`` is None if the LLM failed twice (a callback was opened
    and the caller is told, unless a visit was just booked: ``_say_the_booking``). Unexpected
    errors arrive as ``("error", exc)``."""
    try:
        await out.put(("done", await _one_round(ctx, llm, messages, s, out)))
    except Exception as exc:  # noqa: BLE001 - re-raised by the consumer
        await out.put(("error", exc))


async def _one_round(
    ctx: CallContext,
    llm: LLMProvider,
    messages: list[LLMMessage],
    s: Settings,
    out: asyncio.Queue,
) -> list[LLMChunk] | None:
    async def holding() -> None:
        # At most once per caller turn (a turn with tools has several LLM rounds).
        if not ctx.turn_holding_said:
            ctx.turn_holding_said = True
            await out.put(("holding", load_holding_line("one_moment", ctx.lang)))

    for attempt in (0, 1):
        calls: list[LLMChunk] = []
        got_any = False
        try:
            if ctx.redis is not None and await chaos.is_failing(ctx.redis, chaos.FailureFlag.LLM):
                stream = _silent_llm(s.llm_hard_timeout_ms)  # /dev toggle: no first token
            else:
                stream = llm.stream(messages, tool_specs(ctx))
            if ctx.channel is Channel.VOICE:
                # A slow first token only triggers the holding line; the request goes on.
                stream = first_item_with_holding(
                    stream,
                    s.llm_first_token_timeout_ms,
                    s.llm_hard_timeout_ms,
                    holding,
                    "llm_first_token",
                )
            async for chunk in stream:
                got_any = True
                if chunk.kind == "text":
                    await out.put(chunk.text)
                elif chunk.kind == "tool_call":
                    calls.append(chunk)
            return calls
        except (StageTimeout, LLMError) as exc:
            log.warning("LLM attempt %d failed: %s", attempt + 1, exc)
            if got_any:  # partial reply already went out; do not repeat it
                return calls
            if on_llm_timeout(retries_done=attempt).value == "holding_line_and_retry":
                await holding()
                continue
    if ctx.turn_booking:
        return None
    try:
        await open_ticket(ctx, "LLM unavailable", "No reply from the language model twice.", 60)
    except ToolError as exc:
        log.warning("callback after LLM failure: %s", exc.reason)
    # a real reply, not a holding line: text channels drop holding lines
    await out.put(("say", load_holding_line("front_desk_callback", ctx.lang)))
    return None


async def _silent_llm(hard_ms: int) -> AsyncIterator[LLMChunk]:
    """The ``llm`` chaos flag: a model that sends nothing until the hard limit."""
    await asyncio.sleep(hard_ms / 1000)
    raise LLMError("chaos: the LLM sent no first token")
    yield  # pragma: no cover - makes this an async generator


async def _keypad_turn(ctx: CallContext, digit: str, reply: list[str]) -> str | None:
    """Keys the caller pressed. A typed code (several digits) becomes the caller's turn for the
    LLM. After the keypad prompt (STT failed), 1 accepts the offered slot and also becomes the
    caller's turn; 2 moves to the next offered slot, and after the last one a callback is
    opened. Code answers those in ``reply``."""
    if len(digit) > 1:
        ctx.keypad_open = False
        return typed_code_text(digit)
    if digit == "1" and (accept := keypad_accept_text(ctx)) is not None:
        ctx.keypad_open = False
        return accept
    if digit == "2" and ctx.offered:
        ctx.offer_index += 1
        if ctx.offer_index < len(ctx.offered):
            reply.append(keypad_prompt(ctx))
            return None
        ctx.keypad_open = False
        try:
            await open_ticket(
                ctx, "caller could not be heard", "No offered slot suited (keypad).", 60
            )
        except ToolError as exc:
            log.warning("keypad callback: %s", exc.reason)
        reply.append(load_holding_line("front_desk_callback", ctx.lang))
        return None
    reply.append(keypad_prompt(ctx))  # any other key: say the choices again
    return None


async def _run_tool_with_holding(
    ctx: CallContext, proposal: ToolProposal, s: Settings
) -> AsyncIterator[OrchestratorOutput | ToolResult]:
    tool = TOOLS.get(proposal.tool)
    task = asyncio.create_task(run_tool(proposal, ctx))
    done, _ = await asyncio.wait({task}, timeout=s.slow_tool_holding_line_ms / 1000)
    held = False
    if not done and tool is not None and tool.holding_line_key:
        held = True
        yield OrchestratorOutput(
            kind="holding_line", text=load_holding_line(tool.holding_line_key, ctx.lang)
        )
    result = await task
    if held:
        result = result.model_copy(update={"holding_line_played": True})
    yield result


async def _reopen_booking(ctx: CallContext, patient_id: str) -> dict[str, Any] | None:
    """A visit that was cancelled or is over leaves the journey at REMIND_RESCHEDULE with
    nothing to move. The patient may then book again. If the scheduling system does not
    answer, nothing changes."""
    if ctx.journey.state is not JourneyState.REMIND_RESCHEDULE:
        return None
    try:
        if await fhir.upcoming_appointments(ctx, patient_id):
            return None
    except (ToolError, httpx.HTTPError):
        return None
    ctx.journey, changed = transition(
        ctx.journey, JourneyState.OFFER_AND_BOOK, reason="no visit is booked any more"
    )
    return changed


async def _after_tool(
    ctx: CallContext, proposal: ToolProposal, result: ToolResult
) -> AsyncIterator[OrchestratorOutput]:
    if not result.ok:
        return
    if proposal.tool in ("verify_caller", "register_patient") and result.result:
        await bind_journey(ctx, result.result["patient_id"])
        if reopened := await _reopen_booking(ctx, result.result["patient_id"]):
            await save_journey(ctx)
            yield _event(ctx, "journey.state_changed", reopened)
    if proposal.tool == "check_slots":
        remember_offers(ctx, result.result)
    if proposal.tool in ("book_slot", "reschedule") and result.result:
        ctx.turn_booking = dict(result.result)
    if proposal.tool == "send_confirmation" and ctx.turn_booking:
        ctx.turn_booking["sent"] = True
    if proposal.tool == "escalate" and (result.result or {}).get("target") == "duty_nurse":
        # The nurse is called for something clinical: urgency HIGH, which also escalates.
        why = f"Anshin called the nurse: {proposal.args.get('reason') or 'clinical'}"
        ctx.journey, changes = raise_urgency(ctx.journey, Urgency.HIGH, reason=why[:200])
        await save_journey(ctx)
        for type_, payload in changes:
            yield _event(ctx, type_, payload)
    ctx.journey, changed = apply_tool_result(ctx.journey, proposal.tool, True)
    if changed:
        await save_journey(ctx)
        yield _event(ctx, "journey.state_changed", changed)
    if proposal.tool == "escalate" and result.result and result.result.get("escalation_id"):
        yield _escalation_event(ctx, result.result)


async def _say_the_booking(ctx: CallContext) -> AsyncIterator[OrchestratorOutput]:
    """The LLM failed right after a visit was booked or moved. The visit is real, so code sends
    the confirmation and says it, from what the booking system returned. "We will call you
    back" would leave the caller without knowing that they have an appointment."""
    visit = ctx.turn_booking or {}
    if not visit.get("sent"):
        args = {"template": "booking_confirmed", "appointment_id": visit["appointment_id"]}
        proposal = ToolProposal(
            tool_call_id=f"code_{visit['appointment_id']}", tool="send_confirmation", args=args
        )
        yield _event(ctx, "tool.proposed", proposal.model_dump())
        result = await run_tool(proposal, ctx)
        yield _event(ctx, "tool.result", result.model_dump())
        async for out in _after_tool(ctx, proposal, result):
            yield out
    text = load_holding_line("visit_booked", ctx.lang).format(
        when=visit["label"], doctor=visit["doctor"]
    )
    if visit.get("sent"):
        text += " " + load_holding_line("visit_sent", ctx.lang)
    ctx.history.append(LLMMessage(role="assistant", content=text))
    yield OrchestratorOutput(kind="sentence", text=text)


def masked_args(args: dict[str, Any]) -> dict[str, Any]:
    """Tool arguments for the event: it is stored, and staff see it live, so a name, a date
    of birth, a one-time code or a phone number is masked. The tool gets the real values."""
    out = dict(args)
    for key in out.keys() & {"name", "dob", "value", "code", "phone", "abha_number"}:
        text = str(out[key] or "")
        if key == "name":
            out[key] = " ".join(f"{w[0]}••••" for w in text.split())
        elif text:
            out[key] = "••••" + (text[-4:] if key in ("phone", "abha_number") else "")
    return out


async def _converse(
    ctx: CallContext, llm: LLMProvider, s: Settings
) -> AsyncIterator[OrchestratorOutput]:
    for _ in range(MAX_TOOL_ROUNDS):
        system = await build_system_prompt(ctx)
        messages = [LLMMessage(role="system", content=system), *ctx.history]
        queue: asyncio.Queue = asyncio.Queue()
        producer = asyncio.create_task(_stream_with_fallback(ctx, llm, messages, s, queue))
        text, buffer = "", ""
        quoted = quoted_prices(ctx)
        calls: list[LLMChunk] | None = []
        while True:
            item = await queue.get()
            if isinstance(item, tuple):
                tag, value = item
                if tag == "holding":
                    yield OrchestratorOutput(kind="holding_line", text=value)
                    continue
                if tag == "say":
                    yield OrchestratorOutput(kind="sentence", text=value)
                    ctx.history.append(LLMMessage(role="assistant", content=value))
                    continue
                if tag == "error":
                    raise value
                calls = value  # "done"
                break
            buffer += item
            text += item
            sentences, buffer = split_sentences(buffer)
            for sentence in sentences:
                filtered = filter_sentence(sentence.strip(), lang=ctx.lang, quoted=quoted)
                if not filtered.allowed:
                    producer.cancel()
                    yield OrchestratorOutput(kind="sentence", text=filtered.text)
                    ctx.history.append(LLMMessage(role="assistant", content=filtered.text))
                    await _blocked_ticket(ctx, filtered.reason)
                    return
                if _is_one_moment(ctx, sentence):
                    if ctx.turn_holding_said:  # already said this turn: don't repeat it
                        continue
                    ctx.turn_holding_said = True
                if filtered.text != sentence.strip():  # the filter added "this is an estimate"
                    sentence = filtered.text + " "
                yield OrchestratorOutput(kind="sentence", text=sentence)
        await producer
        if buffer.strip():
            filtered = filter_sentence(buffer.strip(), lang=ctx.lang, quoted=quoted)
            # trailing space: the next round's text must not run into this sentence
            yield OrchestratorOutput(kind="sentence", text=filtered.text + " ")
            if not filtered.allowed:
                ctx.history.append(LLMMessage(role="assistant", content=filtered.text))
                await _blocked_ticket(ctx, filtered.reason)
                return
        if calls is None:  # LLM failed twice: callback opened, caller told
            if ctx.turn_booking:
                async for out in _say_the_booking(ctx):
                    yield out
            return
        ctx.history.append(_assistant_message(text, calls))
        if not calls:
            return
        handoff_line: str | None = None
        for c in calls:
            proposal = ToolProposal(
                tool_call_id=c.tool_call_id or "", tool=c.tool_name or "", args=c.tool_args or {}
            )
            shown = proposal.model_dump() | {"args": masked_args(proposal.args)}
            yield _event(ctx, "tool.proposed", shown, actor="agent")
            result: ToolResult | None = None
            async for item in _run_tool_with_holding(ctx, proposal, s):
                if isinstance(item, ToolResult):
                    result = item
                else:
                    yield item
            assert result is not None
            yield _event(ctx, "tool.result", result.model_dump())
            ctx.history.append(_tool_message(result))
            async for out in _after_tool(ctx, proposal, result):
                yield out
            if proposal.tool == "escalate" and result.ok:
                nurse = proposal.args.get("target") == "duty_nurse"
                handoff_line = "nurse_transfer" if nurse else "front_desk"
        if ctx.journey.state is JourneyState.ESCALATED:
            # The LLM is silent from here on: code says the line and the turn ends.
            yield _escalated_reply(ctx, handoff_line)
            return
        if ctx.closing_line:
            ctx.history.append(LLMMessage(role="assistant", content=ctx.closing_line))
            yield OrchestratorOutput(kind="sentence", text=ctx.closing_line)
            return
    log.warning("turn hit %d tool rounds", MAX_TOOL_ROUNDS)


def _escalated_reply(ctx: CallContext, handoff_line: str | None = None) -> OrchestratorOutput:
    """What an escalated caller hears: the handoff line when it has just happened, then the
    fixed waiting lines. Never the LLM."""
    if handoff_line:
        text = load_holding_line(handoff_line, ctx.lang)
        ctx.history.append(LLMMessage(role="assistant", content=text))
    else:
        text = next_waiting_line(ctx)
    return OrchestratorOutput(kind="sentence", text=text, voice_style="calm")


def quoted_prices(ctx: CallContext) -> frozenset[int]:
    """Amounts that billing gave in this conversation: the only ones the LLM may repeat."""
    amounts = set()
    for m in ctx.history:
        if m.role == "tool" and m.name == "bill_estimate":
            amount = json.loads(m.content or "{}").get("amount_inr")
            if amount is not None:
                amounts.add(int(amount))
    return frozenset(amounts)


def _is_one_moment(ctx: CallContext, sentence: str) -> bool:
    """The model sometimes writes the holding line itself before a tool call."""
    norm = sentence.strip().rstrip(".।!").strip().lower()
    return norm == load_holding_line("one_moment", ctx.lang).rstrip(".।!").strip().lower()


async def _blocked_ticket(ctx: CallContext, reason: str | None) -> None:
    try:
        await open_ticket(ctx, f"reply blocked by output filter ({reason})", "", 60)
    except ToolError:
        pass


# ------------------------------------------------------------------------- entry point


async def handle_turn(
    ctx: CallContext,
    turn: Turn,
    *,
    settings: Settings | None = None,
    llm: LLMProvider | None = None,
    run_safety: bool = True,
) -> AsyncIterator[OrchestratorOutput]:
    """Process one caller turn and stream what to say.

    With no LLM key the demo script answers (``DEMO_SCRIPT``, default on); with it off,
    a single clear "Key not set" sentence instead of raising (safety still runs).
    """
    s = settings or get_settings()
    ctx.turn_sources = []
    ctx.turn_holding_said = False
    ctx.closing_line = ctx.turn_booking = None
    ctx.caller_turns += 1
    text = turn.text
    if turn.keypad and ctx.journey.state is JourneyState.ESCALATED:
        ctx.keypad_open = False  # no slot can be taken now
        yield _escalated_reply(ctx)
        return
    if turn.keypad:
        reply: list[str] = []
        accepted = await _keypad_turn(ctx, turn.keypad, reply)
        if accepted is None:  # code answered the key itself
            for line in reply:
                ctx.history.append(LLMMessage(role="assistant", content=line))
                yield OrchestratorOutput(kind="sentence", text=line)
            return
        text, run_safety = accepted, False  # a key has no words to check
    ctx.history.append(LLMMessage(role="user", content=text))
    if run_safety:
        handed_off = False
        signals, available = await safety_signals(ctx, text)
        async for out in apply_safety(ctx, signals, classifier_available=available):
            handed_off = handed_off or out.kind == "stop_speaking"
            yield out
        if handed_off:
            return
    if ctx.journey.state is JourneyState.ESCALATED:
        # Not inside the safety step: the voice agent runs that itself (run_safety=False).
        yield _escalated_reply(ctx)
        return
    provider = llm or get_llm(s)
    if (isinstance(provider, KeyNotSet) or not provider) and s.demo_script:
        # No key: the demo script answers instead. It only proposes, like a model, so
        # the guards, tools and filters below run exactly as they do with a real LLM.
        provider = ScriptedProvider(ctx)
    if isinstance(provider, KeyNotSet) or not provider:
        status = key_status(s)["LLM"]
        yield OrchestratorOutput(
            kind="sentence",
            text=f"Key not set: {', '.join(status.env)}. Anshin can't reply yet.",
        )
        return
    try:
        async for out in _converse(ctx, provider, s):
            yield out
    finally:
        if llm is None:
            await provider.aclose()


__all__ = [
    "Actor",
    "OrchestratorOutput",
    "apply_safety",
    "safety_signals",
    "bind_journey",
    "handle_turn",
    "refresh_journey",
    "save_journey",
    "split_sentences",
]
