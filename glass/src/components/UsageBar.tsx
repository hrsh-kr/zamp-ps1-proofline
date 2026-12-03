/**
 * How much of a PO line is used: billed before (grey), this invoice (blue), anything past the
 * ordered quantity (coral), with a tick where receipts stop when fewer were received than ordered.
 * The bar is a glance; the exact numbers stay in the table beside it and in the tooltip.
 */
export function UsageBar({
  ordered,
  received,
  before,
  now = 0,
}: {
  ordered: number;
  received: number;
  before: number;
  now?: number;
}) {
  const total = before + now;
  const max = Math.max(ordered, total, received, 1);
  const pct = (v: number) => (v / max) * 100;
  const beforeIn = Math.min(before, ordered);
  const nowIn = Math.max(0, Math.min(now, ordered - before));
  const over = Math.max(0, total - ordered);
  const segments = [
    { from: 0, len: beforeIn, cls: "bg-faint" },
    { from: beforeIn, len: nowIn, cls: "bg-blue" },
    { from: ordered, len: over, cls: "bg-coral" },
  ].filter((s) => s.len > 0);
  const label =
    `${total} of ${ordered} billed` +
    (now ? ` (${before} before, ${now} on this invoice)` : "") +
    (over ? `, ${over} over the order` : "") +
    (received < ordered ? `; ${received} received` : "");

  return (
    <div className="flex items-center gap-2.5" title={label}>
      <div className="relative h-2 min-w-[100px] flex-1" role="img" aria-label={label}>
        <div className="absolute inset-y-0 left-0 rounded-[3px] bg-sunken" style={{ width: `${pct(ordered)}%` }} />
        {segments.map((s, i) => (
          <div
            key={s.cls}
            className={`absolute inset-y-0 rounded-[3px] ${s.cls}`}
            style={{
              left: `calc(${pct(s.from)}% + ${i ? 1 : 0}px)`,
              width: `calc(${pct(s.len)}% - ${i ? 2 : 1}px)`,
            }}
          />
        ))}
        {over > 0 && <div className="absolute -inset-y-1 w-px bg-ink" style={{ left: `${pct(ordered)}%` }} />}
        {received < ordered && (
          <div className="absolute -inset-y-1 w-px bg-ink/50" style={{ left: `${pct(received)}%` }} title={`${received} received`} />
        )}
      </div>
      <span className={`num shrink-0 text-[12px] ${over ? "font-medium text-rejected-ink" : "text-muted"}`}>
        {total}/{ordered}
      </span>
    </div>
  );
}

export function UsageLegend({ withThisInvoice = true }: { withThisInvoice?: boolean }) {
  const item = (cls: string, text: string) => (
    <span className="inline-flex items-center gap-1.5">
      <span className={`inline-block h-2 w-3 rounded-[2px] ${cls}`} aria-hidden />
      {text}
    </span>
  );
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-muted">
      {item("bg-faint", withThisInvoice ? "Billed before" : "Billed")}
      {withThisInvoice && item("bg-blue", "This invoice")}
      {item("bg-coral", "Over the order")}
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-block h-3 w-px bg-ink/50" aria-hidden />
        Received so far
      </span>
      <span>Track = quantity ordered</span>
    </div>
  );
}
