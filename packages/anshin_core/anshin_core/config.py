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
    #: asked too when the model has said nothing after LLM_BACKUP_AFTER_MS, or fails; the first
    #: answer counts (llm/backup.py). Only with LLM_PROVIDER=gemini; empty = off
    llm_backup_model: str = "gemini-3.1-flash-lite"
    llm_backup_after_ms: int = 1200
    # No LLM key: answer from the rule-based demo script (llm/scripted.py) instead of
    # "Key not set". Its proposals still go through the guards. false -> listen-only.
    demo_script: bool = True

    # --- Speech: Sarvam (Saaras STT, Bulbul TTS), task A-01. No key -> voice "down". ---
    speech_provider: str = "sarvam"  # the only provider; the local one is at tag whisper-local
    sarvam_api_key: str = ""
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "transcribe"  # transcribe | codemix | verbatim | translit
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_tts_speaker: str = "ishita"  # one voice for kn/hi/en; must match the TTS model
    sarvam_tts_sample_rate: int = 16000  # the agent plays 16 kHz

    # --- WhatsApp (real Meta Cloud API; simulator when empty) ---
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""  # checks that a webhook comes from Meta; empty refuses all
    whatsapp_verify_token: str = ""  # any random string, the same as in Meta's dashboard
    # WhatsApp calls through LiveKit Cloud's WhatsApp connector (api: app/whatsapp_calls.py)
    whatsapp_connector_enabled: bool = False
    whatsapp_cloud_api_version: str = "27.0"  # the connector supports 23.0 to 27.0
    whatsapp_graph_url: str = "https://graph.facebook.com"  # a fake Meta in the tests
    whatsapp_timeout_ms: int = 5000
    # Name of the approved template for a booking confirmation outside the 24-hour window.
    # Empty: Meta refuses those, and they go by SMS
    whatsapp_booking_template: str = ""
    # Demo patients who get a real phone: "pat_ravi=91XXXXXXXXXX,pat_lakshmi=91XXXXXXXXXX"
    demo_phone_map: str = ""
    wa_call_bridge_shared_secret: str = ""  # only for the unused services/wa_call_bridge

    # --- Infra ---
    livekit_url: str = "ws://livekit:7880"
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    database_url: str = "postgresql+asyncpg://anshin:anshin@postgres:5432/anshin"
    redis_url: str = "redis://redis:6379/0"
    fhir_base_url: str = "http://api:8000/mock/fhir"
    abha_base_url: str = "http://api:8000/mock/abha"
    queue_base_url: str = "http://api:8000/mock/queue"
    billing_base_url: str = "http://api:8000/mock/billing"
    sms_base_url: str = "http://api:8000/mock/sms"
    paging_base_url: str = "http://api:8000/mock/paging"
    safety_url: str = "http://safety:8100"
    api_internal_url: str = "http://api:8000"
    enable_emotion2vec: bool = False
    data_dir: str = "/data"

    # --- Tenancy / identity ---
    hospital_id: str = "hsp_blr_demo"
    # Not a secret: it is in the public repo. PII_KEY is what protects the hashes.
    identity_hash_salt: str = "anshin-dev-salt"
    # Encrypts patient data in the database and keys the hashes (identity/hashing.py, the api's
    # db/crypto.py). At least 32 characters. Losing it loses the data.
    pii_key: str = ""

    # --- Timeouts (ms) from the failure table ---
    # STT: one Sarvam request per utterance; on timeout or error -> keypad, then callback
    sarvam_stt_timeout_ms: int = 4000
    tts_timeout_ms: int = 8000  # one Sarvam TTS request per sentence
    # Live captions re-transcribe the growing utterance; each one is a paid Sarvam request,
    # so 0 = off (final captions still show). 2500 = one partial every 2.5 s.
    stt_partial_interval_ms: int = 0
    llm_first_token_timeout_ms: int = 1200  # holding line only (DECISIONS #27)
    llm_hard_timeout_ms: int = 6000  # no first token by then -> retry once, then callback
    llm_http_timeout_ms: int = 15000  # connect / gap between stream chunks
    slow_tool_holding_line_ms: int = 700
    safety_timeout_ms: int = 150
    #: a classifier HIGH below this probability counts as MEDIUM (no nurse handoff)
    safety_high_min_score: float = 0.5
    fhir_timeout_ms: int = 2000
    abha_timeout_ms: int = 5000
    engine_store_timeout_ms: int = 3000
    # RAG (A3.4): local embeddings, cosine similarity cut-off for an approved passage
    embed_cache_dir: str = "/models/embed"
    rag_min_score: float = 0.80  # agent -> api /internal/engine (A2.2)
    booking_max_failures: int = 2
    # Voice: nobody from staff joins a handed-over call within this -> tell the caller, callback
    staff_wait_s: int = 45
    # Handoff ladder (B-07), seconds after an urgent case opens: the nurse is rung at 0, then
    # the backup, then an urgent callback opens. REPEAT = ring again until somebody comes;
    # GRACE = the time "I'll take this" gives a nurse to join the call.
    handoff_backup_s: int = 20
    handoff_callback_s: int = 40
    handoff_repeat_s: int = 20
    handoff_grace_s: int = 15
    # Silence that ends the caller's turn. Shorter answers sooner but cuts off slow speakers.
    vad_min_silence_ms: int = 550

    # --- Journey follow-ups (A5.1): the api's clock for reminders / visit day / medicines
    journey_scheduler_enabled: bool = True
    journey_scheduler_interval_s: int = 60

    # --- Latency budget ---
    latency_target_ms: int = 1100
    latency_budget_ms: int = 1500

    @property
    def pii_key_set(self) -> bool:
        return len(self.pii_key) >= 32


@lru_cache
def get_settings() -> Settings:
    return Settings()


class KeyStatus(BaseModel):
    """One row of the "key set / not set" table shown in the dashboard header."""

    name: str  # LLM | WHATSAPP | SARVAM | PII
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
        "SARVAM": KeyStatus(
            name="SARVAM",
            set=bool(s.sarvam_api_key),
            env=["SARVAM_API_KEY"],
            feature="Voice calls: speech-to-text and text-to-speech (Sarvam)",
            fallback=(
                "Calls connect, but Anshin cannot hear or speak. WhatsApp, the dashboard and "
                "the patient app work"
            ),
        ),
        "PII": KeyStatus(
            name="PII",
            set=s.pii_key_set,
            env=["PII_KEY"],
            feature="Encryption of patient data in the database",
            fallback="Everything works, but patient data is stored as plain text",
        ),
    }


def missing_keys(settings: Settings | None = None) -> list[str]:
    """Names (LLM, WHATSAPP, SARVAM, PII) of keys that are not set."""
    return [k for k, v in key_status(settings).items() if not v.set]


def livekit_client_url(settings: Settings | None = None) -> str | None:
    """The LiveKit URL a *browser* should connect to (task A-02).

    A LiveKit Cloud URL (``wss://<project>.livekit.cloud``) works from anywhere, so the api
    hands it to the web app and the web build needs no rebuild when the project changes.
    The local dev server's ``ws://livekit:7880`` is a Docker hostname a browser cannot
    resolve, so it returns ``None`` and the web app falls back to its own
    ``NEXT_PUBLIC_LIVEKIT_URL`` (``ws://localhost:7880``).
    """
    s = settings or get_settings()
    url = s.livekit_url.strip()
    return url if url.startswith("wss://") else None
