import { CheckCircle2, Clock, XCircle } from "lucide-react";
import type { ToolCall } from "@/lib/types";

/** Every proposal the LLM made and what code decided, with timings. */
export function ToolLog({ tools, slowMs = 700 }: { tools: ToolCall[]; slowMs?: number }) {
  if (tools.length === 0) return <p className="text-sm text-muted-foreground">No tool calls.</p>;
  return (
    <ul className="divide-y divide-border">
      {tools.map((t) => (
        <li key={t.tool_call_id} className="py-2 text-sm">
          <div className="flex items-center gap-2">
            {t.ok === null ? (
              <Clock className="h-4 w-4 shrink-0 text-muted-foreground" />
            ) : t.ok ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
            ) : (
              <XCircle className="h-4 w-4 shrink-0 text-destructive" />
            )}
            <code className="font-semibold">{t.tool}</code>
            <span className="truncate font-mono text-xs text-muted-foreground">
              (
              {Object.entries(t.args)
                .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
                .join(", ")}
              )
            </span>
            <span
              className={
                "ml-auto shrink-0 font-mono text-xs tabular-nums " +
                (t.ms != null && t.ms > slowMs ? "text-[hsl(32_80%_38%)]" : "text-muted-foreground")
              }
            >
              {t.ms != null ? `${t.ms} ms` : "…"}
            </span>
          </div>
          {t.holding_line_played && (
            <p className="ml-6 text-xs text-[hsl(32_80%_38%)]">
              slower than {slowMs} ms: holding line played
            </p>
          )}
          {t.reason && <p className="ml-6 text-xs text-destructive">→ back to LLM: {t.reason}</p>}
        </li>
      ))}
    </ul>
  );
}
