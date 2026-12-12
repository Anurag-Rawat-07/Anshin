"""Settings for every Python service.

Every value has a safe default so the stack boots with no ``.env``. Features that need a
secret report themselves through :func:`key_status`; nothing may crash because a key is
missing (hard requirement #3).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # --- LLM ---
    llm_provider: Literal["gemini", "openai_compatible"] = "gemini"
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    llm_model: str = "gemini-3.5-flash-lite"
    # No LLM key: answer from the rule-based demo script (llm/scripted.py) instead of
    # "Key not set". Its proposals still go through the guards. false -> listen-only.
    demo_script: bool = True

    # --- Speech: the local service was removed (tag whisper-local); task A-01 adds Sarvam ---
    speech_url: str = "http://speech:8001"
    whisper_model: str = "small"  # hi/en + first-utterance language detection
    whisper_model_kn: str = "vasista22/whisper-kannada-small"  # Kannada fine-tune
    whisper_fallback_model: str = "tiny"  # "none" -> straight to keypad
    whisper_fallback_model_kn: str = "vasista22/whisper-kannada-tiny"
    tts_engine: str = "syspin"  # syspin (female voices) | mms | indic_parler

    # --- WhatsApp (real Meta Cloud API; simulator when empty) ---
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""

    # --- Infra ---
    livekit_url: str = "ws://livekit:7880"
    livekit_api_key: str = "devkey"
    livekit_api_secret: str = "secret"
    database_url: str = "postgresql+asyncpg://anshin:anshin@postgres:5432/anshin"
    redis_url: str = "redis://redis:6379/0"
    fhir_base_url: str = "http://api:8000/mock/fhir"
    abha_base_url: str = "http://api:8000/mock/abha"
    queue_base_url: str = "http://api:8000/mock/queue"
    sms_base_url: str = "http://api:8000/mock/sms"
    paging_base_url: str = "http://api:8000/mock/paging"
    safety_url: str = "http://safety:8100"
    api_internal_url: str = "http://api:8000"
    enable_emotion2vec: bool = False
    data_dir: str = "/data"

    # --- Tenancy / identity ---
    hospital_id: str = "hsp_blr_demo"
    # Dev-only salt for hashing phone numbers. Not a secret in the demo; see FUTURE_SCOPE (KMS).
    identity_hash_salt: str = "anshin-dev-salt"

    # --- Timeouts (ms) from the failure table ---
    # STT: added on top of the measured Whisper time for the utterance (speech/whisper_stt.py)
    stt_timeout_ms: int = 800
    tts_timeout_ms: int = 8000
    stt_partial_interval_ms: int = 1000
    llm_first_token_timeout_ms: int = 1200  # holding line only (DECISIONS #27)
    llm_hard_timeout_ms: int = 6000  # no first token by then -> retry once, then callback
    llm_http_timeout_ms: int = 15000  # connect / gap between stream chunks
    slow_tool_holding_line_ms: int = 700
    safety_timeout_ms: int = 150
    #: a classifier HIGH below this probability counts as MEDIUM (no nurse handoff)
    safety_high_min_score: float = 0.5
    fhir_timeout_ms: int = 2000
    engine_store_timeout_ms: int = 3000
    # RAG (A3.4): local embeddings, cosine similarity cut-off for an approved passage
    embed_cache_dir: str = "/models/embed"
    rag_min_score: float = 0.80  # agent -> api /internal/engine (A2.2)
    booking_max_failures: int = 2

    # --- Journey follow-ups (A5.1): the api's clock for reminders / visit day / medicines
    journey_scheduler_enabled: bool = True
    journey_scheduler_interval_s: int = 60

    # --- Latency budget ---
    latency_target_ms: int = 1100
    latency_budget_ms: int = 1500


@lru_cache
def get_settings() -> Settings:
    return Settings()


class KeyStatus(BaseModel):
    """One row of the "key set / not set" table shown in the dashboard header."""

    name: str  # LLM | WHATSAPP (speech is local and needs no key; see speech.health)
    set: bool
    env: list[str]  # env vars that satisfy it
    feature: str  # what stops working without it
    fallback: str  # what the demo does instead


def key_status(settings: Settings | None = None) -> dict[str, KeyStatus]:
    """Report which secret-backed features are configured. Never raises."""
    s = settings or get_settings()
    if s.llm_provider == "openai_compatible":
        llm_set = bool(s.openai_compatible_api_key and s.openai_compatible_base_url)
        llm_env = ["OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_API_KEY"]
    else:
        llm_set = bool(s.gemini_api_key)
        llm_env = ["GEMINI_API_KEY"]
    return {
        "LLM": KeyStatus(
            name="LLM",
            set=llm_set,
            env=llm_env,
            feature="Agent replies and tool proposals",
            fallback=(
                "The demo script answers instead: booking, moving a visit, tokens and OPD "
                "timings, through the same checks as the real model"
                if s.demo_script
                else (
                    "Calls still connect: Anshin transcribes the caller and says its key is "
                    "not set"
                )
            ),
        ),
        "WHATSAPP": KeyStatus(
            name="WHATSAPP",
            set=bool(s.whatsapp_token and s.whatsapp_phone_number_id),
            env=["WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"],
            feature="Real WhatsApp Cloud API delivery",
            fallback="Simulated WhatsApp inbox at /whatsapp",
        ),
    }


def missing_keys(settings: Settings | None = None) -> list[str]:
    """Names (LLM, WHATSAPP) of keys that are not set."""
    return [k for k, v in key_status(settings).items() if not v.set]
