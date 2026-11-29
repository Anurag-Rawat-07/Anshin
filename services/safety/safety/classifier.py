"""Safety classifier (A3.2): multilingual-e5-small sentence embedding + a small trained
head (data/safety/classifier_head.npz, see train.py). One sentence at a time.

Never raises and never blocks startup: until the head file and the embedding model are
both present (the model downloads on first start into the shared embed_models volume)
every call returns ``status="unavailable"`` and the engine uses keyword rules alone with
a lower bar. DECISIONS #29 explains why e5 replaced IndicBERT.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from .schemas import ClassifyResponse

log = logging.getLogger("anshin.safety.classifier")
MODEL = "multilingual-e5-small+head"


class SafetyClassifier:
    def __init__(self, head_path: str | None = None) -> None:
        self.head_path = Path(
            head_path or os.getenv("SAFETY_HEAD_PATH", "/data/safety/classifier_head.npz")
        )
        self.w: np.ndarray | None = None
        self.b: np.ndarray | None = None
        self.labels: list[str] = []
        self.ready = False
        self.reason = "loading"

    def load_in_background(self) -> None:
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        if not self.head_path.exists():
            self.reason = f"no trained head at {self.head_path} (make safety-train)"
            log.warning("classifier unavailable: %s", self.reason)
            return
        try:
            head = np.load(self.head_path)
            self.w, self.b = head["w"], head["b"]
            self.mu, self.sd = head["mu"], head["sd"]
            self.high_threshold = float(head["high_threshold"])
            self.labels = [str(x) for x in head["labels"]]
            from anshin_core.rag import embed

            self.reason = "downloading / loading multilingual-e5-small"
            embed.load()
            self._embed = embed.embed_query
            self.ready, self.reason = True, "ready"
            log.info("safety classifier ready")
        except Exception as exc:  # noqa: BLE001 - never crash; rules-only fallback
            self.reason = f"failed to load: {type(exc).__name__}: {exc}"
            log.warning("classifier unavailable: %s", self.reason)

    def classify(self, text: str) -> ClassifyResponse:
        if not self.ready or self.w is None or self.b is None:
            return ClassifyResponse(status="unavailable", model=MODEL)
        t0 = time.perf_counter()
        x = (np.asarray(self._embed(text)) - self.mu) / self.sd
        logits = self.w @ x + self.b
        p = np.exp(logits - logits.max())
        p /= p.sum()
        high = self.labels.index("HIGH")
        if p[high] >= self.high_threshold:  # same rule as train.decide: lean to HIGH
            i = high
        else:
            rest = p.copy()
            rest[high] = -1
            i = int(rest.argmax())
        return ClassifyResponse(
            status="ok",
            urgency=self.labels[i],
            score=round(float(p[i]), 3),
            ms=int((time.perf_counter() - t0) * 1000),
            model=MODEL,
        )
