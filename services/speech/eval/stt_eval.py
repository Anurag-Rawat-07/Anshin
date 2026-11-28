"""STT eval: CER/WER and time per clip on data/eval_audio/<lang>/*.wav vs <name>.txt.

Runs inside the api container (it has httpx, anshin_core and /data) against the live speech
service, exactly as the agent calls it: fixed language per directory, model routed by
language. Use ``make stt-eval``. Environment knobs:
  MODELS="primary small vasista22/whisper-kannada-tiny"  compare models (default: primary)
  LANGS="kn"                                              limit languages (default: kn hi en)
  VERBOSE=1                                               print every hypothesis

Text is normalised before scoring (NFC, lowercase, punctuation removed, spaces collapsed).
"Keyword" counts clips whose reference triggers a HIGH safety keyword (e.g. ಎದೆ ನೋವು), and
how many hypotheses trigger it too, using the engine's real KeywordRules.
"""

from __future__ import annotations

import os
import sys
import time
import unicodedata
from pathlib import Path

import httpx

ROOT = Path(os.getenv("EVAL_DIR", "/data/eval_audio"))
MODELS = os.getenv("MODELS", "").split() or ["primary"]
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


def main() -> int:
    client = httpx.Client(base_url=os.getenv("SPEECH_URL", "http://speech:8001"), timeout=300)
    health = client.get("/health").json()
    if health.get("status") != "ready":
        print(
            f"speech service is {health.get('status')!r}; wait for 'ready' (models: "
            f"{health.get('models')})"
        )
        return 1
    rows = []
    for model in MODELS:
        for lang in LANGS:
            clips = sorted((ROOT / lang).glob("*.wav"))
            if not clips:
                continue
            # warm-up (not scored) so the first clip doesn't pay for cold caches
            r = client.post(
                "/stt",
                files={"audio": clips[0].open("rb")},
                data={"language": lang, "model": model},
            )
            if r.status_code != 200:
                print(f"{model} [{lang}]: HTTP {r.status_code} {r.text[:200]}")
                continue
            ce = cn = we = wn = ms = audio = kw_ref = kw_hit = 0
            used = r.json().get("model")
            for wav in clips:
                ref = norm(wav.with_suffix(".txt").read_text(encoding="utf-8"))
                t0 = time.perf_counter()
                body = client.post(
                    "/stt", files={"audio": wav.open("rb")}, data={"language": lang, "model": model}
                ).json()
                wall = int((time.perf_counter() - t0) * 1000)
                hyp = norm(body["text"])
                c, w = edits(list(ref), list(hyp)), edits(ref.split(), hyp.split())
                ce, cn, we, wn = ce + c, cn + len(ref), we + w, wn + len(ref.split())
                ms, audio = ms + wall, audio + body["audio_ms"]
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
                        f"  {used:<34} {lang}/{wav.stem:<26} CER {c / max(len(ref), 1):6.1%} "
                        f"{wall:>6} ms{flag}\n      ref: {ref}\n      hyp: {hyp}"
                    )
            rows.append(
                (
                    used,
                    lang,
                    len(clips),
                    ce / max(cn, 1),
                    we / max(wn, 1),
                    ms / len(clips),
                    audio / len(clips),
                    ms / max(audio, 1),
                    f"{kw_hit}/{kw_ref}" if kw_ref else "-",
                )
            )
    print()
    head = ("model", "lang", "clips", "CER", "WER", "avg ms", "avg audio", "RTF", "keyword")
    print(
        f"{head[0]:<34} {head[1]:<4} {head[2]:>5} {head[3]:>7} {head[4]:>7} {head[5]:>8} "
        f"{head[6]:>9} {head[7]:>5} {head[8]:>8}"
    )
    for m, lang, n, cer, wer, avg, aud, rtf, kw in rows:
        print(
            f"{m:<34} {lang:<4} {n:>5} {cer:>7.1%} {wer:>7.1%} {avg:>8.0f} {aud:>9.0f} "
            f"{rtf:>5.2f} {kw:>8}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
