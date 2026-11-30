import { CheckCircle2, Clock, XCircle } from "lucide-react";
import { TOOL_LABEL } from "@/lib/labels";
import type { ToolCall } from "@/lib/types";

/**
 * Every step Anshin asked for, and what our checks decided, with timings. A refusal's
 * reason goes back to Anshin, which then asks the caller instead of guessing.
 */
export function ToolLog({ tools, slowMs = 700 }: { tools: ToolCall[]; slowMs?: number }) {
  if (tools.length === 0)
    return <p className="text-sm text-muted-foreground">No actions on this call.</p>;
  return (
    <ul className="divide-y divide-border">
      {tools.map((t) => (
        <li key={t.tool_call_id} className="py-2.5 text-sm">
          <div className="flex items-start gap-2">
            {t.ok === null ? (
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            ) : t.ok ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" />
            ) : (
              <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
            )}
            <div className="min-w-0 flex-1">
              <p className="font-medium">
                {TOOL_LABEL[t.tool] ?? t.tool}
                {t.ok === false && <span className="font-normal text-destructive"> · refused</span>}
              </p>
              <p
                className="truncate font-mono text-[11px] text-muted-foreground"
                title={JSON.stringify(t.args)}
              >
                {t.tool}(
                {Object.entries(t.args)
                  .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
                  .join(", ")}
                )
              </p>
            </div>
            <span
              className={
                "shrink-0 font-mono text-xs tabular-nums " +
                (t.ms != null && t.ms > slowMs
                  ? "text-warning-foreground"
                  : "text-muted-foreground")
              }
            >
              {t.ms != null ? `${t.ms} ms` : "…"}
            </span>
          </div>
          {t.holding_line_played && (
            <p className="ml-6 mt-0.5 text-xs text-warning-foreground">
              Took over {slowMs} ms, so Anshin said a holding line while she waited.
            </p>
          )}
          {t.reason && (
            <p className="ml-6 mt-0.5 text-xs text-destructive">Reason given back: {t.reason}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
