"""The WhatsApp webhook and call events, against a fake LiveKit. No real call is made here.

cd services/api && python -m pytest tests     (needs fakeredis and pytest-asyncio)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time

import fakeredis
import httpx
import pytest
import pytest_asyncio
from anshin_core.identity.hashing import hash_identity
from app import handoff_cases, whatsapp_cloud
from app import whatsapp_calls as wa
from app.routers import whatsapp_webhook as hook
from fastapi import FastAPI
from livekit import api as lk

pytestmark = pytest.mark.asyncio
NUMBER = "919800000001"  # made up
CALL_ID = "wacid." + NUMBER
TOKEN = "test-token"
URL = "/webhooks/whatsapp"


class FakeLiveKit:
    def __init__(self) -> None:
        self.connector = self
        self.accepted: list = []
        self.ended: list = []
        self.errors: list[Exception] = []
        self.asked = 0
        self.during_accept = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a): ...

    def _maybe_fail(self):
        if self.errors:
            raise self.errors.pop(0)

    async def accept_whatsapp_call(self, request, *, timeout=None):
        assert timeout
        self.asked += 1
        await asyncio.sleep(0)
        if self.during_accept:
            await self.during_accept()
        self._maybe_fail()
        self.accepted.append(request)

    async def disconnect_whatsapp_call(self, request):
        await asyncio.sleep(0)
        self._maybe_fail()
        self.ended.append(request)


def refused(status=403, message="whatsapp call is not enabled for this project"):
    return lk.ServerError("permission_denied", message, status=status)


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    values = {
        "livekit_url": "wss://x.livekit.cloud",
        "livekit_api_key": "k",
        "livekit_api_secret": "s",
        "whatsapp_token": TOKEN,
        "whatsapp_phone_number_id": "1",
        "whatsapp_connector_enabled": True,
        "whatsapp_app_secret": "app-secret",
        "whatsapp_verify_token": "verify-me",
    }
    for name, value in values.items():
        monkeypatch.setattr(wa.settings, name, value)
    return wa.settings


@pytest.fixture(autouse=True)
def lkit(monkeypatch) -> FakeLiveKit:
    fake = FakeLiveKit()
    monkeypatch.setattr(wa, "_livekit", lambda: fake)
    monkeypatch.setattr(wa, "RETRY_AFTER_S", 0.01)
    return fake


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(wa, "get_redis", lambda: r)
    monkeypatch.setattr(whatsapp_cloud, "get_redis", lambda: r)
    monkeypatch.setattr(handoff_cases, "get_redis", lambda: r)
    return r


@pytest_asyncio.fixture
async def client():
    app = FastAPI()
    app.include_router(hook.router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as c:
        yield c


def connect(**kw) -> dict:
    return {
        "id": CALL_ID,
        "event": "connect",
        "direction": "USER_INITIATED",
        "from": NUMBER,
        "timestamp": str(int(time.time())),
        "session": {"sdp_type": "offer", "sdp": "v=0\r\n"},
    } | kw


TERMINATE = {"id": CALL_ID, "event": "terminate"}
CONTACTS = [{"wa_id": NUMBER}]


def event(*calls, field="calls", number_id="1", **value) -> dict:
    value = {"metadata": {"phone_number_id": number_id}, "calls": list(calls)} | value
    change = {"field": field, "value": value | {"contacts": CONTACTS}}
    return {"object": "whatsapp_business_account", "entry": [{"changes": [change]}]}


async def post(client, payload, secret="app-secret", header=None):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    good = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    r = await client.post(
        URL, content=body, headers={"X-Hub-Signature-256": good if header is None else header}
    )
    await asyncio.gather(*hook._running)
    return r


# ----------------------------------------------------------------------------- webhook
async def test_handshake(client, settings, monkeypatch):
    ask = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
    r = await client.get(URL, params=ask)
    assert (r.status_code, r.text) == (200, "42")
    for bad in ({"hub.verify_token": "wrong"}, {"hub.verify_token": ""}, {"hub.mode": "x"}):
        assert (await client.get(URL, params=ask | bad)).status_code == 403
    monkeypatch.setattr(settings, "whatsapp_verify_token", "")
    for token in ("", "anything"):
        r = await client.get(URL, params=ask | {"hub.verify_token": token})
        assert r.status_code == 403


async def test_only_meta_gets_in(client, lkit, settings, monkeypatch):
    for header in ("", "sha256=00", "sha256=é".encode()):
        assert (await post(client, event(connect()), header=header)).status_code == 401
    assert (await post(client, event(connect()), secret="other")).status_code == 401
    monkeypatch.setattr(settings, "whatsapp_app_secret", "")
    assert (await post(client, event(connect()), secret="")).status_code == 503
    assert not lkit.asked


async def test_signed_call_reaches_livekit(client, lkit):
    r = await post(client, event(connect()))
    assert r.status_code == 200 and len(lkit.accepted) == 1
    await post(client, event(TERMINATE))
    assert len(lkit.ended) == 1


async def test_the_answer_does_not_wait_for_livekit(client, lkit):
    gate = asyncio.Event()
    lkit.during_accept = gate.wait
    body = json.dumps(event(connect())).encode()
    sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    r = await asyncio.wait_for(
        client.post(URL, content=body, headers={"X-Hub-Signature-256": sig}), 1
    )
    assert r.status_code == 200 and not lkit.accepted
    gate.set()
    await asyncio.gather(*hook._running)
    assert len(lkit.accepted) == 1


async def test_livekit_down_does_not_fail_the_webhook(client, lkit):
    lkit.errors = [RuntimeError("down")] * wa.TRIES
    assert (await post(client, event(connect()))).status_code == 200


async def test_other_numbers_and_strange_bodies(client, lkit):
    assert (await post(client, event(connect(), number_id="2"))).status_code == 200
    assert (await post(client, b"not json")).status_code == 400
    odd = [[], 1, None, {"entry": 1}, {"entry": [1, {"changes": [1, {"value": 2}]}]}]
    odd += [event(1, None), event(connect(session="x")), event(connect(), metadata=3, calls=5)]
    for payload in odd:
        assert (await post(client, payload)).status_code == 200
    assert not lkit.asked


async def test_metas_call_errors_are_in_the_log(client, caplog):
    error = {"code": 131042, "title": "Payment issue", "message": f"No payment, {NUMBER}"}
    r = await post(client, event(TERMINATE | {"errors": [error, 3]}, errors=[error, "x"]))
    assert r.status_code == 200 and caplog.text.count("code 131042: Payment issue") == 2
    assert NUMBER not in caplog.text


async def test_a_huge_body_is_refused_before_it_is_read(client, monkeypatch):
    monkeypatch.setattr(hook, "MAX_BODY", 100)
    assert (await post(client, b"x" * 101)).status_code == 413
    assert (await post(client, {"entry": []})).status_code == 200


async def test_messages_and_statuses_go_to_their_handlers(client, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    got = []

    async def message(item):
        got.append(("message", item["text"]["body"]))
        return "answered"

    async def status(item):
        got.append(("status", item["status"]))
        return "saved"

    monkeypatch.setattr(hook, "on_message", message)
    monkeypatch.setattr(hook, "apply_status", status)
    text = {"from": NUMBER, "text": {"body": "chest pain"}}
    body = event(field="messages", messages=[text, "bad"], statuses=[{"status": "read"}])
    r = await post(client, body)
    await asyncio.sleep(0)
    assert r.status_code == 200 and got == [("message", "chest pain"), ("status", "read")]
    assert "chest pain" not in caplog.text and NUMBER not in caplog.text


# ------------------------------------------------------------------------- call events
async def test_accepted_without_exposing_the_number(lkit, redis, caplog):
    caplog.set_level(logging.DEBUG)
    assert await wa.on_call_event(connect(), CONTACTS) == "accepted"
    (req,) = lkit.accepted
    # staff need the number to call back; it is kept for two hours (B-07)
    key = f"anshin:caller-number:{req.room_name}"
    assert await redis.get(key) == NUMBER and 0 < await redis.ttl(key) <= 2 * 3600
    assert req.sdp.type == "offer" and req.whatsapp_call_id == CALL_ID
    assert req.participant_identity.startswith("caller-wa-")
    assert req.room_name.startswith("anshin-wa-") and not req.wait_until_answered
    meta = json.loads(req.participant_metadata)
    assert meta["caller_hash"] == hash_identity("phone", NUMBER) and meta["channel"] == "whatsapp"
    seen = [req.room_name, req.participant_identity, req.participant_metadata, caplog.text]
    assert NUMBER not in " ".join([*seen, *(await redis.keys("*"))])


async def test_number_from_contacts_or_missing(lkit):
    await wa.on_call_event(connect(id="a", **{"from": None}), CONTACTS)
    await wa.on_call_event(connect(id="b", **{"from": None}), [])
    first, second = (json.loads(r.participant_metadata) for r in lkit.accepted)
    assert "caller_hash" in first and "caller_hash" not in second


async def test_repeated_events_count_once(lkit):
    out = await asyncio.gather(*(wa.on_call_event(connect(), []) for _ in range(5)))
    assert len(lkit.accepted) == 1 and out.count("duplicate") == 4
    await asyncio.gather(*(wa.on_call_event(TERMINATE, []) for _ in range(3)))
    assert len(lkit.ended) == 1


async def test_a_short_failure_is_tried_again(lkit):
    lkit.errors = [TimeoutError(), refused(status=503)]
    assert await wa.on_call_event(connect(), []) == "accepted"
    assert lkit.asked == 3


async def test_a_refusal_is_not_tried_again_and_says_why(lkit, caplog):
    lkit.errors = [refused(message=f"not enabled, {TOKEN}, {NUMBER}")]
    assert await wa.on_call_event(connect(), []) == "failed"
    assert lkit.asked == 1 and "not enabled" in caplog.text
    assert NUMBER not in caplog.text and TOKEN not in caplog.text


async def test_hang_up_between_two_tries(lkit):
    """LiveKit may have taken the call although we got no answer: it must not stay open."""
    lkit.errors = [TimeoutError()]

    async def hang_up():
        lkit.during_accept = None
        assert await wa.on_call_event(TERMINATE, []) == "recorded"

    lkit.during_accept = hang_up
    assert await wa.on_call_event(connect(), []) == "ended_before_accepted"
    assert lkit.asked == 1 and len(lkit.ended) == 1


async def test_hang_up_after_all_tries_failed(lkit):
    lkit.errors = [TimeoutError()] * wa.TRIES
    assert await wa.on_call_event(connect(), []) == "failed"
    assert await wa.on_call_event(TERMINATE, []) == "recorded"
    assert len(lkit.ended) == 1


async def test_hang_up_while_accepting(lkit):
    lkit.during_accept = lambda: wa.on_call_event(TERMINATE, [])
    assert await wa.on_call_event(connect(), []) == "ended_while_accepting"
    assert len(lkit.accepted) == len(lkit.ended) == 1


async def test_terminate_first_never_rings(lkit):
    assert await wa.on_call_event(TERMINATE, []) == "recorded"
    assert await wa.on_call_event(connect(), []) == "already_ended"
    assert not lkit.asked and not lkit.ended


async def test_late_and_other_events(lkit):
    old = str(int(time.time()) - 300)
    assert await wa.on_call_event(connect(timestamp=old), []) == "too_late"
    assert await wa.on_call_event(connect(event="ringing"), []) == "ignored"
    assert await wa.on_call_event(connect(direction="BUSINESS_INITIATED"), []) == "ignored"
    assert await wa.on_call_event(connect(id=None), []) == "no_id"
    assert not lkit.asked
    assert await wa.on_call_event(connect(timestamp="soon"), []) == "accepted"


async def test_what_is_not_set_is_named(lkit, settings, monkeypatch, caplog):
    monkeypatch.setattr(settings, "whatsapp_connector_enabled", False)
    monkeypatch.setattr(settings, "livekit_url", "ws://livekit:7880")
    monkeypatch.setattr(settings, "whatsapp_cloud_api_version", "v24.0")
    assert await wa.on_call_event(connect(), []) == "off"
    for name in ("WHATSAPP_CONNECTOR_ENABLED", "LIVEKIT_URL", "WHATSAPP_CLOUD_API_VERSION"):
        assert name in caplog.text
    assert not lkit.asked


async def test_redis_down_is_not_an_exception(monkeypatch):
    def down():
        raise ConnectionError

    monkeypatch.setattr(wa, "get_redis", down)
    assert await wa.on_call_event(connect(), []) == "failed"
