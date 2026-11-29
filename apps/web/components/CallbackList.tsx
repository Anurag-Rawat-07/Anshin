"use client";

import Link from "next/link";
import { PhoneOutgoing } from "lucide-react";
import { MaskedField } from "./MaskedField";
import { Badge } from "./ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import type { CallbackTicket } from "@/lib/types";
import { LANG_LABEL, clock, timeAgo } from "@/lib/utils";

function DueBadge({ c }: { c: CallbackTicket }) {
  if (c.status !== "open") return <Badge variant="muted">{c.status}</Badge>;
  if (!c.due_at) return <Badge variant="warning">open</Badge>;
  return new Date(c.due_at).getTime() < Date.now() ? (
    <Badge variant="destructive">overdue · {clock(c.due_at)}</Badge>
  ) : (
    <Badge variant="warning">call by {clock(c.due_at)}</Badge>
  );
}

/**
 * J4.3: the callbacks the front desk owes. Anshin opens one whenever it cannot finish a
 * request safely: the caller asked, booking failed twice, the LLM failed, or a reply was
 * blocked. The phone number is masked; "Reveal (logged)" writes audit_log.
 */
export function CallbackList({ items }: { items: CallbackTicket[] }) {
  const open = items.filter((c) => c.status === "open").length;
  return (
    <Card>
      <CardHeader className="flex-row items-center gap-2">
        <CardTitle className="flex items-center gap-2">
          <PhoneOutgoing className="h-4 w-4 text-primary" /> Callbacks
        </CardTitle>
        <Badge variant={open ? "warning" : "muted"} className="ml-auto">
          {open} open
        </Badge>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No callbacks. Anshin opens one when it cannot finish a request safely.
          </p>
        ) : (
          <ul className="max-h-[380px] divide-y divide-border overflow-y-auto pr-1">
            {items.map((c) => (
              <li key={c.id} className="space-y-1 py-2.5 text-sm">
                <div className="flex items-start gap-2">
                  <span className="font-medium first-letter:uppercase">{c.reason}</span>
                  <span className="ml-auto shrink-0">
                    <DueBadge c={c} />
                  </span>
                </div>
                {c.details && <p className="text-xs text-muted-foreground">{c.details}</p>}
                {c.patient_id && c.phone_masked ? (
                  <MaskedField
                    label={c.patient_masked ?? "Patient"}
                    masked={c.phone_masked}
                    patientId={c.patient_id}
                    field="phone"
                  />
                ) : (
                  <p className="text-xs text-muted-foreground">
                    Caller not identified: use the call recording or transcript.
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-x-2 text-[11px] text-muted-foreground">
                  <span>opened {timeAgo(c.created_at)}</span>
                  {c.lang && <span>· call back in {LANG_LABEL[c.lang] ?? c.lang}</span>}
                  {c.call_id && (
                    <Link href={`/dashboard/calls/${c.call_id}`} className="text-primary underline">
                      Open call
                    </Link>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
