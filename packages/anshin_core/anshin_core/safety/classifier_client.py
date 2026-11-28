"""Client for the ``safety`` service (IndicBERT per sentence, emotion2vec on 3 s windows).

Never raises: on timeout, error, chaos flag or "unavailable" it returns
``ClassifierResult(status != "ok")`` and the scorer falls back to rules-only (lower bar).
"""

from __future__ import annotations

from typing import Literal

import httpx
from pydantic import BaseModel

from ..config import get_settings
from ..journey.states import Urgency


class ClassifierResult(BaseModel):
    status: Literal["ok", "unavailable", "timeout", "error"]
    urgency: Urgency | None = None
    score: float | None = None
    ms: int | None = None

    @property
    def available(self) -> bool:
        return self.status == "ok"


async def classify_sentence(
    text: str, lang: str, *, client: httpx.AsyncClient | None = None, chaos_down: bool = False
) -> ClassifierResult:
    if chaos_down:
        return ClassifierResult(status="unavailable")
    s = get_settings()
    own = client is None
    client = client or httpx.AsyncClient(base_url=s.safety_url)
    try:
        r = await client.post(
            "/classify", json={"text": text, "lang": lang}, timeout=s.safety_timeout_ms / 1000
        )
        r.raise_for_status()
        return ClassifierResult.model_validate(r.json())
    except httpx.TimeoutException:
        return ClassifierResult(status="timeout")
    except Exception:  # noqa: BLE001
        return ClassifierResult(status="error")
    finally:
        if own:
            await client.aclose()


async def voice_distress(window_pcm: bytes) -> ClassifierResult:
    """TODO(anurag): POST 3-second PCM windows to /distress when ENABLE_EMOTION2VEC=true."""
    return ClassifierResult(status="unavailable")
