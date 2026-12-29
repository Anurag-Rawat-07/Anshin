"""The "Demo SMS" panel: the codes that the SMS mock keeps, because no phone gets them."""

from __future__ import annotations

import fakeredis
import httpx
import pytest
from anshin_core.identity.otp import issue_otp, verify_otp
from app.mocks import sms
from app.routers import dashboard
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio
CODES = "/api/dashboard/demo-codes"


@pytest.fixture
def redis(monkeypatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(sms, "get_redis", lambda: r)
    return r


@pytest.fixture
def client(redis):
    app = FastAPI()
    app.include_router(sms.router)
    app.include_router(dashboard.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def send(client, redis, phone: str, call_id: str | None = None) -> tuple[str, str]:
    otp_id, code = await issue_otp(redis, "someone")
    text = f"Anshin verification code: {code}"
    body = {"to": phone, "body": text, "ref": otp_id, "call_id": call_id}
    assert (await client.post("/mock/sms/send", json=body)).status_code == 200
    return otp_id, code


async def test_a_code_shows_on_its_call_until_it_is_used(client, redis):
    otp_id, code = await send(client, redis, "919800000001", "call_1")
    await send(client, redis, "919800000002", "call_2")
    (shown,) = (await client.get(CODES, params={"call_id": "call_1"})).json()
    assert (shown["code"], shown["to_last4"], shown["call_id"]) == (code, "0001", "call_1")
    assert "9198" not in str(shown)  # never the whole number
    assert len((await client.get(CODES)).json()) == 2
    assert await verify_otp(redis, otp_id, code)
    assert (await client.get(CODES, params={"call_id": "call_1"})).json() == []


async def test_only_the_last_code_of_a_phone_shows(client, redis):
    await send(client, redis, "919800000001", "call_1")
    last, code = await send(client, redis, "919800000001", "call_1")
    assert [c["code"] for c in (await client.get(CODES)).json()] == [code]
    await verify_otp(redis, last, code)
    assert (await client.get(CODES)).json() == []  # and not the one before it again


async def test_other_messages_are_not_codes(client):
    body = {"to": "919800000001", "body": "Your visit is confirmed: 12 June", "ref": "outbox_1"}
    await client.post("/mock/sms/send", json=body)
    assert (await client.get(CODES)).json() == []
