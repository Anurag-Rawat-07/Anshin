"use client";

import { useContext } from "react";
import { LangContext } from "@/lib/i18n";
import type { Lang } from "@/lib/types";
import { cn } from "@/lib/utils";

const OPTIONS: { lang: Lang; label: string; name: string }[] = [
  { lang: "kn", label: "ಕ", name: "ಕನ್ನಡ" },
  { lang: "hi", label: "ह", name: "हिन्दी" },
  { lang: "en", label: "EN", name: "English" },
];

/** ಕ · ह · EN */
export function LangSwitch({ className }: { className?: string }) {
  const { lang, setLang } = useContext(LangContext);
  return (
    <div
      role="radiogroup"
      aria-label="Language"
      className={cn(
        "inline-flex items-center rounded-full border border-border bg-card p-0.5",
        className,
      )}
    >
      {OPTIONS.map((o) => (
        <button
          key={o.lang}
          role="radio"
          aria-checked={lang === o.lang}
          title={o.name}
          onClick={() => setLang(o.lang)}
          className={cn(
            "min-w-8 rounded-full px-2.5 py-1 text-sm font-medium transition-colors",
            lang === o.lang
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
