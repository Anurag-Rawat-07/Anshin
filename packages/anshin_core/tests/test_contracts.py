"""Drift checks between docs/CONTRACTS.md, models.py and apps/web/lib/types.ts (B0.1)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from anshin_core.journey.states import Actor, Channel, JourneyState, Urgency
from anshin_core.models import DATA_TOPICS, EVENT_TYPES, PAYLOADS


def _repo() -> Path | None:
    candidates = [Path(__file__).resolve().parents[3]]
    if os.getenv("DATA_DIR"):  # `make test` mounts the repo read-only at DATA_DIR/..
        candidates.insert(0, Path(os.environ["DATA_DIR"]).parent)
    return next((c for c in candidates if (c / "docs" / "CONTRACTS.md").exists()), None)


REPO = _repo()
pytestmark = pytest.mark.skipif(REPO is None, reason="repo docs not available")


def _contracts() -> str:
    return (REPO / "docs" / "CONTRACTS.md").read_text(encoding="utf-8")


def _types_ts() -> str:
    return (REPO / "apps" / "web" / "lib" / "types.ts").read_text(encoding="utf-8")


def _contract_event_rows() -> dict[str, dict]:
    rows = {}
    for m in re.finditer(r"^\| `([a-z_]+\.[a-z_]+)` \| `(\{.*?\})`", _contracts(), re.M):
        rows[m.group(1)] = json.loads(m.group(2))
    return rows


def _ts_union(name: str) -> set[str]:
    m = re.search(rf"export type {name} =([^;]+);", _types_ts())
    assert m, f"type {name} not found in types.ts"
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def test_every_event_type_has_a_payload_model() -> None:
    assert set(PAYLOADS) == set(EVENT_TYPES)


def test_contract_event_table_matches_models() -> None:
    rows = _contract_event_rows()
    assert set(rows) == set(EVENT_TYPES)
    for type_, example in rows.items():
        PAYLOADS[type_].model_validate(example)  # the documented example is valid


def test_types_ts_matches_models() -> None:
    assert _ts_union("EventType") == set(EVENT_TYPES)
    assert _ts_union("JourneyState") == {s.value for s in JourneyState}
    assert _ts_union("Urgency") == {u.value for u in Urgency}
    assert _ts_union("Channel") == {c.value for c in Channel}
    assert _ts_union("Actor") == {a.value for a in Actor}
    block = re.search(r"export interface EventPayloads \{(.*?)\n\}", _types_ts(), re.S)
    assert block, "EventPayloads not found in types.ts"
    assert set(re.findall(r'^  "([a-z_.]+)":', block.group(1), re.M)) == set(EVENT_TYPES)


def test_payload_fields_match_types_ts() -> None:
    block = re.search(r"export interface EventPayloads \{(.*?)\n\}", _types_ts(), re.S).group(1)
    for type_, model in PAYLOADS.items():
        if type_ == "stage.timing":
            continue  # aliased to the StageTimings interface
        m = re.search(rf'"{re.escape(type_)}": \{{(.*?)\}};', block, re.S)
        assert m, f"{type_} payload not found in types.ts"
        ts_fields = set(re.findall(r"(\w+)\??:", m.group(1)))
        py_fields = {f.alias or name for name, f in model.model_fields.items()}
        assert ts_fields == py_fields, type_


def test_data_topics_documented_and_mirrored() -> None:
    text, ts = _contracts(), _types_ts()
    for topic, model in DATA_TOPICS.items():
        assert f"**`{topic}`**" in text
        iface = {
            "dtmf": "DtmfMessage",
            "captions": "CaptionMessage",
            "agent_status": "AgentStatusMessage",
            "handoff": "HandoffMessage",
        }[topic]
        m = re.search(rf"export interface {iface} \{{(.*?)\n\}}", ts, re.S)
        assert m, iface
        assert set(re.findall(r"^  (\w+)\??:", m.group(1), re.M)) == set(model.model_fields)
