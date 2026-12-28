"""Tool registry and the single entry point ``run_tool`` the orchestrator uses."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from ..config import get_settings
from ..journey.machine import allowed_tools
from ..llm.base import ToolSpec
from ..models import ToolProposal, ToolResult
from . import (
    bill_estimate,
    book_slot,
    check_slots,
    create_callback,
    escalate,
    hospital_info,
    lookup_patient,
    queue_status,
    register_patient,
    report_status,
    reschedule,
    send_confirmation,
    verify_caller,
)
from .common import ToolError
from .context import CallContext
from .guards import GuardResult, check_state

Handler = Callable[..., Awaitable[dict[str, Any]]]
Guard = Callable[..., Awaitable[GuardResult]]


@dataclass(frozen=True)
class ToolDef:
    spec: ToolSpec
    handler: Handler
    guard: Guard | None = None
    #: speak a holding line if this tool is slower than SLOW_TOOL_HOLDING_LINE_MS
    holding_line_key: str | None = None


def _def(mod: Any) -> ToolDef:
    return ToolDef(
        spec=mod.SPEC,
        handler=mod.handler,
        guard=getattr(mod, "guard", None),
        holding_line_key=getattr(mod, "HOLDING_LINE", None),
    )


TOOLS: dict[str, ToolDef] = {
    m.SPEC.name: _def(m)
    for m in (
        verify_caller,
        lookup_patient,
        register_patient,
        check_slots,
        book_slot,
        reschedule,
        send_confirmation,
        queue_status,
        report_status,
        bill_estimate,
        create_callback,
        escalate,
        hospital_info,
    )
}


def tool_specs(ctx: CallContext) -> list[ToolSpec]:
    """Only the tools the current state allows are shown to the LLM."""
    allowed = allowed_tools(ctx.journey.state)
    return [t.spec for name, t in TOOLS.items() if name in allowed]


async def run_tool(
    proposal: ToolProposal,
    ctx: CallContext,
    *,
    on_slow: Callable[[str], Awaitable[None]] | None = None,
) -> ToolResult:
    """Decide on and (maybe) execute one proposal. Never raises.

    1. unknown tool / state check -> denied with reason for the LLM
    2. tool-specific guard (e.g. guard_book_slot) -> denied, or duplicate result returned
    3. handler runs; if it takes longer than SLOW_TOOL_HOLDING_LINE_MS, ``on_slow`` is
       awaited once with the holding-line key ("Checking the doctor's timings")
    4. a successful result is stored under the idempotency key

    Handlers raise ``ToolError(reason)`` for refusals and failures; the reason goes back to
    the LLM as is. HTTP calls use the config timeouts (``FHIR_TIMEOUT_MS``); the booking
    failure counter and the callback fallback live in ``book_slot``.
    """
    t0 = time.perf_counter()

    def done(ok: bool, **kw: Any) -> ToolResult:
        ms = int((time.perf_counter() - t0) * 1000)
        return ToolResult(
            tool_call_id=proposal.tool_call_id, tool=proposal.tool, ok=ok, ms=ms, **kw
        )

    tool = TOOLS.get(proposal.tool)
    if tool is None:
        return done(False, reason=f"Unknown tool '{proposal.tool}'.")
    state = check_state(ctx, proposal.tool)
    if not state.ok:
        return done(False, reason=state.reason)

    idem_key: str | None = None
    if tool.guard is not None:
        try:
            g = await tool.guard(ctx, **proposal.args)
        except TypeError as exc:  # LLM sent wrong/missing args
            return done(False, reason=f"Bad arguments for {proposal.tool}: {exc}")
        except Exception as exc:  # noqa: BLE001 - e.g. the database is down: refuse
            return done(False, reason=f"{proposal.tool} cannot be checked right now ({exc}).")
        if not g.ok:
            return done(False, reason=g.reason)
        if g.duplicate_result is not None:
            return done(True, result={**g.duplicate_result, "duplicate": True})
        idem_key = g.idempotency_key

    try:  # the LLM may send arguments the handler does not take
        inspect.signature(tool.handler).bind(ctx, **proposal.args)
    except TypeError as exc:
        return done(False, reason=f"Bad arguments for {proposal.tool}: {exc}")

    slow_ms = get_settings().slow_tool_holding_line_ms
    task = asyncio.create_task(tool.handler(ctx, **proposal.args))
    held = False
    try:
        finished, _ = await asyncio.wait({task}, timeout=slow_ms / 1000)
        if not finished and on_slow is not None and tool.holding_line_key:
            held = True
            await on_slow(tool.holding_line_key)
        result = await task
    except ToolError as exc:
        return done(False, reason=exc.reason, holding_line_played=held)
    except NotImplementedError as exc:
        return done(False, reason=f"{proposal.tool} is not implemented yet ({exc}).")
    except Exception as exc:  # noqa: BLE001 - reason goes back to the LLM
        return done(False, reason=f"{proposal.tool} failed: {exc}", holding_line_played=held)

    if idem_key:
        await ctx.idempotency.put(idem_key, result)
    return done(True, result=result, holding_line_played=held)
