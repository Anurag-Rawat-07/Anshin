"""Local multilingual embeddings, no key needed (intfloat/multilingual-e5-small, 384-d).

Runs on CPU through fastembed (ONNX). fastembed has no built-in entry for e5-small, so the
model's own ONNX export is registered as a custom model. It downloads once (~470 MB) into
``EMBED_CACHE_DIR`` (a Docker volume). Used for RAG (A3.4) and the safety classifier
(A3.2, DECISIONS #29), so both share one download.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Any

from ..config import get_settings

EMBED_MODEL = "intfloat/multilingual-e5-small"
EMBED_DIM = 384
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _model() -> Any:
    # Imported lazily: only the api and safety images install fastembed (the 'rag' extra).
    from fastembed import TextEmbedding  # type: ignore[import-not-found]
    from fastembed.common.model_description import (  # type: ignore[import-not-found]
        ModelSource,
        PoolingType,
    )

    with _lock:
        known = {m["model"] for m in TextEmbedding.list_supported_models()}
        if EMBED_MODEL not in known:
            TextEmbedding.add_custom_model(
                model=EMBED_MODEL,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=EMBED_MODEL),
                dim=EMBED_DIM,
                model_file="onnx/model.onnx",
            )
        return TextEmbedding(model_name=EMBED_MODEL, cache_dir=get_settings().embed_cache_dir)


def load() -> None:
    """Download (first time) and load the model. Blocking: call from a thread."""
    _model()


def embed_passages(texts: list[str]) -> list[list[float]]:
    """e5 models expect 'passage: ' / 'query: ' prefixes. Vectors are L2-normalised."""
    return [v.tolist() for v in _model().embed([f"passage: {t}" for t in texts])]


def embed_queries(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model().embed([f"query: {t}" for t in texts])]


def embed_query(text: str) -> list[float]:
    return next(iter(_model().embed([f"query: {text}"]))).tolist()
