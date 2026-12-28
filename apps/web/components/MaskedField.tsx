"use client";

import { Eye } from "lucide-react";
import { useState } from "react";
import { api, type RevealTarget } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * Masked in the UI only (no encryption: see docs/FUTURE_SCOPE.md). "Reveal (logged)"
 * calls POST /api/audit/reveal which writes an audit_log row and returns the value.
 * `compact`: one line (value and button), for lists.
 */
export function MaskedField({
  label,
  masked,
  of,
  field,
  compact = false,
}: {
  label: string;
  masked: string;
  of: RevealTarget;
  field: "name" | "phone" | "dob" | "abha_number";
  compact?: boolean;
}) {
  const [value, setValue] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const reveal = async () => {
    setBusy(true);
    try {
      const r = await api.reveal(of, field);
      setValue(r.value ?? "—");
    } finally {
      setBusy(false);
    }
  };
  const button = value ? (
    <span className="whitespace-nowrap text-[11px] text-muted-foreground">shown · logged</span>
  ) : (
    <button
      onClick={reveal}
      disabled={busy}
      title={`Show the ${label.toLowerCase()}. Every reveal is written to the audit log.`}
      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
    >
      <Eye className="h-3 w-3" /> Reveal (logged)
    </button>
  );
  if (compact)
    return (
      <div className="flex items-center justify-end gap-2">
        <span className="font-mono text-[13px] tabular-nums">{value ?? masked}</span>
        {button}
      </div>
    );
  return (
    <div className={cn("flex items-center justify-between gap-3 py-1.5")}>
      <div>
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="font-mono text-sm">{value ?? masked}</p>
      </div>
      {button}
    </div>
  );
}
