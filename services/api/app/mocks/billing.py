"""Billing mock: consultation fee estimates (documented shape only)."""

from fastapi import APIRouter

router = APIRouter(prefix="/mock/billing", tags=["mock: billing"])
FEES_INR = {"OPD_CONSULT": 500, "CARDIOLOGY_CONSULT": 800, "BP_CHECK": 200, "ECG": 350}


@router.get("/estimate")
async def estimate(service: str = "OPD_CONSULT") -> dict:
    """Fee estimate in INR for a service code; ``known=false`` and ``amount_inr=null`` for
    an unknown code. ``services`` lists the known codes."""
    return {
        "service": service,
        "amount_inr": FEES_INR.get(service),
        "currency": "INR",
        "known": service in FEES_INR,
        "services": list(FEES_INR),
    }
