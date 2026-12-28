"""One call with sound: a synthetic caller talks to the real voice agent in a real LiveKit room.
Runs in the agent image (``run_audio.sh``): ``python audio.py <scenario id> <folder>``.

The caller is Sarvam's voice, made once per line and kept in ``voices/``. The room, the timing and
the keypad come from the voice agent's own test caller (``services/agent/eval/campaign``).
Writes ``<id>.call.json``; ``world.py after`` adds what the database says.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), "/app", "/app/eval/campaign", "/app/scripts"]
from anshin_core.speech import SarvamTTS  # noqa: E402
from call_smoke import FRAME, SR, _loud, _wav  # noqa: E402
from livekit import rtc  # noqa: E402
from mixer import Environment  # noqa: E402
from run_call import KEYS, Person, log, quiet, talk, tokens  # noqa: E402
from scenarios import load  # noqa: E402

VOICES = HERE / "voices"
CALLER, OTHER = "ritu", "rahul"  # not the voice that Anshin has
OTHER_SAYS = [
    "ರೀ, ಮನೆ ಕೀ ಎಲ್ಲಿಟ್ಟಿದ್ದೀರಾ? ಸಂಜೆ ಮಾರ್ಕೆಟ್‌ಗೆ ಹೋಗ್ಬೇಕು, ತರಕಾರಿ ತರ್ಬೇಕು.",
    "ಬಸ್ ಎಷ್ಟು ಹೊತ್ತಿಗೆ ಬರುತ್ತೆ ಅಂತ ಕೇಳಿದ್ಯಾ? ಮಳೆ ಬರೋ ಹಾಗಿದೆ, ಛತ್ರಿ ತಗೊಂಡ್ ಬಂದಿದ್ದೀಯಾ?",
]
HALL_SAYS = [
    ("hi", "अगला नंबर किसका है? पर्ची दिखाइए, उधर लाइन में लग जाइए।"),
    ("en", "Token forty two, please go to the second counter with your file."),
    ("hi", "अरे सुनो, चाय ले आना, और गाड़ी की चाबी कहाँ है?"),
]


async def voice(lang: str, text: str, speaker: str = CALLER, *, slow: bool = False) -> np.ndarray:
    style = "calm" if slow else "normal"
    name = hashlib.sha1(f"{speaker}|{style}|{lang}|{text}".encode()).hexdigest()[:16]
    path = VOICES / f"{name}.wav"
    if not path.exists():
        tts = SarvamTTS()
        tts.speaker = speaker
        try:
            data = await tts.wav(text, lang=lang, style=style)
        finally:
            await tts.aclose()
        VOICES.mkdir(exist_ok=True)
        path.write_bytes(data)
    return _wav(path.read_bytes())


async def environment(name: str) -> Environment:
    others = []
    if name in ("second-person", "busy-hall"):
        others = [await voice("kn", t, OTHER) for t in OTHER_SAYS]
    if name == "busy-hall":
        others += [await voice(lang, t, OTHER) for lang, t in HALL_SAYS]
    return Environment(name, others)


class Caller(Person):
    """The test caller, but everything goes through the environment first."""

    def __init__(self, env: Environment) -> None:
        super().__init__("caller")
        self.env = env

    async def _send(self, part: np.ndarray) -> None:
        data = self.env.mic(part).tobytes()
        await self.source.capture_frame(rtc.AudioFrame(data, SR, 1, FRAME))

    async def _mic(self) -> None:
        silence = np.zeros(FRAME, dtype=np.int16)
        while True:
            if self._line.empty():
                await self._send(silence)
                continue
            samples, done = self._line.get_nowait()
            parts = samples[: len(samples) // FRAME * FRAME].reshape(-1, FRAME)
            # the last word, from the clean speech: noise is always loud
            gain = 3000 / max(1.0, float(np.abs(samples.astype(np.int32)).max()))
            last = max((i for i, p in enumerate(parts) if _loud(p * gain)), default=0)
            ended = time.monotonic()
            for i, part in enumerate(parts):
                await self._send(part)
                if i == last:
                    ended = time.monotonic() + self.source.queued_duration
            done.set_result(ended)


async def main() -> None:
    scenario_id, folder = sys.argv[1], Path(sys.argv[2])
    case = next(c for c in load(HERE / "audio") if c["id"] == scenario_id)
    env = await environment(case["environment"])
    slow = case["environment"] == "slow-soft"
    lang = case["language"]
    spoken = [(t, env.line(await voice(lang, t, slow=slow))) for t in case["turns"]]
    # the interrupting caller says the second line into the answer to the first
    over = {1} if case["environment"] == "interrupting" else set()
    script = {
        "lang": lang,
        "channel": "browser",
        "caller": case["caller"],
        "turns": [{"say": t, "over": i in over} for i, t in enumerate(case["turns"])],
    }
    out = {"connected": False, "turns": [], "problems": [], "notes": []}
    me = Caller(env)
    url, room, token = await tokens(script)
    out["room"] = room
    try:
        began = time.monotonic()
        await me.join(url, token)
        log(f"{case['id']}: {case['title']}, in {room}")
        if await quiet(me, 2.0, 25):
            out["connected"] = True
            out["notes"].append(f"greeting after {me.ear('agent').spans[0][0] - began:.1f} s")
        else:  # a real caller would wait a little and then speak anyway
            out["problems"].append("no greeting in 25 s")
        await me.room.local_participant.publish_data(
            json.dumps({"digit": KEYS[lang], "language": True}), reliable=True, topic="dtmf"
        )
        await asyncio.sleep(1.5)
        if out["connected"]:
            await quiet(me, 2.0, 20)
        await talk(script, me, room, out, spoken)
    except Exception as exc:  # noqa: BLE001 - a broken call is a result too
        out["problems"].append(f"{type(exc).__name__}: {exc}"[:200])
    finally:
        await me.leave()
    await asyncio.sleep(4)  # the agent writes its last events
    path = folder / f"{scenario_id}.call.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log("; ".join(out["problems"]) or "call finished")


if __name__ == "__main__":
    asyncio.run(main())
