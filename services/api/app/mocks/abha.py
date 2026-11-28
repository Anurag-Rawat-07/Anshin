"""ABHA mock shaped like the ABDM sandbox (v3 profile login via mobile OTP).

Only the calls Anshin needs: request OTP -> verify OTP -> fetch profile. Real sandbox
needs gateway auth headers; swapping is ``ABHA_BASE_URL`` + an auth adapter.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Patient
from ..db.session import get_session

router = APIRouter(prefix="/mock/abha", tags=["mock: ABHA (ABDM sandbox shape)"])
DEMO_OTP = "123456"
_txns: dict[str, str] = {}
_tokens: dict[str, str] = {}


class OtpRequest(BaseModel):
    scope: list[str] = ["abha-login", "mobile-verify"]
    loginHint: str = "mobile"  # noqa: N815 (ABDM field names)
    loginId: str  # noqa: N815
    otpSystem: str = "abdm"  # noqa: N815


class OtpVerify(BaseModel):
    scope: list[str] = ["abha-login", "mobile-verify"]
    authData: dict  # noqa: N815  {"authMethods": ["otp"], "otp": {"txnId", "otpValue"}}


@router.post("/v3/profile/login/request/otp")
async def request_otp(req: OtpRequest) -> dict:
    txn = secrets.token_hex(8)
    _txns[txn] = req.loginId
    return {
        "txnId": txn,
        "message": f"OTP sent to mobile ending {req.loginId[-4:]} " f"(demo OTP: {DEMO_OTP})",
    }


@router.post("/v3/profile/login/verify")
async def verify_otp(req: OtpVerify, db: AsyncSession = Depends(get_session)) -> dict:
    otp = req.authData.get("otp", {})
    mobile = _txns.get(otp.get("txnId", ""))
    if not mobile or otp.get("otpValue") != DEMO_OTP:
        raise HTTPException(401, "Invalid OTP")
    digits = mobile[-10:]
    patients = (await db.scalars(select(Patient).where(Patient.abha_number.is_not(None)))).all()
    matches = [p for p in patients if p.phone and p.phone.replace(" ", "").endswith(digits)]
    token = secrets.token_hex(16)
    if matches:
        _tokens[token] = matches[0].id
    return {
        "txnId": otp["txnId"],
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
    pid = _tokens.get(x_token.removeprefix("Bearer "))
    p = await db.get(Patient, pid) if pid else None
    if not p:
        raise HTTPException(401, "Invalid token")
    return {
        "ABHANumber": p.abha_number,
        "name": p.name,
        "gender": (p.gender or "")[:1].upper(),
        "dateOfBirth": p.dob.isoformat() if p.dob else None,
        "mobile": p.phone,
    }
