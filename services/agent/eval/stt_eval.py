"""STT eval on Sarvam: CER/WER and seconds per clip on data/eval_audio/<lang>/*.wav.

Runs inside the api container (it has anshin_core, SARVAM_API_KEY and /data) and calls
``SarvamSTT`` exactly as the agent does: one request per clip, the language fixed per
directory. Use ``make stt-eval``. Environment knobs:
  MODELS="saaras:v4 saaras:v3"     compare models (default: SARVAM_STT_MODEL)
  MODES="transcribe codemix"       compare modes (default: SARVAM_STT_MODE)
  LANGS="kn"                       limit languages (default: kn hi en)
  VERBOSE=1                        print every hypothesis

Text is normalised before scoring (NFC, lowercase, punctuation removed, spaces collapsed).
"Keyword" counts clips whose reference triggers a HIGH safety keyword (e.g. ಎದೆ ನೋವು), and
how many hypotheses trigger it too, using the engine's real KeywordRules. Every clip is a
paid Sarvam request (15 clips, about 1 minute of audio in all).
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
import unicodedata
import wave
from pathlib import Path

from anshin_core.config import get_settings
from anshin_core.speech import SarvamSTT, speech_status

ROOT = Path(os.getenv("EVAL_DIR", "/data/eval_audio"))
LANGS = os.getenv("LANGS", "").split() or ["kn", "hi", "en"]
VERBOSE = os.getenv("VERBOSE") == "1"

try:
    from anshin_core.safety.keywords import KeywordRules

    RULES: KeywordRules | None = KeywordRules.load()
except Exception:  # noqa: BLE001 - keyword column is optional
    RULES = None


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(" " if unicodedata.category(c).startswith("P") else c for c in text)
    return " ".join(text.split())


def edits(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def high(text: str) -> set[str]:
    if RULES is None:
        return set()
    return {s.detail for s in RULES.match(text) if s.urgency.value == "HIGH"}


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]


def read_wav(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes()), w.getframerate()


async def main() -> int:
    s = get_settings()
    status = await speech_status(s)
    if status["status"] != "ready":
        print("Key not set: SARVAM. Add SARVAM_API_KEY to .env, then `docker compose up -d`.")
        return 1
    models = os.getenv("MODELS", "").split() or [s.sarvam_stt_model]
    modes = os.getenv("MODES", "").split() or [s.sarvam_stt_mode]
    rows, all_failed = [], 0
    for model in models:
        for mode in modes:
            stt = SarvamSTT(
                settings=s.model_copy(update={"sarvam_stt_model": model, "sarvam_stt_mode": mode})
            )
            for lang in LANGS:
                clips = sorted((ROOT / lang).glob("*.wav"))
                if not clips:
                    continue
                ce = cn = we = wn = kw_ref = kw_hit = failed = 0
                secs: list[float] = []
                for wav in clips:
                    ref = norm(wav.with_suffix(".txt").read_text(encoding="utf-8"))
                    pcm, rate = read_wav(wav)
                    t0 = time.perf_counter()
                    try:
                        t = await stt.transcribe(pcm, sample_rate=rate, lang=lang)
                    except Exception as exc:  # noqa: BLE001 - count it, keep going
                        print(f"  {model} {mode} {lang}/{wav.stem}: FAILED {exc!r}")
                        failed += 1
                        continue
                    secs.append(time.perf_counter() - t0)
                    hyp = norm(t.text)
                    c, w = edits(list(ref), list(hyp)), edits(ref.split(), hyp.split())
                    ce, cn, we, wn = ce + c, cn + len(ref), we + w, wn + len(ref.split())
                    need = high(ref)
                    got = need & high(hyp) if need else set()
                    kw_ref += bool(need)
                    kw_hit += bool(need) and got == need
                    if VERBOSE or need:
                        flag = (
                            ""
                            if not need
                            else (
                                "  KEYWORD OK"
                                if got == need
                                else f"  KEYWORD MISSED {sorted(need - got)}"
                            )
                        )
                        print(
                            f"  {model} {mode} {lang}/{wav.stem:<24}"
                            f" CER {c / max(len(ref), 1):6.1%} {secs[-1]:5.2f} s{flag}"
                            f"\n      ref: {ref}\n      hyp: {hyp}"
                        )
                all_failed += failed
                rows.append(
                    (
                        model,
                        mode,
                        lang,
                        f"{len(secs)}/{len(clips)}",
                        # nothing was transcribed: no score, which is not the same as 0 %
                        f"{ce / cn:.1%}" if cn else "-",
                        f"{we / wn:.1%}" if wn else "-",
                        f"{sum(secs) / len(secs):.2f}" if secs else "-",
                        f"{p95(secs):.2f}" if secs else "-",
                        f"{kw_hit}/{kw_ref}" if kw_ref else "-",
                    )
                )
            await stt.aclose()
    print()
    print("| model | mode | lang | clips ok | CER | WER | mean s | p95 s | keyword hits |")
    print("|---|---|---|---|---|---|---|---|---|")
    for model, mode, lang, n, cer, wer, mean, p, kw in rows:
        print(f"| {model} | {mode} | {lang} | {n} | {cer} | {wer} | {mean} | {p} | {kw} |")
    if all_failed:
        print(f"\n{all_failed} clip(s) FAILED: the scores above leave them out.")
    return 1 if all_failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
