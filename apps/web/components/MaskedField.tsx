"use client";

import { Eye } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";

/**
 * Masked in the UI only (no encryption: see docs/FUTURE_SCOPE.md). "Reveal (logged)"
 * calls POST /api/audit/reveal which writes an audit_log row and returns the value.
 */
export function MaskedField({
  label,
  masked,
  patientId,
  field,
}: {
  label: string;
  masked: string;
  patientId: string;
  field: "name" | "phone" | "dob" | "abha_number";
}) {
  const [value, setValue] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const reveal = async () => {
    setBusy(true);
    try {
      const r = await api.reveal(patientId, field);
      setValue(r.value ?? "—");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex items-center justify-between gap-3 py-1">
      <div>
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="font-mono text-sm">{value ?? masked}</p>
      </div>
      {value ? (
        <span className="text-[11px] text-muted-foreground">revealed · logged</span>
      ) : (
        <button
          onClick={reveal}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] hover:bg-muted disabled:opacity-50"
        >
          <Eye className="h-3 w-3" /> Reveal (logged)
        </button>
      )}
    </div>
  );
}
