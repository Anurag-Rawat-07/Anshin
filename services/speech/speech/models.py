"""Model registry: loads Whisper + TTS models in a background thread.

The HTTP server starts immediately; /health reports ``loading`` until the required models
are ready. Failed downloads/conversions are retried every 30 s.

Whisper routing by language (the caller's language is fixed per call by the agent):
  kn       -> WHISPER_MODEL_KN (Kannada fine-tune, converted to CT2 int8 on first start)
  hi / en  -> WHISPER_MODEL (stock)
  auto     -> detect with WHISPER_MODEL, then route (first utterance of a call only)
``model=fallback`` uses WHISPER_FALLBACK_MODEL_KN / WHISPER_FALLBACK_MODEL the same way.

TTS (Anshin's voice is a woman's in all three languages):
  syspin (default) -> SYSPIN female VITS voices (speech/syspin.py). If one cannot load
                      (no network on first start), that language falls back to MMS-TTS.
  mms              -> MMS-TTS (male voices; one per language)
  indic_parler     -> Indic Parler-TTS, gated (needs a Hugging Face login), MMS as fallback
Every engine reads text prepared by speech/tts_text.py (numbers as words, Latin words in
the voice's own script).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import syspin
from .convert import ensure_ct2
from .tts_text import prepare

log = logging.getLogger("anshin.speech")

MODELS_DIR = os.getenv("MODELS_DIR", "/models")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
WHISPER_FALLBACK_MODEL = os.getenv("WHISPER_FALLBACK_MODEL", "tiny")
WHISPER_MODEL_KN = os.getenv("WHISPER_MODEL_KN", "vasista22/whisper-kannada-small")
WHISPER_FALLBACK_MODEL_KN = os.getenv("WHISPER_FALLBACK_MODEL_KN", "vasista22/whisper-kannada-tiny")
TTS_ENGINE = os.getenv("TTS_ENGINE", "syspin")  # syspin | mms | indic_parler
CPU_THREADS = int(os.getenv("WHISPER_CPU_THREADS", "0"))  # 0 = ctranslate2 default

MMS_VOICES = {
    "kn": "facebook/mms-tts-kan",
    "hi": "facebook/mms-tts-hin",
    "en": "facebook/mms-tts-eng",
}
PARLER_MODEL = "ai4bharat/indic-parler-tts"
RETRY_S = 30
# Indic scripts tokenise into many byte-level tokens; this cap still bounds runaway loops.
MAX_TOKENS_PER_AUDIO_S = 40
LANGS = ("kn", "hi", "en")


def _enabled(model_id: str) -> bool:
    return bool(model_id) and model_id != "none"


def route(language: str | None, which: str) -> str:
    """Model id for a language ("kn"/"hi"/"en") and role ("primary"/"fallback")."""
    if language == "kn":
        return WHISPER_MODEL_KN if which == "primary" else WHISPER_FALLBACK_MODEL_KN
    return WHISPER_MODEL if which == "primary" else WHISPER_FALLBACK_MODEL


@dataclass
class TTSVoice:
    model: Any
    tokenizer: Any
    sample_rate: int
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class Registry:
    states: dict[str, str] = field(default_factory=dict)  # name -> pending|loading|ready|error
    whisper: dict[str, Any] = field(default_factory=dict)  # model id -> WhisperModel
    whisper_locks: dict[str, threading.Lock] = field(default_factory=dict)
    mms: dict[str, TTSVoice] = field(default_factory=dict)
    syspin: dict[str, syspin.SyspinVoice] = field(default_factory=dict)
    parler: dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)

    # ------------------------------------------------------------------ status
    @property
    def required(self) -> list[str]:
        names = [f"whisper:{WHISPER_MODEL}", f"whisper:{WHISPER_MODEL_KN}"]
        if TTS_ENGINE == "syspin":
            voices = [f"tts:{syspin.model_name(lang)}" for lang in LANGS]
        else:
            voices = [f"tts:{v}" for v in MMS_VOICES.values()]
        return [*dict.fromkeys(names), *voices]

    def can_speak(self, lang: str) -> bool:
        return lang in self.syspin or lang in self.mms or bool(self.parler)

    @property
    def ready(self) -> bool:
        whisper = [n for n in self.required if n.startswith("whisper:")]
        return all(self.states.get(n) == "ready" for n in whisper) and all(
            self.can_speak(lang) for lang in LANGS
        )

    def health(self) -> dict:
        return {
            "status": "ready" if self.ready else "loading",
            "models": dict(self.states),
            "whisper_model": WHISPER_MODEL,
            "whisper_model_kn": WHISPER_MODEL_KN,
            "whisper_fallback_model": (
                WHISPER_FALLBACK_MODEL if _enabled(WHISPER_FALLBACK_MODEL) else None
            ),
            "whisper_fallback_model_kn": (
                WHISPER_FALLBACK_MODEL_KN if _enabled(WHISPER_FALLBACK_MODEL_KN) else None
            ),
            "tts_engine": TTS_ENGINE,
            "uptime_s": int(time.time() - self.started_at),
        }

    def has_model(self, model_id: str) -> bool:
        return model_id in self.whisper

    # ----------------------------------------------------------------- loading
    def start(self) -> None:
        names = list(self.required)
        for m in (WHISPER_FALLBACK_MODEL, WHISPER_FALLBACK_MODEL_KN):
            if _enabled(m):
                names.append(f"whisper:{m}")
        if TTS_ENGINE == "indic_parler":
            names.append(f"tts:{PARLER_MODEL}")
        for n in dict.fromkeys(names):
            self.states.setdefault(n, "pending")
        threading.Thread(target=self._load_loop, daemon=True).start()

    def _load_loop(self) -> None:
        while True:
            for name in [n for n, s in self.states.items() if s != "ready"]:
                self.states[name] = "loading"
                t0 = time.time()
                try:
                    self._load(name)
                    self.states[name] = "ready"
                    log.info("loaded %s in %.1fs", name, time.time() - t0)
                except Exception as exc:  # noqa: BLE001 - keep serving, retry later
                    self.states[name] = f"error: {exc}"[:300]
                    log.warning("could not load %s: %s", name, exc)
                    self._fallback_for(name)
            if all(s == "ready" for s in self.states.values()):
                return
            time.sleep(RETRY_S)

    def _fallback_for(self, name: str) -> None:
        """A SYSPIN voice that cannot load: speak that language with MMS meanwhile (the
        loop keeps retrying SYSPIN and prefers it once it loads)."""
        for lang in LANGS:
            if name == f"tts:{syspin.model_name(lang)}":
                self.states.setdefault(f"tts:{MMS_VOICES[lang]}", "pending")

    def _load(self, name: str) -> None:
        kind, model_id = name.split(":", 1)
        if kind == "tts" and model_id.startswith("SYSPIN/"):
            lang = next(k for k in LANGS if syspin.model_name(k) == model_id)
            self.syspin[lang] = syspin.SyspinVoice.load(lang, syspin.cache_dir(MODELS_DIR))
        elif kind == "whisper":
            from faster_whisper import WhisperModel

            self.whisper[model_id] = WhisperModel(
                ensure_ct2(model_id),
                device="cpu",
                compute_type="int8",
                cpu_threads=CPU_THREADS,
                download_root=os.path.join(MODELS_DIR, "whisper"),
            )
            self.whisper_locks[model_id] = threading.Lock()
        elif model_id == PARLER_MODEL:
            try:
                from parler_tts import ParlerTTSForConditionalGeneration
            except ImportError as exc:
                raise RuntimeError(
                    "parler_tts not installed (build with --build-arg INSTALL_PARLER=true); "
                    "using MMS-TTS"
                ) from exc
            from transformers import AutoTokenizer

            model = ParlerTTSForConditionalGeneration.from_pretrained(PARLER_MODEL).eval()
            self.parler = {
                "model": model,
                "tokenizer": AutoTokenizer.from_pretrained(PARLER_MODEL),
                "desc_tokenizer": AutoTokenizer.from_pretrained(
                    model.config.text_encoder._name_or_path
                ),
                "sample_rate": model.config.sampling_rate,
                "lock": threading.Lock(),
            }
        else:
            from transformers import AutoTokenizer, VitsModel

            lang = next(k for k, v in MMS_VOICES.items() if v == model_id)
            model = VitsModel.from_pretrained(model_id).eval()
            self.mms[lang] = TTSVoice(
                model=model,
                tokenizer=AutoTokenizer.from_pretrained(model_id),
                sample_rate=model.config.sampling_rate,
            )

    # ------------------------------------------------------------------- infer
    def detect(self, audio: np.ndarray) -> tuple[str, float]:
        """Language of an utterance among kn/hi/en, using the stock model.

        Used once per call. Whisper picks among ~100 languages and often calls Kannada
        Sinhala or Telugu, so only our three languages compete (probabilities renormalised).
        """
        model = self.whisper.get(WHISPER_MODEL)
        if model is None:
            raise LookupError(f"whisper {WHISPER_MODEL} not loaded")
        with self.whisper_locks[WHISPER_MODEL]:
            _, _, all_probs = model.detect_language(audio)
        ours = {lang: p for lang, p in all_probs if lang in LANGS}
        total = sum(ours.values()) or 1.0
        lang = max(ours, key=ours.get) if ours else "kn"
        return lang, ours.get(lang, 0.0) / total

    def transcribe(
        self, audio: np.ndarray, language: str | None, which: str, model_id: str | None = None
    ) -> dict:
        """Greedy, single pass, bounded decode with a fixed language.

        ``language=None`` (auto) detects first and then routes to that language's model.
        ``model_id`` forces a specific loaded model (evaluation / debugging).
        No temperature-fallback retries (they turned bad Kannada audio into 30 s of
        decoding) and a token cap per second of audio; Devanagari->Kannada and repetition
        trimming stay on as safety nets (text_fix.py).
        """
        from .text_fix import fix

        detected_prob = None
        if language is None:
            language, detected_prob = self.detect(audio)
        model_id = model_id or route(language if language in LANGS else None, which)
        model = self.whisper.get(model_id)
        if model is None:
            raise LookupError(f"whisper {model_id} not loaded")
        audio_s = len(audio) / 16000
        with self.whisper_locks[model_id]:
            segments, info = model.transcribe(
                audio,
                language=language,
                task="transcribe",
                beam_size=1,
                temperature=0.0,
                compression_ratio_threshold=None,
                log_prob_threshold=None,
                condition_on_previous_text=False,
                without_timestamps=True,
                vad_filter=False,
                max_new_tokens=int(audio_s * MAX_TOKENS_PER_AUDIO_S) + 20,
            )
            raw = " ".join(s.text.strip() for s in segments).strip()
        text, flags = fix(raw, language)
        return {
            "text": text,
            "language": language,
            "language_probability": round(
                float(detected_prob if detected_prob is not None else info.language_probability),
                3,
            ),
            "detected": detected_prob is not None,
            "model": model_id,
            **flags,
        }

    def synthesize(self, text: str, lang: str, speaking_rate: float) -> tuple[np.ndarray, int, str]:
        """Returns (float32 waveform, sample_rate, engine used)."""
        import torch

        text = prepare(text, lang)
        if TTS_ENGINE == "syspin" and lang in self.syspin:
            voice = self.syspin[lang]
            return voice.synthesize(text, speaking_rate), voice.sample_rate, "syspin"
        if TTS_ENGINE == "indic_parler" and self.parler:
            p = self.parler
            pace = "slightly slow, calm" if speaking_rate < 1 else "moderate"
            desc = (
                f"A female speaker speaks in a clear, warm voice at a {pace} pace. "
                "The recording is very clear with no background noise."
            )
            with p["lock"], torch.no_grad():
                wav = p["model"].generate(
                    input_ids=p["desc_tokenizer"](desc, return_tensors="pt").input_ids,
                    prompt_input_ids=p["tokenizer"](text, return_tensors="pt").input_ids,
                )
            return wav.cpu().numpy().squeeze().astype(np.float32), p["sample_rate"], "indic_parler"

        voice = self.mms.get(lang)
        if voice is None:
            raise LookupError(f"TTS voice for '{lang}' not loaded")
        with voice.lock, torch.no_grad():
            if getattr(voice.tokenizer, "is_uroman", False):
                import uroman

                text = uroman.Uroman().romanize_string(text)
            inputs = voice.tokenizer(text, return_tensors="pt")
            voice.model.speaking_rate = speaking_rate
            wav = voice.model(**inputs).waveform[0].numpy()
        return wav.astype(np.float32), voice.sample_rate, "mms"


registry = Registry()
