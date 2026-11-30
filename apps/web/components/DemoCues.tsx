"use client";

import { useState } from "react";
import { ChevronDown, CornerDownLeft } from "lucide-react";
import { useStatus } from "./StatusProvider";
import { englishOf, lineIn, type Scenario, type Step } from "@/lib/demo";
import type { Lang } from "@/lib/types";
import { cn } from "@/lib/utils";

function StepRow({
  step,
  n,
  lang,
  onUse,
}: {
  step: Step;
  n: number;
  lang: Lang;
  onUse?: (text: string) => void;
}) {
  const text = lineIn(step.say, lang);
  const en = lang !== "en" ? englishOf(step.say) : null;
  return (
    <li className="flex gap-3">
      <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-muted text-[11px] font-semibold">
        {n}
      </span>
      <div className="min-w-0 space-y-0.5">
        {onUse ? (
          <button
            type="button"
            onClick={() => onUse(text)}
            title="Put this in the message box"
            className="group inline-flex items-start gap-1.5 text-left text-sm font-medium text-foreground hover:text-primary"
          >
            “{text}”
            <CornerDownLeft className="mt-1 h-3 w-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
          </button>
        ) : (
          <p className="text-sm font-medium">“{text}”</p>
        )}
        {en && <p className="text-xs italic text-muted-foreground">{en}</p>}
        <p className="text-xs text-muted-foreground">{step.then}</p>
      </div>
    </li>
  );
}

/**
 * "Things to try" next to the call and the WhatsApp simulator. Each line is one the demo
 * script understands without an LLM key; with a key the real model takes over.
 */
export function DemoCues({
  scenarios,
  lang,
  onPick,
  onUse,
  extra,
  footer,
  className,
}: {
  scenarios: Scenario[];
  lang: Lang;
  /** a scenario was opened (e.g. pick its caller) */
  onPick?: (s: Scenario) => void;
  /** clicking a line puts it in the message box (WhatsApp) */
  onUse?: (text: string) => void;
  extra?: Step[];
  footer?: React.ReactNode;
  className?: string;
}) {
  const { status } = useStatus();
  const [open, setOpen] = useState<string | null>(scenarios[0]?.id ?? null);
  const scripted = status?.llm.demo_script;

  return (
    <section className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="border-b border-border px-4 py-3">
        <h2 className="text-[15px] font-semibold">Things to try</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {scripted
            ? "No LLM key is set, so the demo script answers these lines. Every booking still goes through the real checks. With a key, you can say anything."
            : "These lines show each flow. The LLM is connected, so you can also say anything else."}
        </p>
      </div>
      <ul className="divide-y divide-border">
        {scenarios.map((s) => {
          const isOpen = open === s.id;
          return (
            <li key={s.id}>
              <button
                type="button"
                onClick={() => {
                  setOpen(isOpen ? null : s.id);
                  if (!isOpen) onPick?.(s);
                }}
                aria-expanded={isOpen}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-sm font-medium hover:bg-muted/50"
              >
                {s.title}
                <ChevronDown
                  className={cn(
                    "h-4 w-4 text-muted-foreground transition-transform",
                    isOpen && "rotate-180",
                  )}
                />
              </button>
              {isOpen && (
                <ol className="space-y-3 px-4 pb-4 pt-1">
                  {s.steps.map((step, i) => (
                    <StepRow key={i} step={step} n={i + 1} lang={lang} onUse={onUse} />
                  ))}
                </ol>
              )}
            </li>
          );
        })}
        {extra && extra.length > 0 && (
          <li className="px-4 py-3">
            <p className="mb-2 text-xs font-medium text-muted-foreground">Works anywhere</p>
            <ol className="space-y-3">
              {extra.map((step, i) => (
                <StepRow key={i} step={step} n={i + 1} lang={lang} onUse={onUse} />
              ))}
            </ol>
          </li>
        )}
      </ul>
      {footer && (
        <p className="border-t border-border px-4 py-3 text-xs text-muted-foreground">{footer}</p>
      )}
    </section>
  );
}
