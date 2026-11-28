import { AlertTriangle, CircleCheck, CircleAlert } from "lucide-react";
import { Badge } from "./ui/badge";
import type { Urgency } from "@/lib/types";

export function UrgencyBadge({ urgency }: { urgency: Urgency | null | undefined }) {
  if (!urgency) return <Badge variant="muted">—</Badge>;
  if (urgency === "HIGH")
    return (
      <Badge variant="destructive">
        <AlertTriangle className="h-3 w-3" /> High
      </Badge>
    );
  if (urgency === "MEDIUM")
    return (
      <Badge variant="warning">
        <CircleAlert className="h-3 w-3" /> Medium
      </Badge>
    );
  return (
    <Badge variant="success">
      <CircleCheck className="h-3 w-3" /> Low
    </Badge>
  );
}
