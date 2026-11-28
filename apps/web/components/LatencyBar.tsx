import type { StageTimings } from "@/lib/types";

export const STAGES = [
  { key: "end_of_turn_ms", label: "End of turn", color: "bg-slate-400" },
  { key: "transcript_ms", label: "Final transcript", color: "bg-sky-500" },
  { key: "safety_ms", label: "Safety", color: "bg-rose-500" },
  { key: "llm_first_sentence_ms", label: "LLM first sentence", color: "bg-violet-500" },
  { key: "filter_first_audio_ms", label: "Filter + first audio", color: "bg-emerald-500" },
] as const;

/** Stacked per-stage bar against the budget (scale = 2 s so overruns stay visible). */
export function LatencyBar({ t, scaleMs = 2000 }: { t: StageTimings; scaleMs?: number }) {
  const total = t.total_ms ?? 0;
  const over = total > t.budget_ms;
  return (
    <div className="flex items-center gap-3">
      <div className="relative h-4 flex-1 overflow-hidden rounded bg-muted">
        <div className="flex h-full">
          {STAGES.map((s) => {
            const v = (t[s.key] as number | null) ?? 0;
            return (
              <div
                key={s.key}
                className={s.color}
                style={{ width: `${(v / scaleMs) * 100}%` }}
                title={`${s.label}: ${v} ms`}
              />
            );
          })}
        </div>
        <div
          className="absolute inset-y-0 w-0.5 bg-destructive"
          style={{ left: `${(t.budget_ms / scaleMs) * 100}%` }}
          title={`Budget ${t.budget_ms} ms`}
        />
      </div>
      <span
        className={
          "w-16 text-right font-mono text-xs tabular-nums " +
          (over ? "font-semibold text-destructive" : "text-muted-foreground")
        }
      >
        {total} ms
      </span>
    </div>
  );
}

export function LatencyLegend() {
  return (
    <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
      {STAGES.map((s) => (
        <span key={s.key} className="inline-flex items-center gap-1.5">
          <span className={`h-2.5 w-2.5 rounded-sm ${s.color}`} /> {s.label}
        </span>
      ))}
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-0.5 bg-destructive" /> 1.5 s budget
      </span>
    </div>
  );
}
