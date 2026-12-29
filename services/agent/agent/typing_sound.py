"""A soft typing sound while Anshin waits for an answer, so the line never sounds dead.

The recording comes with LiveKit Agents (by Anton, freesound.org/s/137, CC BY 4.0). If it cannot be
read there is no sound, and nothing else changes.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

log = logging.getLogger("anshin.typing")
VOLUME = 0.6
_ready: dict[int, bytes] = {}


async def typing_sound(sample_rate: int) -> bytes:
    """16-bit mono, read once per process."""
    if sample_rate not in _ready:
        try:
            import livekit.agents
            from livekit.agents.utils.audio import audio_frames_from_file

            path = Path(livekit.agents.__file__).parent / "resources" / "keyboard-typing.ogg"
            frames = audio_frames_from_file(str(path), sample_rate=sample_rate, num_channels=1)
            pcm = b"".join([bytes(f.data) async for f in frames])
            quiet = np.frombuffer(pcm, dtype=np.int16) * VOLUME
            _ready[sample_rate] = quiet.astype(np.int16).tobytes()
        except Exception as exc:  # noqa: BLE001 - only a nicety
            log.warning("no typing sound: %r", exc)
            _ready[sample_rate] = b""
    return _ready[sample_rate]
