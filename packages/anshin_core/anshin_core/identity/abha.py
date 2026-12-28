"""ABHA, India's health ID: the place where it plugs in. No conversation uses it yet.

The steps are ``send_code(mobile)``, then ``check_code(txn_id, code)``, then ``save_abha(...)``.
After that the patient is found by ABHA number (``lookup_patient``) and by its hash
(``resolve_caller(store, hospital_id, "abha", number)``), and the number is encrypted at rest.

It talks to ``ABHA_BASE_URL``: today our mock, later ABDM. What ABDM asks for on top goes into a
subclass of ``AbhaGateway``. To offer ABHA in a call or a chat, add a tool that does the steps.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from ..config import get_settings
from .hashing import hash_identity, last4

LOGIN = "/v3/profile/login"
SCOPE = ["abha-login", "mobile-verify"]
GENDERS = {"M": "male", "F": "female", "O": "other"}


@dataclass(frozen=True)
class AbhaProfile:
    number: str
    name: str
    dob: date | None = None
    gender: str | None = None
    phone: str | None = None


class AbhaGateway:
    """What our mock does not ask for and ABDM does. Not built: it needs an ABDM client id."""

    async def headers(self) -> dict[str, str]:
        """Sent with every request. ABDM: the session token, and what else its docs list."""
        return {}

    async def login_id(self, mobile: str) -> str:
        """ABDM: the number, encrypted with its public key."""
        return mobile


class AbhaRefused(Exception):
    """This ABHA number cannot be saved for this patient. The message says why."""


class AbhaClient:
    """Network trouble raises ``httpx.HTTPError``, as in ``tools/fhir.py``."""

    def __init__(
        self, gateway: AbhaGateway | None = None, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.gateway = gateway or AbhaGateway()
        self.transport = transport

    async def _send(
        self, method: str, path: str, headers: dict[str, str] | None = None, **kw: Any
    ) -> httpx.Response:
        settings = get_settings()
        timeout = settings.abha_timeout_ms / 1000
        async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            return await client.request(
                method,
                settings.abha_base_url.rstrip("/") + path,
                headers=await self.gateway.headers() | (headers or {}),
                **kw,
            )

    async def send_code(self, mobile: str) -> str:
        """ABDM sends a code to the mobile of the ABHA account. Returns the id for
        ``check_code``."""
        body = {
            "scope": SCOPE,
            "loginHint": "mobile",
            "loginId": await self.gateway.login_id(mobile),
            "otpSystem": "abdm",
        }
        r = await self._send("POST", f"{LOGIN}/request/otp", json=body)
        r.raise_for_status()
        return r.json()["txnId"]

    async def check_code(self, txn_id: str, code: str) -> AbhaProfile | None:
        """The profile behind the code. ``None``: a wrong or old code, or no ABHA account."""
        otp = {"txnId": txn_id, "otpValue": code}
        body = {"scope": SCOPE, "authData": {"authMethods": ["otp"], "otp": otp}}
        r = await self._send("POST", f"{LOGIN}/verify", json=body)
        if r.status_code in (400, 401, 422):
            return None
        r.raise_for_status()
        if not r.json().get("accounts"):
            return None
        token = {"X-token": f"Bearer {r.json()['token']}"}
        r = await self._send("GET", "/v3/profile/account", headers=token)
        r.raise_for_status()
        p = r.json()
        return AbhaProfile(
            number=p["ABHANumber"],
            name=p["name"],
            dob=date.fromisoformat(p["dateOfBirth"]) if p.get("dateOfBirth") else None,
            gender=GENDERS.get(p.get("gender") or ""),
            phone=p.get("mobile"),
        )


async def save_abha(store, hospital_id: str, patient_id: str, profile: AbhaProfile) -> None:
    """Save the number that ABDM confirmed. One mobile can hold the accounts of a whole family, so
    the date of birth must be this patient's."""
    patient = await store.patient(patient_id)
    if patient is None:
        raise AbhaRefused("No such patient.")
    if profile.dob is None or profile.dob != patient.dob:
        raise AbhaRefused("The date of birth of this ABHA is not the patient's.")
    value_hash = hash_identity("abha", profile.number)
    if patient.abha_number and hash_identity("abha", patient.abha_number) != value_hash:
        raise AbhaRefused("The patient already has another ABHA number.")
    row = await store.link_identity(
        hospital_id, "abha", value_hash, last4(profile.number), patient_id
    )
    if row.patient_id != patient_id:
        raise AbhaRefused("This ABHA number belongs to another patient.")
    await store.save_abha(patient_id, profile.number)
