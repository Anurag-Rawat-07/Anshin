"""Encrypted columns (app/db/crypto.py). The database side is `make pii-smoke`."""

from __future__ import annotations

from datetime import date

import pytest
from anshin_core.config import get_settings, key_status
from app.db import crypto
from app.db.models import Patient

KEY = "k" * 32


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "pii_key", KEY)


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "pii_key", "")


def test_a_value_comes_back_and_never_looks_the_same(key):
    a, b = crypto.seal("Lakshmi ಲಕ್ಷ್ಮಿ"), crypto.seal("Lakshmi ಲಕ್ಷ್ಮಿ")
    assert a.startswith("enc1:") and a != b and "Lakshmi" not in a
    assert crypto.unseal(a) == crypto.unseal(b) == "Lakshmi ಲಕ್ಷ್ಮಿ"


@pytest.mark.parametrize("other", ["", "x" * 32])
def test_another_key_reads_nothing_and_does_not_crash(key, monkeypatch, other):
    sealed = crypto.seal("1962-03-14")
    monkeypatch.setattr(get_settings(), "pii_key", other)
    assert crypto.unseal(sealed) is None
    assert crypto.SealedText().process_result_value(sealed, None) == "?"
    assert crypto.SealedDate().process_result_value(sealed, None) is None
    assert crypto.SealedJSON().process_result_value({"enc1": sealed}, None) == {}


def test_columns_keep_their_types(key):
    for column, value in (
        (crypto.SealedText(), "+91 00000 00001"),
        (crypto.SealedDate(), date(1962, 3, 14)),
        (crypto.SealedJSON(), {"text": "ನಮಸ್ಕಾರ", "n": [1, None]}),
        (crypto.SealedJSON(), []),
        (crypto.SealedText(), None),
        (crypto.SealedDate(), None),
    ):
        stored = column.process_bind_param(value, None)
        assert value is None or "enc1" in str(stored)
        assert column.process_result_value(stored, None) == value


def test_values_from_before_the_key_can_be_read(key):
    assert crypto.SealedText().process_result_value("Ravi", None) == "Ravi"
    assert crypto.SealedDate().process_result_value("1962-03-14", None) == date(1962, 3, 14)
    assert crypto.SealedJSON().process_result_value({"a": 1}, None) == {"a": 1}


def test_without_a_key_nothing_changes(no_key):
    assert crypto.seal("Ravi") == "Ravi" and crypto.key_id() is None
    assert crypto.SealedJSON().process_bind_param({"a": 1}, None) == {"a": 1}
    assert not key_status(get_settings())["PII"].set


def test_search_codes(key):
    whole = crypto.search_codes(
        name="Lakshmi  N. Murthy",
        dob=date(1962, 3, 14),
        phone="+91 00000 00002",
        abha_number="91-0000-0000-0001",
    )
    for part in (
        {"name": "murthy LAKSHMI"},
        {"phone": "00000000002", "dob": date(1962, 3, 14)},
        {"abha_number": "91000000000001"},
    ):
        assert set(crypto.search_codes(**part)) <= set(whole)
    assert not set(crypto.search_codes(name="Laks")) & set(whole)
    assert crypto.search_codes(phone="", abha_number="abc", name=" ") == []
    # the last digits of the ABHA number are not a phone number
    assert not set(crypto.search_codes(phone="0000000001")) & set(whole)


def test_search_codes_need_the_key(key, monkeypatch):
    mine = crypto.search_codes(name="Ravi")
    monkeypatch.setattr(get_settings(), "pii_key", "x" * 32)
    assert crypto.search_codes(name="Ravi") != mine


def test_sql_cannot_compare_an_encrypted_column():
    for wrong in (
        lambda: Patient.name == "Ravi",
        lambda: Patient.name.ilike("%ravi%"),
        lambda: Patient.dob == date(1962, 3, 14),
        lambda: Patient.phone.startswith("+91"),
        lambda: Patient.name.desc(),
    ):
        with pytest.raises(TypeError, match="encrypted"):
            wrong()
    assert "IS NOT NULL" in str(Patient.abha_number.is_not(None))
    columns = Patient.__table__.c
    assert columns.name in [columns.phone, columns.name]  # SQLAlchemy does this inside
