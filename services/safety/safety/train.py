"""Train the safety classifier head (A3.2): multinomial logistic regression on
multilingual-e5-small sentence embeddings of data/safety/classifier_seed.jsonl.

    make safety-train      # writes data/safety/classifier_head.npz + classifier_eval.json

Reports stratified 5-fold cross-validation first (honest numbers), then trains on all
sentences. HIGH is the class that matters: a missed HIGH is the costly error.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from anshin_core.rag import embed

LABELS = ("LOW", "MEDIUM", "HIGH")
SEED = 7
L2_GRID = (1e-3, 1e-2, 1e-1)
THRESHOLDS = (0.5, 0.4, 0.3, 0.25, 0.2)  # P(HIGH) needed to call HIGH
TARGET_HIGH_RECALL = 0.95


def decide(probs: np.ndarray, high_threshold: float) -> np.ndarray:
    """HIGH if P(HIGH) >= threshold (a missed emergency is the costly error), else the
    more likely of LOW / MEDIUM. Same rule as classifier.py."""
    high = LABELS.index("HIGH")
    rest = probs.copy()
    rest[:, high] = -1
    return np.where(probs[:, high] >= high_threshold, high, rest.argmax(1))


def load(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [r for r in rows if "text" in r]


def fit(x: np.ndarray, y: np.ndarray, *, l2: float = 1e-3, epochs: int = 3000):
    """Softmax regression, full-batch gradient descent, balanced class weights."""
    n, d = x.shape
    lr = 2.0 / max(float(np.mean((x**2).sum(1))), 1.0)  # stable for any feature scale
    k = len(LABELS)
    w, b = np.zeros((k, d)), np.zeros(k)
    counts = np.bincount(y, minlength=k)
    cw = (n / (k * np.maximum(counts, 1)))[y]
    onehot = np.eye(k)[y]
    for _ in range(epochs):
        logits = x @ w.T + b
        p = np.exp(logits - logits.max(1, keepdims=True))
        p /= p.sum(1, keepdims=True)
        g = (p - onehot) * cw[:, None] / n
        w -= lr * (g.T @ x + l2 * w)
        b -= lr * g.sum(0)
    return w, b


def predict(w: np.ndarray, b: np.ndarray, x: np.ndarray) -> np.ndarray:
    logits = x @ w.T + b
    p = np.exp(logits - logits.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True)


def folds(rows: list[dict], k: int = 5) -> list[int]:
    """Stratified by (language, label)."""
    rng = np.random.default_rng(SEED)
    fold = [0] * len(rows)
    groups: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(rows):
        groups.setdefault((r["lang"], r["label"]), []).append(i)
    for idx in groups.values():
        for j, i in enumerate(rng.permutation(idx)):
            fold[i] = j % k
    return fold


def metrics(y: np.ndarray, pred: np.ndarray, langs: list[str]) -> dict:
    high = LABELS.index("HIGH")
    tp = int(((pred == high) & (y == high)).sum())
    out = {
        "accuracy": round(float((pred == y).mean()), 3),
        "high_recall": round(tp / max(int((y == high).sum()), 1), 3),
        "high_precision": round(tp / max(int((pred == high).sum()), 1), 3),
        "missed_high": int(((pred != high) & (y == high)).sum()),
        # rows = true label, columns = predicted, in LABELS order (LOW, MEDIUM, HIGH)
        "confusion": [[int(((y == t) & (pred == p)).sum()) for p in range(3)] for t in range(3)],
        "per_lang_accuracy": {
            lang: round(float((pred[m] == y[m]).mean()), 3)
            for lang in sorted(set(langs))
            if (m := np.array([x == lang for x in langs])).any()
        },
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/data/safety/classifier_seed.jsonl")
    ap.add_argument("--out", default="/out")
    a = ap.parse_args()
    rows = load(Path(a.data))
    print(f"{len(rows)} sentences:", dict(Counter((r["lang"], r["label"]) for r in rows)))
    x = np.array(embed.embed_queries([r["text"] for r in rows]))
    y = np.array([LABELS.index(r["label"]) for r in rows])
    langs = [r["lang"] for r in rows]

    fold = np.array(folds(rows))
    # Cross-validated probabilities for each L2 strength (features standardised per fold).
    grid: dict[float, np.ndarray] = {}
    for l2 in L2_GRID:
        probs = np.zeros((len(rows), len(LABELS)))
        for f in range(5):
            tr, te = fold != f, fold == f
            mu, sd = x[tr].mean(0), x[tr].std(0) + 1e-6
            w, b = fit((x[tr] - mu) / sd, y[tr], l2=l2)
            probs[te] = predict(w, b, (x[te] - mu) / sd)
        grid[l2] = probs
    # Safety first: the lowest P(HIGH) threshold choice that keeps HIGH recall >= target,
    # then the best accuracy among those.
    best = None
    print("l2      thr   acc    HIGH recall  HIGH precision")
    for l2, probs in grid.items():
        for thr in THRESHOLDS:
            m = metrics(y, decide(probs, thr), langs)
            acc, rec, prec = m["accuracy"], m["high_recall"], m["high_precision"]
            print(f"{l2:<7} {thr:<5} {acc:<6} {rec:<12} {prec}")
            key = (m["high_recall"] >= TARGET_HIGH_RECALL, m["accuracy"], m["high_recall"])
            if best is None or key > best[0]:
                best = (key, l2, thr, m)
    assert best is not None
    _, l2, thr, cv = best
    print(f"chosen: l2={l2} threshold={thr} ->", json.dumps(cv, ensure_ascii=False))
    pred = decide(grid[l2], thr)
    for i in np.where((pred != y) & (y == LABELS.index("HIGH")))[0]:
        print(f"  missed HIGH -> {LABELS[pred[i]]}: {rows[i]['text']}")

    mu, sd = x.mean(0), x.std(0) + 1e-6
    w, b = fit((x - mu) / sd, y, l2=l2)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    np.savez(
        out / "classifier_head.npz",
        w=w,
        b=b,
        mu=mu,
        sd=sd,
        high_threshold=np.array(thr),
        labels=np.array(LABELS),
    )
    report = {
        "model": embed.EMBED_MODEL,
        "head": f"softmax regression on standardised features, balanced classes, L2 {l2}",
        "decision": f"HIGH if P(HIGH) >= {thr}, else the most likely of the rest",
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sentences": len(rows),
        "cross_validation_5_fold": cv,
    }
    (out / "classifier_eval.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("wrote", out / "classifier_head.npz")


if __name__ == "__main__":
    main()
