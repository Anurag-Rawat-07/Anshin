import { Check } from "lucide-react";
import { cn, stateLabel } from "@/lib/utils";
import { HAPPY_PATH, type JourneyState } from "@/lib/types";

/**
 * The 7 happy-path states; ESCALATED is shown as a red banner over the step where the
 * journey left the path (``previous`` = last non-escalated state, if known).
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
            <li key={s} className="flex items-center">
              <div
                className={cn(
                  "flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs",
                  done && "border-primary/30 bg-primary/10 text-primary",
                  active && !escalated && "border-primary bg-primary text-primary-foreground",
                  active && escalated && "border-destructive bg-destructive/10 text-destructive",
                  !done && !active && "border-border text-muted-foreground",
                )}
              >
                {done ? (
                  <Check className="h-3 w-3" />
                ) : (
                  <span className="tabular-nums">{i + 1}</span>
                )}
                {stateLabel(s)}
              </div>
              {i < HAPPY_PATH.length - 1 && <span className="mx-1 h-px w-3 bg-border" />}
            </li>
          );
        })}
      </ol>
      {escalated && (
        <p className="mt-2 rounded-md bg-destructive/10 px-3 py-1.5 text-xs font-medium text-destructive">
          ESCALATED: bookings paused, handed to a person. Only staff can resume this journey.
        </p>
      )}
    </div>
  );
}
