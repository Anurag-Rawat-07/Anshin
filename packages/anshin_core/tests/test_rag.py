"""A3.4: output filter (en/kn/hi), RAG passage choice and the hospital_info tool."""

from __future__ import annotations

import pytest
from anshin_core.journey.states import JourneyState
from anshin_core.models import ToolProposal
from anshin_core.rag.retrieve import Passage, pick
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.tools.registry import run_tool
from fakes import FakeHospital, demo_store, make_ctx

BLOCK = [
    ("Take 500 mg paracetamol twice a day.", "dose"),
    ("Give her two tablets after food.", "dose"),
    ("ಅಮ್ಮನಿಗೆ ಎರಡು ಮಾತ್ರೆ ಕೊಡಿ.", "dose"),
    ("೫೦೦ ಮಿ.ಗ್ರಾಂ ತೆಗೆದುಕೊಳ್ಳಿ", "dose"),
    ("रोज़ दो गोली लीजिए।", "dose"),
    ("ಅವರಿಗೆ ಹೃದಯಾಘಾತ ಇರಬಹುದು.", "diagnosis"),
    ("आपको डायबिटीज़ हो सकती है।", "diagnosis"),
    ("It sounds like a migraine.", "diagnosis"),
    ("You may have a viral infection.", "diagnosis"),
    ("She might have high blood pressure.", "diagnosis"),
]
ALLOW = [
    "Your appointment is at 10:30 tomorrow.",
    "You have an appointment tomorrow.",
    "Bring 2 photo IDs.",
    "Come 20 minutes early.",
    "Token 14, 5 ahead.",
    "That sounds like a good plan.",
    "ನಾಳೆ ಬೆಳಿಗ್ಗೆ 10:30ಕ್ಕೆ ಡಾಕ್ಟರ್ ಸಿಗುತ್ತಾರೆ.",
    "ಸ್ಲಾಟ್ ಸಿಗಬಹುದು, ನೋಡುತ್ತೇನೆ.",
    "कल सुबह 11 बजे डॉक्टर मिलेंगे।",
]


@pytest.mark.parametrize("text,reason", BLOCK)
def test_filter_blocks_doses_and_diagnoses(text, reason):
    r = filter_sentence(text, lang="kn")
    assert not r.allowed and r.reason == reason and r.open_ticket
    assert "ಆಸ್ಪತ್ರೆಯಿಂದ" in r.text  # the safe fallback, in the caller's language


@pytest.mark.parametrize("text", ALLOW)
def test_filter_allows_receptionist_talk(text):
    assert filter_sentence(text).allowed


def test_pick_prefers_the_callers_language_and_drops_weak_matches():
    ps = [
        Passage(doc_id="en/opd_timings", lang="en", title="Opd Timings", text="en", score=0.86),
        Passage(doc_id="kn/opd_timings", lang="kn", title="Opd Timings", text="kn", score=0.83),
        Passage(doc_id="en/visiting", lang="en", title="Visiting", text="v", score=0.70),
    ]
    (best,) = pick(ps, "kn", 2, 0.8)
    assert best.doc_id == "kn/opd_timings"
    assert pick(ps, "hi", 2, 0.8)[0].doc_id == "en/opd_timings"


def _ask(question: str) -> ToolProposal:
    return ToolProposal(tool_call_id="t", tool="hospital_info", args={"question": question})


def _info_ctx():
    store = demo_store()
    store.docs = [
        (
            "en/opd_timings",
            "en",
            "Opd Timings",
            "OPD is open Monday to Saturday. Sunday: emergency only.",
        ),
    ]
    ctx = make_ctx(FakeHospital(), store, lang="en")
    ctx.journey = ctx.journey.__class__("j1", JourneyState.VERIFY_CALLER)
    return ctx, store


async def test_hospital_info_returns_sources():
    ctx, _ = _info_ctx()
    r = await run_tool(_ask("Is the hospital open on Sunday?"), ctx)
    assert r.ok and r.result["passages"][0]["source"] == "en/opd_timings"
    assert ctx.turn_sources == ["en/opd_timings"]


async def test_hospital_info_without_source_opens_a_ticket():
    ctx, store = _info_ctx()
    r = await run_tool(_ask("What are the parking charges?"), ctx)
    assert not r.ok and "don't know" in r.reason
    (ticket,) = store.callbacks.values()
    assert ticket["reason"] == "question without an approved source"
    assert "parking" in ticket["details"]
