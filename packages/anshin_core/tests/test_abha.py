"""Keyed hashes (identity/hashing.py) and the ABHA plug (identity/abha.py)."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from anshin_core.config import get_settings
from anshin_core.identity.abha import (
    AbhaClient,
    AbhaGateway,
    AbhaProfile,
    AbhaRefused,
    save_abha,
)
from anshin_core.identity.hashing import hash_identity, with_private_key
from anshin_core.identity.resolver import resolve_caller
from anshin_core.store import InMemoryStore, PatientRecord

BORN = date(1962, 3, 14)
NUMBER = "91-0000-0000-0001"
PROFILE = AbhaProfile(NUMBER, "Lakshmi Murthy", BORN)


def test_the_private_key_changes_every_hash_and_old_hashes_can_be_converted(monkeypatch):
    monkeypatch.setattr(get_settings(), "pii_key", "")
    old = hash_identity("phone", "+91 00000 00002")
    monkeypatch.setattr(get_settings(), "pii_key", "too short")
    assert hash_identity("phone", "00000000002") == old
    monkeypatch.setattr(get_settings(), "pii_key", "k" * 32)
    new = hash_identity("phone", "0000000002")
    assert new != old and new == with_private_key(old)


def test_an_abha_number_is_the_same_with_and_without_dashes():
    assert hash_identity("abha", NUMBER) == hash_identity("abha", NUMBER.replace("-", ""))
    assert hash_identity("abha", NUMBER) != hash_identity("phone", NUMBER)


def _store(**kw) -> InMemoryStore:
    people = [
        PatientRecord("pat_a", "Lakshmi Murthy", BORN, **kw),
        PatientRecord("pat_b", "Asha Murthy", date(1990, 1, 1)),
        PatientRecord("pat_twin", "Uma Murthy", BORN),
    ]
    return InMemoryStore(patients={p.id: p for p in people})


async def test_a_confirmed_abha_is_saved_and_finds_the_patient():
    store = _store()
    await save_abha(store, "h", "pat_a", PROFILE)
    await save_abha(store, "h", "pat_a", PROFILE)  # again: nothing changes
    assert (await store.patient("pat_a")).abha_number == NUMBER
    assert [p.id for p in await store.find_patients("h", abha_number="91000000000001")] == ["pat_a"]
    assert (await resolve_caller(store, "h", "abha", NUMBER)).patient_id == "pat_a"


async def test_the_abha_of_somebody_else_is_refused():
    store = _store()
    for who, profile in (
        ("pat_b", PROFILE),  # another date of birth
        ("pat_a", AbhaProfile(NUMBER, "Lakshmi Murthy")),  # no date of birth to compare
        ("nobody", PROFILE),
    ):
        with pytest.raises(AbhaRefused):
            await save_abha(store, "h", who, profile)
    await save_abha(store, "h", "pat_a", PROFILE)
    with pytest.raises(AbhaRefused, match="another patient"):
        await save_abha(store, "h", "pat_twin", PROFILE)
    assert (await store.patient("pat_twin")).abha_number is None
    with pytest.raises(AbhaRefused, match="already has"):
        await save_abha(
            store, "h", "pat_a", AbhaProfile("91-0000-0000-0002", "Lakshmi Murthy", BORN)
        )


class Gateway(AbhaGateway):
    async def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer session"}

    async def login_id(self, mobile: str) -> str:
        return f"encrypted({mobile})"


async def test_a_real_gateway_only_adds_its_headers_and_the_encrypted_number():
    seen = []

    def abdm(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        path = r.url.path
        if path.endswith("/request/otp"):
            return httpx.Response(200, json={"txnId": "t1"})
        if path.endswith("/verify"):
            otp = json.loads(r.content)["authData"]["otp"]
            if otp != {"txnId": "t1", "otpValue": "123456"}:
                return httpx.Response(401)
            return httpx.Response(200, json={"token": "x", "accounts": [{"ABHANumber": NUMBER}]})
        return httpx.Response(
            200,
            json={
                "ABHANumber": NUMBER,
                "name": "Lakshmi Murthy",
                "gender": "F",
                "dateOfBirth": "1962-03-14",
            },
        )

    client = AbhaClient(Gateway(), httpx.MockTransport(abdm))
    txn = await client.send_code("0000000002")
    assert json.loads(seen[0].content)["loginId"] == "encrypted(0000000002)"
    assert await client.check_code(txn, "000000") is None
    profile = await client.check_code(txn, "123456")
    assert profile == AbhaProfile(NUMBER, "Lakshmi Murthy", BORN, "female")
    assert all(r.headers["Authorization"] == "Bearer session" for r in seen)
    assert seen[-1].headers["X-token"] == "Bearer x"


async def test_a_number_without_an_abha_account():
    def abdm(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"txnId": "t1", "token": "x", "accounts": []})

    client = AbhaClient(transport=httpx.MockTransport(abdm))
    assert await client.check_code("t1", "123456") is None
