from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Status = Literal["ok", "unavailable", "timeout", "error"]
UrgencyStr = Literal["LOW", "MEDIUM", "HIGH"]


class ClassifyRequest(BaseModel):
    text: str
    lang: str = "kn"


class ClassifyResponse(BaseModel):
    """Same shape as anshin_core.safety.classifier_client.ClassifierResult."""

    status: Status
    urgency: UrgencyStr | None = None
    score: float | None = None
    ms: int | None = None
    model: str | None = None


class KeywordResponse(BaseModel):
    matches: list[dict]
    urgency: UrgencyStr
