"use client";

import { MessageCircle, Send, Smartphone } from "lucide-react";
import { Badge } from "./ui/badge";
import { EmptyState } from "./ui/card";
import type { OutboxItem, OutboxStatus } from "@/lib/types";
import { clock, cn } from "@/lib/utils";

const TEMPLATE_LABEL: Record<string, string> = {
  booking_confirmed: "Booking confirmation",
  prep_instructions: "How to prepare",
  token_update: "Token update",
  reschedule_link: "How to change the visit",
  callback_created: "We'll call you back",
  visit_reminder: "Visit reminder",
  visit_notes: "Doctor's notes",
  medicine_reminder: "Medicine reminder",
  seed: "Update",
};

const STATUS: Record<
  OutboxStatus,
  { label: string; variant: "success" | "muted" | "destructive" }
> = {
  read: { label: "Read", variant: "success" },
  delivered: { label: "Delivered", variant: "success" },
  sent: { label: "Sent", variant: "success" },
  pending: { label: "Sending…", variant: "muted" },
  failed: { label: "Not delivered", variant: "destructive" },
};

/**
 * Updates sent to patients. A WhatsApp message that is not delivered is sent again by SMS,
 * once; that SMS carries the "SMS fallback" badge.
 */
export function OutboxList({ items, fresh }: { items: OutboxItem[]; fresh?: Set<string> }) {
  if (items.length === 0)
    return (
      <EmptyState icon={Send} title="No messages sent yet">
        Confirmations, reminders and token updates show up here as Anshin sends them.
      </EmptyState>
    );
  return (
    <ul className="divide-y divide-border rounded-xl border border-border bg-card">
      {items.map((o) => {
        const Icon = o.channel === "sms" ? Smartphone : MessageCircle;
        const status = STATUS[o.status] ?? { label: o.status, variant: "muted" as const };
        return (
          <li
            key={o.id}
            className={cn(
              "flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm",
              fresh?.has(o.id) && "animate-arrive",
            )}
          >
            <span className="w-12 shrink-0 font-mono text-xs tabular-nums text-muted-foreground">
              {clock(o.created_at)}
            </span>
            <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="font-medium">{TEMPLATE_LABEL[o.template] ?? o.template}</span>
            <span className="text-muted-foreground">to {o.patient_masked}</span>
            <span className="ml-auto flex items-center gap-1.5">
              {o.fallback_of && <Badge variant="warning">SMS fallback</Badge>}
              <Badge variant={status.variant}>{status.label}</Badge>
            </span>
            {o.last_error && o.status === "failed" && (
              <p className="w-full pl-[4.75rem] text-xs text-destructive">{o.last_error}</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
