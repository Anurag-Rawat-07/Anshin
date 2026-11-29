"""Safety service. Must never take the call down: the engine treats any failure here as
"classifier unavailable" and continues on keyword rules with a lower bar.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from anshin_core.journey.states import Urgency
from anshin_core.safety.keywords import KeywordRules
from fastapi import FastAPI, Request

from .classifier import SafetyClassifier
from .emotion2vec import VoiceDistress
from .schemas import ClassifyRequest, ClassifyResponse, KeywordResponse

logging.basicConfig(level=logging.INFO)
classifier = SafetyClassifier()
distress = VoiceDistress()
rules: KeywordRules | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global rules
    rules = KeywordRules.load()
    classifier.load_in_background()  # the embedding model may still be downloading
    distress.load()
    yield


app = FastAPI(title="Anshin Safety", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {
        "ok": True,
        "keyword_rules": {
            lang: sum(len(v) for v in r.values())
            for lang, r in (rules.rules.items() if rules else [])
        },
        "classifier": classifier.reason,
        "emotion2vec": "enabled" if distress.enabled else "disabled (ENABLE_EMOTION2VEC=false)",
    }


@app.post("/classify", response_model=ClassifyResponse)
def classify(req: ClassifyRequest) -> ClassifyResponse:
    """One sentence -> LOW / MEDIUM / HIGH. ``status="unavailable"`` until the trained head
    and the embedding model are loaded. Sync def: runs in the threadpool."""
    return classifier.classify(req.text)


@app.post("/keywords", response_model=KeywordResponse)
async def keywords(req: ClassifyRequest) -> KeywordResponse:
    """Keyword rules (same code the engine runs in-process). Handy for debugging lists."""
    sigs = rules.match(req.text) if rules else []
    return KeywordResponse(
        matches=[s.model_dump() for s in sigs],
        urgency=Urgency.max(*(s.urgency for s in sigs)).value,
    )


@app.post("/distress", response_model=ClassifyResponse)
async def voice_distress(request: Request) -> ClassifyResponse:
    """Body: raw 16 kHz PCM16 mono, 3 s window."""
    return distress.score(await request.body())
