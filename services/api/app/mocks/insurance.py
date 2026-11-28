"""Insurance eligibility mock (documented shape only)."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/mock/insurance", tags=["mock: insurance"])


class EligibilityRequest(BaseModel):
    policy_number: str
    patient_id: str | None = None


@router.post("/eligibility")
async def eligibility(req: EligibilityRequest) -> dict:
    """OPD eligibility for a policy number (policies starting with X are ineligible)."""
    eligible = not req.policy_number.upper().startswith("X")
    return {
        "policy_number": req.policy_number,
        "eligible": eligible,
        "plan": "Demo Health Shield" if eligible else None,
        "cashless_opd": False,
        "note": "Mock. Policies starting with X are ineligible.",
    }
