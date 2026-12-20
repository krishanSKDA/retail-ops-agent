import { AlertTriangle, CheckCircle2, CircleAlert } from "lucide-react";
import type { InvoiceSummary } from "../../types";
import { Badge } from "../ui";

/** One status per invoice, always with an icon or words alongside the colour. */
export function StatusBadge({ invoice }: { invoice: InvoiceSummary }) {
  if (invoice.status === "approved")
    return (
      <Badge tone="good">
        <CheckCircle2 className="h-3 w-3" aria-hidden />
        Approved
      </Badge>
    );
  if (invoice.status === "rejected") return <Badge>Rejected</Badge>;
  if (invoice.blocking_count > 0)
    return (
      <Badge tone="bad">
        <CircleAlert className="h-3 w-3" aria-hidden />
        {invoice.blocking_count} to fix
      </Badge>
    );
  if (invoice.warning_count > 0)
    return (
      <Badge tone="amber">
        <AlertTriangle className="h-3 w-3" aria-hidden />
        {invoice.warning_count} to check
      </Badge>
    );
  return <Badge tone="accent">Ready to approve</Badge>;
}
