"""Billing mock: consultation fee estimates (documented shape only)."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Hospital
from ..db.session import get_session
from ..deps import HOSPITAL_ID

router = APIRouter(prefix="/mock/billing", tags=["mock: billing"])
FEES_INR = {"OPD_CONSULT": 500, "CARDIOLOGY_CONSULT": 800, "BP_CHECK": 200, "ECG": 350}


@router.get("/estimate")
async def estimate(service: str = "OPD_CONSULT", db: AsyncSession = Depends(get_session)) -> dict:
    """Fee estimate in INR for a service code; ``known=false`` and ``amount_inr=null`` for
    an unknown code. ``services`` lists the known codes. These are the demo hospital's prices:
    a clinic that uploaded its own doctors has none, so Anshin offers a callback."""
    hospital = await db.get(Hospital, HOSPITAL_ID)
    fees = {} if hospital and hospital.meta.get("uploaded") else FEES_INR
    return {
        "service": service,
        "amount_inr": fees.get(service),
        "currency": "INR",
        "known": service in fees,
        "services": list(fees),
    }
