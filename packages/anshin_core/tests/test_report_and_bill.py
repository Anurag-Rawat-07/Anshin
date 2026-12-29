"""C-06: "is my report ready?" and "how much will it cost?", through guards and the engine."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey.machine import allowed_tools
from anshin_core.journey.states import JourneyState as S
from anshin_core.models import ToolProposal, Turn
from anshin_core.orchestrator import handle_turn
from anshin_core.prompts import load_holding_line
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.session import ConversationState
from anshin_core.tools.bill_estimate import SERVICE
from anshin_core.tools.registry import run_tool
from anshin_core.tools.report_status import SPEC
from fakes import (
    LAKSHMI_PHONE,
    RAVI_PHONE,
    FakeHospital,
    ScriptedLLM,
    call,
    demo_store,
    last_tool_result,
    make_ctx,
    say,
)

LANGS = ("en", "kn", "hi")


def report(test: str, status: str, day: str = "2026-12-27", **extra) -> dict:
    return {
        "resourceType": "DiagnosticReport",
        "id": test,
        "status": status,
        "code": {"text": test},
        "effectiveDateTime": f"{day}T09:00:00+05:30",
        **extra,
    }


async def caller(h: FakeHospital, phone: str, *, consent=False, verified=True, **kw):
    """Somebody on a number that is on record; the conversation is about Lakshmi."""
    store = demo_store()
    store.links = [replace(lk, reports_consent=consent) for lk in store.links]
    ctx = make_ctx(h, store, **{"lang": "en", **kw})
    apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", phone))
    if verified:
        ctx.caller_verified, ctx.patient_id = True, "pat_lakshmi"
        ctx.journey = replace(ctx.journey, state=S.COLLECT_DETAILS)
    return ctx


async def run(ctx, tool, **args):
    return await run_tool(ToolProposal(tool_call_id="t", tool=tool, args=args), ctx)


async def talk(ctx, llm, text: str) -> str:
    turn = Turn(journey_id=ctx.journey.journey_id, channel="whatsapp", index=1, text=text)
    out = [o async for o in handle_turn(ctx, turn, llm=llm)]
    return "".join(o.text for o in out if o.kind == "sentence")


# ---------------------------------------------------------------------------- reports


async def test_own_report_ready_or_not_and_never_what_it_says():
    h = FakeHospital()
    h.reports["pat_lakshmi"] = [
        report("Thyroid test", "registered", "2026-12-26"),
        report("Blood count", "final", conclusion="Severe anaemia", result=[{"display": "Hb 7"}]),
        report("X-ray", "entered-in-error"),
        report("Kidney test", "preliminary", "2026-12-25"),
    ]
    ctx = await caller(h, LAKSHMI_PHONE)
    res = await run(ctx, "report_status", patient_id="pat_lakshmi")
    assert res.ok, res.reason
    assert res.result["reports"] == [
        {"test": "Blood count", "status": "ready"},
        {"test": "Thyroid test", "status": "not ready"},
        {"test": "Kidney test", "status": "not ready"},
    ]
    assert "naemia" not in res.model_dump_json() and "Hb" not in res.model_dump_json()


async def test_own_report_when_there_is_none():
    ctx = await caller(FakeHospital(), LAKSHMI_PHONE)
    res = await run(ctx, "report_status", patient_id="pat_lakshmi")
    assert res.ok and res.result["reports"] == [] and "callback" in res.result["instruction"]


@pytest.mark.parametrize("lang", LANGS)
async def test_family_without_consent_hears_the_same_with_and_without_a_report(lang):
    heard = []
    for rows in ([], [report("Blood count", "final")]):
        h = FakeHospital()
        h.reports["pat_lakshmi"] = rows
        ctx = await caller(h, RAVI_PHONE, lang=lang)
        assert "pat_lakshmi" in ctx.can_book_for  # he may book, that is not enough
        llm = ScriptedLLM([[call("report_status", patient_id="pat_lakshmi")]])
        heard.append(await talk(ctx, llm, "Is my mother's report ready?"))
        assert h.report_requests == []  # refused before the hospital is asked
        assert "error" in last_tool_result(ctx.history, "report_status")
    assert heard[0] == heard[1] == load_holding_line("report_private", lang)


async def test_family_with_consent_is_told_also_in_a_later_message():
    h = FakeHospital()
    h.reports["pat_lakshmi"] = [report("Blood count", "final")]
    ctx = await caller(h, RAVI_PHONE, consent=True)
    later = make_ctx(h, ctx.store)
    ConversationState.model_validate_json(ConversationState.from_ctx(ctx).model_dump_json()).apply(
        later
    )
    assert later.reports_consent_for == {"pat_lakshmi"}
    res = await run(later, "report_status", patient_id="pat_lakshmi")
    assert res.ok and res.result["reports"][0]["status"] == "ready"


async def test_an_unverified_caller_is_asked_to_verify_first():
    h = FakeHospital()
    ctx = await caller(h, LAKSHMI_PHONE, verified=False)
    res = await run(ctx, "report_status", patient_id="pat_lakshmi")
    assert not res.ok and "not verified" in res.reason
    assert ctx.closing_line is None and h.report_requests == []


async def test_registering_somebody_drops_the_old_consent():
    h = FakeHospital()
    ctx = await caller(h, RAVI_PHONE, consent=True)
    ctx.journey = replace(ctx.journey, state=S.VERIFY_CALLER)
    await run(ctx, "register_patient", name="Meena Rao", dob="1990-02-01", relation="wife")
    ctx.caller_turns += 1
    await run(ctx, "register_patient", confirm=True)
    assert (await run(ctx, "register_patient", code=h.sms[-1]["body"].split()[-1])).ok
    assert ctx.reports_consent_for == frozenset()
    assert not (await run(ctx, "report_status", patient_id="pat_lakshmi")).ok


async def test_a_result_that_the_llm_makes_up_is_never_said():
    ctx = await caller(FakeHospital(), LAKSHMI_PHONE)
    said = await talk(ctx, ScriptedLLM([say("Your report is normal. ")]), "What does it say?")
    assert "normal" not in said and "A person from the hospital will call you" in said
    (ticket,) = ctx.store.callbacks.values()
    assert "report_result" in ticket["reason"]


# ----------------------------------------------------------------------------- prices


@pytest.mark.parametrize("lang", LANGS)
async def test_the_estimate_is_the_amount_from_billing_and_code_says_it(lang):
    ctx = make_ctx(FakeHospital(), lang=lang)  # an unknown caller: no verification needed
    said = await talk(ctx, ScriptedLLM([[call("bill_estimate", service="ECG")]]), "ECG price?")
    assert "350" in said and SERVICE["ECG"][lang] in said
    assert {"en": "estimate", "kn": "ಅಂದಾಜು", "hi": "अनुमानित"}[lang] in said
    assert last_tool_result(ctx.history, "bill_estimate") == {
        "service": "ECG",
        "amount_inr": 350,
        "estimate": True,
    }
    assert filter_sentence(said, lang=lang).allowed  # the voice agent filters it once more
    assert ctx.journey.state is S.VERIFY_CALLER  # a question does not move the journey


@pytest.mark.parametrize("down", [False, True])
async def test_a_service_without_a_price_opens_a_callback(down):
    h = FakeHospital()
    h.billing_down = down
    ctx = make_ctx(h, lang="en", caller_phone="+91 90000 11111")
    llm = ScriptedLLM([[call("bill_estimate", service="ECG" if down else "knee MRI")]])
    said = await talk(ctx, llm, "How much is it?")
    assert said == load_holding_line("price_callback", "en")
    (ticket,) = ctx.store.callbacks.values()
    assert ticket["reason"] == "price question"
    assert ("ECG" if down else "knee MRI") in ticket["details"]


async def test_the_llm_can_repeat_only_a_price_that_billing_gave():
    ctx = make_ctx(FakeHospital(), lang="en")
    said = await talk(ctx, ScriptedLLM([say("An ECG is an estimated 300 rupees. ")]), "ECG?")
    assert "300" not in said and len(ctx.store.callbacks) == 1
    await talk(ctx, ScriptedLLM([[call("bill_estimate", service="ECG")]]), "Are you sure?")
    said = await talk(ctx, ScriptedLLM([say("Yes, 350 rupees. Anything else?")]), "So 350?")
    assert said.strip() == "Yes, 350 rupees. This is an estimate. Anything else?"


# ----------------------------------------------------------------------------- states


def test_both_questions_are_allowed_everywhere_except_after_an_escalation():
    for state in S:
        tools = {SPEC.name, "bill_estimate"} & allowed_tools(state)
        assert len(tools) == (0 if state is S.ESCALATED else 2), state


@pytest.mark.parametrize("lang", LANGS)
def test_fixed_lines_exist_and_pass_the_filter(lang):
    for key in ("report_private", "price_callback"):
        assert filter_sentence(load_holding_line(key, lang), lang=lang).allowed
    for names in SERVICE.values():
        line = load_holding_line("bill_estimate", lang).format(service=names[lang], amount=800)
        assert filter_sentence(line, lang=lang, quoted=frozenset({800})).text == line


async def test_the_prompt_names_the_callers_own_id_only_when_it_differs():
    from anshin_core.prompts.builder import build_system_prompt

    prompt = await build_system_prompt(await caller(FakeHospital(), RAVI_PHONE))
    assert "own patient_id is `pat_ravi`" in prompt
    prompt = await build_system_prompt(await caller(FakeHospital(), LAKSHMI_PHONE))
    assert "own patient_id" not in prompt


def test_history_with_a_failed_estimate_has_no_price():
    from anshin_core.llm.base import LLMMessage
    from anshin_core.orchestrator import quoted_prices

    ctx = make_ctx(FakeHospital())
    ctx.history = [
        LLMMessage(role="tool", name="bill_estimate", content=json.dumps({"error": "no price"}))
    ]
    assert quoted_prices(ctx) == frozenset()
