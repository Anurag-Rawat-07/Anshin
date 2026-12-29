"""HTTP clients of one call. OWNER: Role A.

Connections stay open between turns (httpx closes idle ones after 5 s, which is shorter than
a normal gap between two turns), so a turn does not start with a new TLS handshake to the
speech or LLM provider, and the certificates are read once per process, not per client.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import httpx
from anshin_core.config import Settings
from anshin_core.llm import get_llm
from anshin_core.speech import SarvamSTT, STTProvider, get_stt

KEEP_OPEN_S = 60.0
LIMITS = httpx.Limits(max_keepalive_connections=10, keepalive_expiry=KEEP_OPEN_S)


@lru_cache
def tls():
    return httpx.create_ssl_context()


def http_client(base_url: str = "", timeout: float = 10.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=timeout, verify=tls(), limits=LIMITS)


def get_agent_stt(s: Settings) -> STTProvider:
    normal = get_stt(s)
    if type(normal) is SarvamSTT:
        return SarvamSTT(settings=s, client=http_client(s.sarvam_base_url))
    return normal


def get_agent_llm(s: Settings) -> Any | None:
    """The configured LLM with a connection that lives as long as the call, or None when its
    key is not set (the engine then decides what to answer)."""
    return get_llm(s, lambda: httpx.AsyncHTTPTransport(verify=tls(), limits=LIMITS)) or None
