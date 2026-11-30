import { Check } from "lucide-react";
import { STATE_STEP } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { HAPPY_PATH, type JourneyState } from "@/lib/types";

/**
 * The 7 steps of a patient's journey. When a person has taken over (ESCALATED), the step
 * where it left the path is marked and a note says bookings are on hold.
 */
export function JourneyStepper({
  state,
  previous,
}: {
  state: JourneyState;
  previous?: JourneyState | null;
}) {
  const escalated = state === "ESCALATED";
  const current = escalated ? (previous ?? null) : state;
  const idx = current ? HAPPY_PATH.indexOf(current) : -1;
  return (
    <div>
      <ol className="flex flex-wrap items-center gap-y-2">
        {HAPPY_PATH.map((s, i) => {
          const done = i < idx;
          const active = i === idx;
          return (
            <li key={s} className="flex items-center" title={s}>
              <div
                className={cn(
                  "flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
                  done && "border-transparent bg-accent text-primary",
                  active && !escalated && "border-primary bg-primary text-primary-foreground",
                  active &&
                    escalated &&
                    "border-destructive/40 bg-destructive-soft text-destructive",
                  !done && !active && "border-border text-muted-foreground",
                )}
              >
                {done ? (
                  <Check className="h-3 w-3" />
                ) : (
                  <span className="tabular-nums">{i + 1}</span>
                )}
                {STATE_STEP[s]}
              </div>
              {i < HAPPY_PATH.length - 1 && <span className="mx-1 h-px w-3 bg-border" />}
            </li>
          );
        })}
      </ol>
      {escalated && (
        <p className="mt-3 rounded-lg bg-destructive-soft px-3 py-2 text-xs font-medium text-destructive">
          A person has taken over. Bookings are on hold until staff close the case.
        </p>
      )}
    </div>
  );
}
