"""Audio of the fixed lines, kept on disk between calls. OWNER: Role A.

Every call says the same greeting, handoff and holding lines. Once made they play at once, are
not paid for again, and can still be heard while text-to-speech is down. Only lines in
``fixed_lines()`` are ever stored: never a reply, so nothing about a patient. The files live in
the container's temp folder and go with it.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import tempfile
from functools import lru_cache
from pathlib import Path

from anshin_core.config import Settings
from anshin_core.prompts import load_holding_line
from anshin_core.speech.sarvam_tts import PACE
from anshin_core.speech.tts_base import AudioChunk

from .lines import LINES, ONE_MOMENT

log = logging.getLogger("anshin.speaker")
SHARED_LINES = (
    "greeting",
    "language_menu",
    "language_switched",
    "nurse_transfer",
    "front_desk",
    "waiting_nurse_voice_1",
    "waiting_nurse_voice_2",
    "one_moment",
    "checking_timings",
    "booking",
    "keypad_person",
    "engine_not_ready",
    "front_desk_callback",
)


@lru_cache
def fixed_lines() -> frozenset[str]:
    out = {text for texts in LINES.values() for text in texts.values()}
    out |= {text for texts in ONE_MOMENT.values() for text in texts}
    out |= {load_holding_line(k, lang) for k in SHARED_LINES for lang in ("kn", "hi", "en")}
    return frozenset(text.strip() for text in out)


class LineCache:
    def __init__(self, s: Settings, folder: Path | None = None) -> None:
        self.folder = folder or Path(tempfile.gettempdir()) / "anshin-lines"
        self.rate = s.sarvam_tts_sample_rate
        #: another voice, speed or rate is another file
        self.voice = f"{s.sarvam_tts_model}|{s.sarvam_tts_speaker}|{self.rate}"

    def _path(self, text: str, lang: str, style: str) -> Path:
        name = f"{self.voice}|{PACE.get(style)}|{lang}|{text}"
        return self.folder / f"{hashlib.sha256(name.encode()).hexdigest()[:32]}.pcm"

    def load(self, text: str, lang: str, style: str) -> list[AudioChunk] | None:
        if text not in fixed_lines():
            return None
        try:
            pcm = self._path(text, lang, style).read_bytes()
        except OSError:
            return None
        if not pcm or len(pcm) % 2:
            return None
        return [AudioChunk(pcm=pcm, sample_rate=self.rate, is_last=True)]

    def save(self, text: str, lang: str, style: str, chunks: list[AudioChunk]) -> None:
        pcm = b"".join(c.pcm for c in chunks)
        if text not in fixed_lines() or not pcm:
            return
        if any(c.sample_rate != self.rate for c in chunks):
            return
        path = self._path(text, lang, style)
        part = path.with_suffix(f".{os.getpid()}")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part.write_bytes(pcm)
            os.replace(part, path)  # another call never sees half a file
        except OSError as exc:  # only an optimisation
            log.warning("could not keep a fixed line: %s", exc)
            with contextlib.suppress(OSError):
                part.unlink()
