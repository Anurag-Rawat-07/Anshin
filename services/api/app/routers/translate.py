"""POST /api/translate: an English view of patient messages for the demo (see translate.py).

Patients always receive messages in their own language; this endpoint only serves the
simulator's "Show in English" switch. It never fails a page: a message it cannot translate
comes back with ``en: null``.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..translate import to_english

router = APIRouter(prefix="/api", tags=["translate"])


class TranslateIn(BaseModel):
    texts: list[str] = Field(default_factory=list, max_length=200)


@router.post("/translate")
async def translate(body: TranslateIn) -> dict:
    items = []
    for text in body.texts:
        en, source = await to_english(text[:4000])
        items.append({"text": text, "en": en, "source": source})
    return {"items": items}
