"""ABHA mock shaped like the ABDM sandbox v3: mobile OTP login, profile, and linking.

Flow Anshin needs:
  1. ``POST /v3/profile/login/request/otp``  -> ``txnId`` (demo OTP 123456)
  2. ``POST /v3/profile/login/verify``       -> ``token`` + the ABHA accounts on that mobile
  3. ``GET  /v3/profile/account`` (X-token)  -> profile
  4. ``POST /v3/link/carecontext`` (X-token) -> link the hospital's patient record (and its
     visits) to that ABHA. The real gateway answers 202 and calls back; the mock answers
     synchronously with the same request/acknowledgement fields.

ABHA accounts are the seed patients that have an ABHA number. Transactions, tokens and
links live in Redis with expiries, so they survive api restarts and work across workers.
Real sandbox needs gateway auth headers; swapping is ``ABHA_BASE_URL`` + an auth adapter.
"""

from __future__ import annotations

import json
import secrets
import time

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Patient
from ..db.session import get_session
from ..deps import get_redis

router = APIRouter(prefix="/mock/abha", tags=["mock: ABHA (ABDM sandbox shape)"])
DEMO_OTP = "123456"
TXN_TTL_S = 600  # an OTP is valid for 10 minutes
TOKEN_TTL_S = 1800
KEY = "anshin:mock:abha"


def _digits(phone: str | None) -> str:
    return "".join(ch for ch in phone or "" if ch.isdigit())[-10:]


async def _account_for_token(x_token: str) -> dict:
    raw = await get_redis().get(f"{KEY}:token:{x_token.removeprefix('Bearer ').strip()}")
    if not raw:
        raise HTTPException(401, "Invalid or expired X-token")
    return json.loads(raw)


class OtpRequest(BaseModel):
    scope: list[str] = ["abha-login", "mobile-verify"]
    loginHint: str = "mobile"  # noqa: N815 (ABDM field names)
    loginId: str  # noqa: N815  mobile number (the real API wants it RSA-encrypted)
    otpSystem: str = "abdm"  # noqa: N815


class OtpVerify(BaseModel):
    scope: list[str] = ["abha-login", "mobile-verify"]
    authData: dict  # noqa: N815  {"authMethods": ["otp"], "otp": {"txnId", "otpValue"}}


@router.post("/v3/profile/login/request/otp")
async def request_otp(req: OtpRequest) -> dict:
    """Send a login OTP to a mobile number. Returns ``txnId`` (valid 10 min)."""
    if len(_digits(req.loginId)) != 10:
        raise HTTPException(400, "loginId must be a 10-digit mobile number")
    txn = secrets.token_hex(8)
    await get_redis().set(f"{KEY}:txn:{txn}", _digits(req.loginId), ex=TXN_TTL_S)
    return {
        "txnId": txn,
        "message": f"OTP sent to mobile ending {req.loginId[-4:]} (demo OTP: {DEMO_OTP})",
    }


@router.post("/v3/profile/login/verify")
async def verify_otp(req: OtpVerify, db: AsyncSession = Depends(get_session)) -> dict:
    """Verify the OTP. Returns an X-token and the ABHA accounts registered on that mobile
    (401 on a wrong OTP or an expired ``txnId``; the transaction is single-use)."""
    otp = req.authData.get("otp", {})
    txn = otp.get("txnId", "")
    mobile = await get_redis().get(f"{KEY}:txn:{txn}")
    if not mobile or otp.get("otpValue") != DEMO_OTP:
        raise HTTPException(401, "Invalid OTP")
    await get_redis().delete(f"{KEY}:txn:{txn}")
    patients = (await db.scalars(select(Patient).where(Patient.abha_number.is_not(None)))).all()
    matches = [p for p in patients if _digits(p.phone) == mobile]
    token = secrets.token_hex(16)
    if matches:
        account = {"abha_number": matches[0].abha_number, "patient_id": matches[0].id}
        await get_redis().set(f"{KEY}:token:{token}", json.dumps(account), ex=TOKEN_TTL_S)
    return {
        "txnId": txn,
        "authResult": "success",
        "token": token,
        "accounts": [
            {
                "ABHANumber": p.abha_number,
                "name": p.name,
                "preferredAbhaAddress": f"{p.name.split()[0].lower()}@sbx",
            }
            for p in matches
        ],
    }


@router.get("/v3/profile/account")
async def profile(
    x_token: str = Header(alias="X-token"), db: AsyncSession = Depends(get_session)
) -> dict:
    """ABHA profile for the account behind ``X-token`` (401 if invalid or expired)."""
    account = await _account_for_token(x_token)
    p = await db.get(Patient, account["patient_id"])
    if not p:
        raise HTTPException(401, "Invalid token")
    return {
        "ABHANumber": p.abha_number,
        "name": p.name,
        "gender": (p.gender or "")[:1].upper(),
        "dateOfBirth": p.dob.isoformat() if p.dob else None,
        "mobile": p.phone,
    }


class CareContext(BaseModel):
    referenceNumber: str  # noqa: N815  e.g. an appointment id
    display: str = ""


class LinkPatient(BaseModel):
    referenceNumber: str  # noqa: N815  the hospital's patient id
    display: str = ""
    careContexts: list[CareContext] = Field(default_factory=list)  # noqa: N815
    hiType: str = "OPConsultation"  # noqa: N815
    count: int = 1


class LinkRequest(BaseModel):
    abhaNumber: str  # noqa: N815
    abhaAddress: str | None = None  # noqa: N815
    patient: list[LinkPatient]


@router.post("/v3/link/carecontext")
async def link_care_context(
    req: LinkRequest,
    x_token: str = Header(alias="X-token"),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Link a hospital patient record (and its care contexts) to the caller's ABHA.

    The X-token's account must own ``abhaNumber`` (403 otherwise). Each
    ``patient[].referenceNumber`` must be a hospital patient (404). A patient without an
    ABHA number gets this one; a patient already holding a *different* ABHA is a 409.
    """
    account = await _account_for_token(x_token)
    if account["abha_number"] != req.abhaNumber:
        raise HTTPException(403, "X-token does not belong to this ABHA number")
    linked = []
    for item in req.patient:
        p = await db.get(Patient, item.referenceNumber)
        if not p:
            raise HTTPException(404, f"Patient {item.referenceNumber} not found")
        if p.abha_number and p.abha_number != req.abhaNumber:
            raise HTTPException(409, f"Patient {p.id} is linked to a different ABHA number")
        p.abha_number = req.abhaNumber
        linked.append(
            {
                "referenceNumber": p.id,
                "careContexts": [c.referenceNumber for c in item.careContexts],
                "hiType": item.hiType,
            }
        )
    await db.commit()
    request_id = secrets.token_hex(8)
    record = {"requestId": request_id, "ts": time.time(), "linked": linked}
    await get_redis().lpush(f"{KEY}:links:{req.abhaNumber}", json.dumps(record))
    return {"requestId": request_id, "abhaNumber": req.abhaNumber, "status": "SUCCESS", **record}


@router.get("/v3/link/carecontext")
async def list_links(x_token: str = Header(alias="X-token")) -> list[dict]:
    """Mock helper (not an ABDM API): links made for the ABHA behind ``X-token``."""
    account = await _account_for_token(x_token)
    rows = await get_redis().lrange(f"{KEY}:links:{account['abha_number']}", 0, 49)
    return [json.loads(r) for r in rows]
