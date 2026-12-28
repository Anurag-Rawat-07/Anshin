"""What will it cost? Only an estimate, and only from the billing system (C-06).

Code says the price (``ctx.closing_line``), so the amount is the one that billing returned and
the word "estimate" is always there. A service without a price, or a billing system that is
down, opens a callback instead of a guess.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..config import get_settings
from ..llm.base import ToolSpec
from ..prompts import load_holding_line
from .common import ToolError, http
from .context import CallContext
from .create_callback import open_ticket

HOLDING_LINE = "one_moment"
MAX_SERVICE = 80

SPEC = ToolSpec(
    name="bill_estimate",
    description=(
        "The estimated price of a service. Call it for every question about a price. No "
        "verification is needed. The caller then hears the estimate by itself."
    ),
    parameters={
        "type": "object",
        "properties": {
            "service": {
                "type": "string",
                "description": (
                    "OPD_CONSULT (a doctor's visit), CARDIOLOGY_CONSULT (a heart doctor's "
                    "visit), BP_CHECK or ECG. For anything else, the service in English words"
                ),
            }
        },
        "required": ["service"],
    },
)

# How a service is said inside the price line ("bill_estimate" in holding_lines.yaml).
SERVICE = {
    "OPD_CONSULT": {
        "en": "a doctor's consultation",
        "kn": "ವೈದ್ಯರ ಸಮಾಲೋಚನೆಗೆ",
        "hi": "डॉक्टर से परामर्श",
    },
    "CARDIOLOGY_CONSULT": {
        "en": "a heart doctor's consultation",
        "kn": "ಹೃದ್ರೋಗ ತಜ್ಞರ ಸಮಾಲೋಚನೆಗೆ",
        "hi": "हृदय रोग विशेषज्ञ से परामर्श",
    },
    "BP_CHECK": {"en": "a BP check", "kn": "ಬಿಪಿ ತಪಾಸಣೆಗೆ", "hi": "बीपी जाँच"},
    "ECG": {"en": "an ECG", "kn": "ಇಸಿಜಿಗೆ", "hi": "ईसीजी"},
}
OTHER_SERVICE = {"en": "this service", "kn": "ಈ ಸೇವೆಗೆ", "hi": "इस सेवा"}


async def _no_price(ctx: CallContext, service: str, why: str) -> ToolError:
    """Open a callback and let code tell the caller. Without a ticket nothing is promised."""
    try:
        await open_ticket(ctx, "price question", f"{service} ({why})", 60)
    except ToolError:
        return ToolError(
            f"No price is available ({why}) and no callback could be opened. Tell the caller "
            "you don't know the price. Do not guess one."
        )
    ctx.closing_line = load_holding_line("price_callback", ctx.lang)
    return ToolError(
        f"No price is available ({why}). A callback ticket was opened and the caller was told "
        "that the front desk will call back. Never guess a price."
    )


async def handler(ctx: CallContext, service: str) -> dict[str, Any]:
    service = " ".join(str(service).split())[:MAX_SERVICE]
    code = service.upper().replace(" ", "_").replace("-", "_")
    try:
        async with http(ctx) as client:
            r = await client.get(
                f"{get_settings().billing_base_url.rstrip('/')}/estimate", params={"service": code}
            )
            r.raise_for_status()
            found = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise await _no_price(ctx, service, "the billing system did not answer") from exc
    amount = found.get("amount_inr")
    if not found.get("known") or amount is None:
        raise await _no_price(ctx, service, "billing has no price for it")
    lang = ctx.lang if ctx.lang in OTHER_SERVICE else "en"
    ctx.closing_line = load_holding_line("bill_estimate", lang).format(
        service=SERVICE.get(code, OTHER_SERVICE)[lang], amount=amount
    )
    return {"service": code, "amount_inr": amount, "estimate": True}
