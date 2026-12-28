"""TTS eval on Sarvam: how soon a sentence starts, and are all its words there?

Runs in the agent container, with the stack up:
    docker compose exec -T agent python - < services/agent/eval/tts_eval.py
Every sentence is made twice (normal request and HTTP stream), then Sarvam's speech-to-text
writes down what it hears. "Words heard" shows lost or garbled words; it is not a measure of how
natural the voice is, which only a person can judge. ROUNDS=2 repeats it. All requests are paid
(10 sentences x 2 x ROUNDS, and as many transcripts).
"""

from __future__ import annotations

import asyncio
import math
import os
import sys
import time
import unicodedata

from agent.net import http_client
from agent.streaming_tts import StreamingTTS
from anshin_core.config import get_settings
from anshin_core.speech import SarvamSTT, SarvamTTS

TEXTS = {
    "kn": [
        "ನಿಮ್ಮ ಅಮ್ಮನವರ ಜನ್ಮ ದಿನಾಂಕ ಹೇಳ್ತೀರಾ?",
        "ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಡಾಕ್ಟರ್ ಅನನ್ಯ ರಾವ್ ಅವರ ಬಳಿ ಸಮಯ ಇದೆ, ಆಗುತ್ತಾ?",
        "ನಮ್ಮ ಡ್ಯೂಟಿ ನರ್ಸ್ ಈಗ ನಿಮ್ಮ ಜೊತೆ ಮಾತನಾಡುತ್ತಾರೆ. ದಯವಿಟ್ಟು ಹಾಗೇ ಇರಿ.",
        "ಸರಿ.",
    ],
    "hi": [
        "आपकी जन्म तारीख क्या है?",
        "कल सुबह डॉक्टर अनन्या राव के पास समय है, क्या यह ठीक रहेगा?",
        "कृपया लाइन पर बने रहें।",
    ],
    "en": [
        "What is your date of birth?",
        "Doctor Ananya Rao has a slot tomorrow morning, does that work?",
        "Please stay on the line.",
    ],
}


def words(text: str) -> list[str]:
    text = "".join(" " if unicodedata.category(c)[0] == "P" else c for c in text.lower())
    return text.split()


def nearest(values: list[float], q: float) -> str:
    ordered = sorted(values)
    return f"{ordered[max(0, math.ceil(q * len(ordered)) - 1)] * 1000:.0f}" if ordered else "-"


async def main() -> int:
    s = get_settings()
    if not s.sarvam_api_key:
        print("Key not set: SARVAM")
        return 1
    client = http_client(s.sarvam_base_url)
    normal = SarvamTTS(settings=s, client=client)
    stream = StreamingTTS(normal, s, client)
    stt = SarvamSTT(settings=s, client=client)
    failed = 0
    print("| language | way | sentences | first audio p50 ms | p95 ms | words heard |")
    print("|---|---|---|---|---|---|")
    await normal.audio("Hello.", lang="en")  # open the connection first, as in a call
    for lang, texts in TEXTS.items():
        for way in ("normal", "stream"):
            first, right, total = [], 0, 0
            for text in texts * int(os.getenv("ROUNDS") or 1):
                t0, pcm = time.perf_counter(), b""
                try:
                    if way == "normal":
                        pcm, _ = await normal.audio(text, lang=lang)
                        first.append(time.perf_counter() - t0)
                    else:
                        async for part in stream._stream(text, lang, "normal"):
                            if not pcm:
                                first.append(time.perf_counter() - t0)
                            pcm += part
                    heard = words((await stt.transcribe(pcm, lang=lang)).text)
                except Exception as exc:  # noqa: BLE001 - count it, keep going
                    failed += 1
                    print(f"FAILED {lang} {way}: {exc!r}", file=sys.stderr)
                    continue
                total += len(words(text))
                right += sum(w in heard for w in words(text))
            share = f"{right}/{total}" if total else "-"
            print(
                f"| {lang} | {way} | {len(first)} | {nearest(first, 0.5)} | {nearest(first, 0.95)}"
                f" | {share} |"
            )
    if failed:
        print(f"\n{failed} request(s) FAILED: the table leaves them out.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
