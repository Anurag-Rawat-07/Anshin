"""Mock OTP. In the demo the code is returned and shown on screen."""

from __future__ import annotations

from anshin_core.identity.hashing import hash_identity
from anshin_core.identity.otp import OTP_TTL_S, issue_otp, verify_otp
from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import get_redis

router = APIRouter(prefix="/api/otp", tags=["otp"])


class OtpRequest(BaseModel):
    phone: str
    purpose: str = "verify_caller"  # verify_caller | reports


class OtpVerify(BaseModel):
    otp_id: str
    code: str


@router.post("/request")
async def request_otp(req: OtpRequest) -> dict:
    otp_id, code = await issue_otp(get_redis(), hash_identity("phone", req.phone))
    return {
        "otp_id": otp_id,
        "demo_code": code,
        "expires_in_s": OTP_TTL_S,
        "note": "Demo only: a real deployment sends this by SMS and never returns it.",
    }


@router.post("/verify")
async def check_otp(req: OtpVerify) -> dict:
    subject = await verify_otp(get_redis(), req.otp_id, req.code)
    return {"verified": subject is not None}
