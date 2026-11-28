"""IndicBERT (ai4bharat/indic-bert) + small classification head, one sentence at a time.

If fine-tuned weights are not present at ``INDICBERT_WEIGHTS_DIR`` (or torch/transformers
are not installed), every call returns ``status="unavailable"`` and the engine falls
back to keyword rules with a lower bar to escalate. That is the expected day-0 state.

TODO(anurag): fine-tune a 3-class head (LOW/MEDIUM/HIGH) on labelled kn/hi/en
transcripts, save with ``save_pretrained`` into INDICBERT_WEIGHTS_DIR, and build the
image with ``--build-arg INSTALL_ML=true``.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from .schemas import ClassifyResponse

log = logging.getLogger("anshin.safety.indicbert")
BASE_MODEL = "ai4bharat/indic-bert"
LABELS = ("LOW", "MEDIUM", "HIGH")


class IndicBertClassifier:
    def __init__(self, weights_dir: str | None = None) -> None:
        self.weights_dir = Path(
            weights_dir or os.getenv("INDICBERT_WEIGHTS_DIR", "/models/indicbert-safety")
        )
        self.model = None
        self.tokenizer = None
        self.reason = "not loaded"

    def load(self) -> None:
        if not (self.weights_dir / "config.json").exists():
            self.reason = f"no fine-tuned weights at {self.weights_dir}"
            log.warning("IndicBERT unavailable: %s (rules-only fallback)", self.reason)
            return
        try:
            from transformers import (  # type: ignore[import-not-found]
                AutoModelForSequenceClassification,
                AutoTokenizer,
            )
        except ImportError:
            self.reason = "transformers not installed (build with INSTALL_ML=true)"
            log.warning("IndicBERT unavailable: %s", self.reason)
            return
        self.tokenizer = AutoTokenizer.from_pretrained(self.weights_dir)
        self.model = AutoModelForSequenceClassification.from_pretrained(self.weights_dir).eval()
        self.reason = "loaded"

    @property
    def available(self) -> bool:
        return self.model is not None

    def classify(self, text: str) -> ClassifyResponse:
        if not self.available:
            return ClassifyResponse(status="unavailable", model=BASE_MODEL)
        import torch  # type: ignore[import-not-found]

        t0 = time.perf_counter()
        with torch.no_grad():
            enc = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=128)
            probs = self.model(**enc).logits.softmax(-1)[0]
        idx = int(probs.argmax())
        return ClassifyResponse(
            status="ok",
            urgency=LABELS[idx],
            score=float(probs[idx]),
            ms=int((time.perf_counter() - t0) * 1000),
            model=BASE_MODEL,
        )
