"""A caller whose call stopped in the middle calls again (journey/unfinished.py)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from anshin_core.journey.states import Channel
from anshin_core.journey.states import JourneyState as S
from anshin_core.journey.unfinished import unfinished_call
from anshin_core.prompts.builder import build_system_prompt
from anshin_core.store import HistoryLine
from anshin_core.tools.common import now_ist
from fakes import FakeHospital, demo_store, make_ctx

HOSPITAL = "hsp_blr_demo"


async def store_with(state: S, minutes_ago: int, patient: str = "pat_lakshmi", by: str = "voice"):
    store = demo_store()
    snap = replace(await store.create_journey(HOSPITAL, patient, "hi"), state=state)
    store.journeys[snap.journey_id] = (patient, snap, True)
    at = now_ist() - timedelta(minutes=minutes_ago)
    store.history[snap.journey_id] = [HistoryLine(at, by, "agent", "10:30 or 11:00?", "call-1")]
    return store, snap.journey_id


async def find(store, *patients: str):
    return await unfinished_call(store, HOSPITAL, patients or ("pat_lakshmi",), now_ist())


@pytest.mark.parametrize("state", [S.COLLECT_DETAILS, S.OFFER_AND_BOOK])
async def test_a_call_that_stopped_before_the_booking_is_found(state):
    store, journey_id = await store_with(state, 3)
    found = await find(store)
    assert found.journey_id == journey_id and found.lang == "hi"


@pytest.mark.parametrize("state", [S.REMIND_RESCHEDULE, S.ESCALATED, S.FOLLOW_UP, S.VERIFY_CALLER])
async def test_a_finished_call_or_a_case_with_staff_is_not_unfinished(state):
    assert await find((await store_with(state, 3))[0]) is None


async def test_an_old_call_a_chat_and_a_new_patient_are_not():
    assert await find((await store_with(S.OFFER_AND_BOOK, 45))[0]) is None
    assert await find((await store_with(S.OFFER_AND_BOOK, 3, by="whatsapp"))[0]) is None
    assert await find(demo_store()) is None


async def test_a_son_who_was_booking_for_his_mother_is_found():
    store, journey_id = await store_with(S.OFFER_AND_BOOK, 3)
    assert (await find(store, "pat_ravi", "pat_lakshmi")).journey_id == journey_id


async def test_the_prompt_asks_only_for_the_date_of_birth():
    ctx = make_ctx(FakeHospital(), channel=Channel.VOICE, caller_known=True, calls_again=True)
    ctx.caller_verified = False
    prompt = await build_system_prompt(ctx)
    assert "Our last call stopped before we finished" in prompt
    assert "Do not ask if they are new" in prompt
    ctx.calls_again = False
    assert "Our last call stopped" not in await build_system_prompt(ctx)
