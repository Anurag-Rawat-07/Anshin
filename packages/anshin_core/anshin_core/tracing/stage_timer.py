"""Per-turn stage timings (the latency budget: ~1.1 s target, 1.5 s max on p95).

Stages, in order: end_of_turn -> transcript -> safety -> llm_first_sentence ->
filter_first_audio. Each value is ms since the caller stopped speaking.
"""

from __future__ import annotations

import time

from ..models import StageTimings

STAGES = ("end_of_turn", "transcript", "safety", "llm_first_sentence", "filter_first_audio")


class StageTimer:
    def __init__(self, turn: int, budget_ms: int = 1500, *, t0: float | None = None):
        self.turn = turn
        self.budget_ms = budget_ms
        self.t0 = t0 if t0 is not None else time.perf_counter()
        self.marks: dict[str, int] = {}

    def mark(self, stage: str) -> int:
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage}")
        ms = int((time.perf_counter() - self.t0) * 1000)
        self.marks.setdefault(stage, ms)
        return ms

    def result(self) -> StageTimings:
        """Durations per stage (delta from the previous mark), plus the total."""
        out: dict[str, int | None] = {}
        prev = 0
        for s in STAGES:
            v = self.marks.get(s)
            out[f"{s}_ms"] = None if v is None else v - prev
            prev = v if v is not None else prev
        total = self.marks.get("filter_first_audio")
        return StageTimings(turn=self.turn, total_ms=total, budget_ms=self.budget_ms, **out)
