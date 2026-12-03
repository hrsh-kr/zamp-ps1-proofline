import { ShieldAlert, ShieldCheck } from "lucide-react";

import { usePolling } from "../lib/api";

type Verify = { ok: boolean; events_checked: number };

/** Whether the hash-chained audit log still verifies: the evidence that nothing was edited after the fact. */
export function AuditBadge() {
  const v = usePolling<Verify>("/audit/verify", 60_000);
  if (v.state !== "ready") return null;
  const { ok, events_checked: n } = v.data;
  if (ok && n === 0) return null; // nothing logged yet: an empty chain proves nothing
  const Icon = ok ? ShieldCheck : ShieldAlert;
  return (
    <div
      role={ok ? "status" : "alert"}
      className={`mb-6 inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[13px] ${
        ok ? "border-approved-edge bg-approved text-approved-ink" : "border-rejected-edge bg-rejected text-rejected-ink"
      }`}
    >
      <Icon className="size-4" aria-hidden />
      {ok
        ? `Audit log verified: ${n.toLocaleString("en-IN")} events, every one chained to the one before it`
        : "Audit log does not verify: an event was changed or removed"}
    </div>
  );
}
