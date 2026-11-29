"use client";

import { MessageCircle, Send, Smartphone } from "lucide-react";
import { Badge } from "./ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import type { OutboxItem, OutboxStatus } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

const TEMPLATE_LABEL: Record<string, string> = {
  booking_confirmed: "Booking confirmed",
  prep_instructions: "Prep instructions",
  token_update: "Token update",
  reschedule_link: "Reschedule link",
  callback_created: "Callback promised",
  seed: "Update",
};

const STATUS: Record<
  OutboxStatus,
  { label: string; variant: "success" | "muted" | "destructive" }
> = {
  delivered: { label: "delivered", variant: "success" },
  sent: { label: "sent", variant: "success" },
  pending: { label: "pending", variant: "muted" },
  failed: { label: "not delivered", variant: "destructive" },
};

/**
 * J4.2: updates sent to patients. A WhatsApp message that is not delivered is sent again by
 * SMS, once; that SMS carries the "SMS fallback" badge.
 */
export function OutboxList({ items }: { items: OutboxItem[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Send className="h-4 w-4 text-primary" /> Messages to patients
        </CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing sent yet.</p>
        ) : (
          <ul className="max-h-[380px] divide-y divide-border overflow-y-auto pr-1">
            {items.map((o) => {
              const Icon = o.channel === "sms" ? Smartphone : MessageCircle;
              const status = STATUS[o.status] ?? { label: o.status, variant: "muted" as const };
              return (
                <li key={o.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-2 text-sm">
                  <Icon className="h-4 w-4 text-muted-foreground" />
                  <span className="font-medium">{TEMPLATE_LABEL[o.template] ?? o.template}</span>
                  <span className="text-xs text-muted-foreground">
                    {o.channel === "sms" ? "SMS" : "WhatsApp"} · {o.patient_masked}
                  </span>
                  <span className="ml-auto flex items-center gap-1.5">
                    {o.fallback_of && <Badge variant="warning">SMS fallback</Badge>}
                    <Badge variant={status.variant}>{status.label}</Badge>
                  </span>
                  <p className="w-full text-[11px] text-muted-foreground">
                    {timeAgo(o.created_at)}
                    {o.last_error && (
                      <span className={o.status === "failed" ? "text-destructive" : undefined}>
                        {" "}
                        · {o.last_error}
                      </span>
                    )}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
