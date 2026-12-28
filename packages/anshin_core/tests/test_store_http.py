"""A2.2: HttpEngineStore <-> the api's /internal/engine endpoint, with InMemoryStore behind
a MockTransport using the same codec as the api router."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import httpx
import pytest
from anshin_core.identity.hashing import hash_identity
from anshin_core.identity.resolver import resolve_caller
from anshin_core.journey.states import JourneyState, Urgency
from anshin_core.store import IdentityRecord, OutboxRow
from anshin_core.store_http import (
    METHODS,
    HttpEngineStore,
    StoreUnavailable,
    decode_args,
    encode,
)
from fakes import LAKSHMI_PHONE, RAVI_PHONE, demo_store


def client_for(store) -> httpx.AsyncClient:
    async def handler(req: httpx.Request) -> httpx.Response:
        method = req.url.path.rsplit("/", 1)[1]
        if method not in METHODS:
            return httpx.Response(404)
        args = decode_args(method, json.loads(req.content))
        result = await getattr(store, method)(**args)
        return httpx.Response(200, json={"result": encode(result)})

    return httpx.AsyncClient(base_url="http://api", transport=httpx.MockTransport(handler))


async def test_round_trip_matches_in_memory_store():
    mem = demo_store()
    store = HttpEngineStore("http://api", client=client_for(mem))

    lakshmi = await store.patient("pat_lakshmi")
    assert lakshmi.first_name == "Lakshmi" and isinstance(lakshmi.dob, date)
    found = await store.find_patients("hsp_blr_demo", dob=lakshmi.dob)
    assert [p.id for p in found] == ["pat_lakshmi"]
    links = await store.family_links("pat_ravi")
    assert links[0].patient_id == "pat_lakshmi" and links[0].can_book

    snap = await store.create_journey("hsp_blr_demo", "pat_lakshmi", "kn")
    assert snap.state is JourneyState.VERIFY_CALLER and snap.lang == "kn"
    moved = snap.__class__(
        snap.journey_id, JourneyState.OFFER_AND_BOOK, Urgency.MEDIUM, snap.version + 1, lang="kn"
    )
    assert await store.save_journey(moved, snap.version) is True
    assert await store.save_journey(moved, snap.version) is False  # optimistic lock
    again = await store.open_journey("hsp_blr_demo", "pat_lakshmi")
    assert again.urgency is Urgency.MEDIUM and again.state is JourneyState.OFFER_AND_BOOK

    tid = await store.create_callback(
        "hsp_blr_demo", snap.journey_id, "call_1", "r", "d", datetime.now(UTC)
    )
    assert tid in mem.callbacks
    row = OutboxRow("hsp_blr_demo", snap.journey_id, "pat_ravi", "whatsapp", "t", "b", "k1")
    oid, created = await store.enqueue_outbox(row)
    assert created and (await store.enqueue_outbox(row)) == (oid, False)


async def test_api_down_raises_store_unavailable():
    def down(req):
        raise httpx.ConnectError("refused")

    client = httpx.AsyncClient(base_url="http://api", transport=httpx.MockTransport(down))
    with pytest.raises(StoreUnavailable):
        await HttpEngineStore("http://api", client=client).patient("pat_lakshmi")


async def test_journey_history_round_trip():
    from anshin_core.store import HistoryLine

    mem = demo_store()
    snap = mem.add_journey("pat_lakshmi")
    mem.history[snap.journey_id] = [HistoryLine(datetime.now(UTC), "voice", "caller", "hi")]
    store = HttpEngineStore("http://api", client=client_for(mem))
    [line] = await store.journey_history(snap.journey_id)
    assert line.text == "hi" and isinstance(line.ts, datetime)


async def test_search_docs_round_trip_and_not_ready():
    from anshin_core.rag.retrieve import DocsNotReady

    mem = demo_store()
    mem.docs = [("kn/opd_timings", "kn", "Opd", "Sunday emergency only")]
    store = HttpEngineStore("http://api", client=client_for(mem))
    [p] = await store.search_docs("hsp_blr_demo", "open on Sunday?", "kn")
    assert p.doc_id == "kn/opd_timings" and p.score >= 0.8

    def loading(req):
        return httpx.Response(503, json={"detail": "approved documents are loading"})

    client = httpx.AsyncClient(base_url="http://api", transport=httpx.MockTransport(loading))
    with pytest.raises(DocsNotReady):
        await HttpEngineStore("http://api", client=client).search_docs("h", "q", "kn")


async def test_link_identity_links_a_number_once():
    """B-06: a proven number is linked to the new patient; a taken one is left alone."""
    mem = demo_store()
    store = HttpEngineStore("http://api", client=client_for(mem))
    new = hash_identity("whatsapp", "+91 00000 00001")
    row = await store.link_identity("hsp_blr_demo", "whatsapp", new, "0001", "pat_asha")
    assert row.patient_id == "pat_asha" and isinstance(row.verified_at, datetime)
    assert await store.identity("hsp_blr_demo", "whatsapp", new) == row

    ravi = hash_identity("whatsapp", RAVI_PHONE)
    taken = await store.link_identity("hsp_blr_demo", "whatsapp", ravi, "2233", "pat_asha")
    assert taken.patient_id == "pat_ravi"


async def test_a_number_that_wrote_before_is_still_found_by_its_phone_record():
    """An unlinked WhatsApp row must not hide the patient who has this phone number."""
    mem = demo_store()
    wa = hash_identity("whatsapp", LAKSHMI_PHONE)
    mem.identities[("whatsapp", wa)] = IdentityRecord("ci_chat", None)
    caller = await resolve_caller(mem, "hsp_blr_demo", "whatsapp", LAKSHMI_PHONE)
    assert caller.known and caller.patient_id == "pat_lakshmi"

    mem.identities[("whatsapp", hash_identity("whatsapp", "+91 00000 00001"))] = IdentityRecord(
        "ci_new", None
    )
    caller = await resolve_caller(mem, "hsp_blr_demo", "whatsapp", "+91 00000 00001")
    assert not caller.known and caller.channel_identity_id == "ci_new"
