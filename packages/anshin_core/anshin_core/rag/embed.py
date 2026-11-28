"""Local multilingual embeddings, no key needed (intfloat/multilingual-e5-small, 384-d)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

EMBED_MODEL = "intfloat/multilingual-e5-small"
EMBED_DIM = 384


@lru_cache(maxsize=1)
def _model() -> Any:
    # Imported lazily: fastembed downloads the model on first use (~120 MB).
    from fastembed import TextEmbedding  # type: ignore[import-not-found]

    return TextEmbedding(model_name=EMBED_MODEL)


def embed_passages(texts: list[str]) -> list[list[float]]:
    """e5 models expect 'passage: ' / 'query: ' prefixes."""
    return [v.tolist() for v in _model().embed([f"passage: {t}" for t in texts])]


def embed_query(text: str) -> list[float]:
    return next(iter(_model().embed([f"query: {text}"]))).tolist()
