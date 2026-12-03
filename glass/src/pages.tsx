import { ClipboardCheck, ScrollText } from "lucide-react";

import { useState } from "react";
import { Link } from "react-router-dom";

import { UsageBar, UsageLegend } from "./components/UsageBar";

import { EmptyState, Page } from "./components/Page";
import { Pill } from "./components/Pill";

import { resetDemo, useHealth, usePolling, type PolicyOut, type PurchaseOrderOut, type RunSummary } from "./lib/api";
import { money, relativeTime } from "./lib/format";

const OWNER_ORDER = ["Treasury", "Buyer", "Procurement", "AP clerk", "Vendor", "Controller"];

export function ReviewPage() {
  const q = usePolling<RunSummary[]>("/review", 5_000);
  const groups = new Map<string, RunSummary[]>();
  if (q.state === "ready") {
    for (const r of q.data) {
      const owner = r.owner ?? "AP clerk";
      groups.set(owner, [...(groups.get(owner) ?? []), r]);
    }
  }
  const rank = (o: string) => (OWNER_ORDER.includes(o) ? OWNER_ORDER.indexOf(o) : OWNER_ORDER.length);
  const owners = [...groups.keys()].sort((a, b) => rank(a) - rank(b));
  return (
    <Page
      eyebrow="Exceptions"
      title="Review"
      subtitle="Every held invoice, grouped by who has to answer, each with one specific question. Oldest first."
    >
      {q.state !== "ready" ? (
        <EmptyState icon={ClipboardCheck} title="Loading the queue…" body="Collecting held invoices." />
      ) : q.data.length === 0 ? (
        <EmptyState
          icon={ClipboardCheck}
          title="Nothing to review"
          body="No invoice is on hold. When one can't be proven, it lands here with the evidence already assembled."
        />
      ) : (
        <>
          <div className="mb-6 flex flex-wrap items-center gap-2 text-[13px] text-muted">
            <span className="num text-ink">{q.data.length}</span> held ·
            {owners.map((o) => (
              <Pill key={o} mono>
                {o} · {groups.get(o)!.length}
              </Pill>
            ))}
          </div>
          {owners.map((owner) => (
            <section key={owner} className="mb-8">
              <h2 className="eyebrow mb-2">For {owner}</h2>
              <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line">
                {groups.get(owner)!.map((r) => (
                  <li key={r.id}>
                    <Link to={`/runs/${r.id}`} className="grid gap-1 px-4 py-3.5 hover:bg-subtle sm:grid-cols-[minmax(0,1fr)_auto]">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                          <span className="text-[15px] font-medium text-ink">{r.invoice_number ?? r.filename}</span>
                          <span className="truncate text-[13px] text-muted">{r.vendor_name ?? "Vendor not read"}</span>
                          {r.channel && <Pill mono>by email</Pill>}
                        </div>
                        <div className="mt-1 text-[14px] text-held-ink">{r.headline}</div>
                        {r.question && (
                          <div className="mt-1.5 text-[14px] text-ink">
                            <span className="eyebrow mr-2">Question</span>
                            {r.question}
                          </div>
                        )}
                      </div>
                      <div className="flex items-start gap-4 text-right sm:flex-col sm:items-end sm:gap-1">
                        <span className="num text-[15px] text-ink">{money(r.total, r.currency ?? "INR")}</span>
                        <span className="text-[12px] text-muted">held {relativeTime(r.created_at)}</span>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <p className="text-[12px] text-muted">
            “Which PO?” holds can be answered on the run page: choose the PO and every check runs again.
            Other resolutions (record the call-back, approve with a reason) are the next step; today they happen
            outside the app and the invoice is re-run.
          </p>
        </>
      )}
    </Page>
  );
}

export function PolicyPage() {
  const policy = usePolling<PolicyOut>("/policy", 0);
  return (
    <Page
      eyebrow="Rules"
      title="Policy"
      subtitle="The rules every decision follows. Each decision records the version it was made under."
    >
      {policy.state === "ready" && <PolicySummary p={policy.data.policy} />}
      {policy.state === "ready" ? (
        <div className="overflow-hidden rounded-[var(--radius-card)] border border-line">
          <div className="flex items-center justify-between border-b border-line bg-subtle px-4 py-2.5">
            <span className="eyebrow">The policy file (versioned)</span>
            <Pill mono tone="blue">
              v{policy.data.version}
            </Pill>
          </div>
          <pre className="max-h-[420px] overflow-auto px-4 py-4 font-mono text-[13px] leading-relaxed text-ink">
            {policy.data.yaml}
          </pre>
        </div>
      ) : (
        <EmptyState icon={ScrollText} title="Loading policy…" body="Reading the active policy version." />
      )}
    </Page>
  );
}

/** The policy in plain words, from the parsed values (the file below is the source of truth). */
function PolicySummary({ p }: { p: PolicyOut["policy"] }) {
  const n = (x: string) => Number(x).toLocaleString("en-IN");
  const rates = Object.entries(p.tax_master.hsn_gst_rate).map(([hsn, r]) =>
    Array.isArray(r) ? `${hsn}: ${r.map((x) => `${Number(x.rate)}% from ${x.from_}`).join(", then ")}` : `${hsn}: ${Number(r)}%`,
  );
  const rules: [string, string][] = [
    ["Price", `A line's price may differ from the PO price by up to ${Number(p.tolerances.price_pct)}% or ₹${n(p.tolerances.price_abs_inr)}, whichever is lower, in either direction.`],
    ["Quantity", p.matching.three_way ? "Billed quantity can't exceed what was ordered or what was received (3-way match)." : "Billed quantity can't exceed what was ordered."],
    ["No PO printed", p.matching.allow_inferred_po ? "Approved only when exactly one open PO fits every line; two or more fits ask which." : "Always held for a person to confirm the PO."],
    ["Duplicates", `Compared with this vendor's invoices from the last ${p.duplicates.window_days} days; a close match holds.`],
    ["Bank details", `A bank account not verified in the vendor master: ${p.risk.bank_details_changed}. Changes are confirmed by phone, never from an invoice.`],
    ["Approval limit", `Above ₹${n(p.approvals.second_approver_over_inr)} a second approver signs off.`],
    ["GST rate by HSN", rates.join(" · ")],
  ];
  return (
    <div className="mb-6 overflow-hidden rounded-[var(--radius-card)] border border-line">
      <dl className="divide-y divide-line">
        {rules.map(([k, v]) => (
          <div key={k} className="grid gap-1 px-4 py-3 sm:grid-cols-[160px_1fr] sm:gap-4">
            <dt className="text-[13px] font-medium text-ink">{k}</dt>
            <dd className="text-[14px] text-text">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function LedgerPage() {
  const pos = usePolling<PurchaseOrderOut[]>("/master/purchase-orders", 5000);
  const health = useHealth(60_000);
  const local = health.state === "ready" && health.data.env === "local";
  const [busy, setBusy] = useState(false);
  return (
    <Page
      eyebrow="Systems of record"
      title="PO ledger"
      subtitle="Every purchase order line: ordered, received and already billed. Invoices are checked against this, not in isolation."
      actions={
        local ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              if (!window.confirm("Reset demo data? This deletes all runs and postings and reseeds the POs.")) return;
              setBusy(true);
              void resetDemo().finally(() => window.location.reload());
            }}
            className="min-h-10 rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40"
          >
            Reset demo data
          </button>
        ) : undefined
      }
    >
      {pos.state === "ready" && (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line">
          <table className="w-full text-[14px]">
            <thead className="bg-subtle">
              <tr className="border-b border-line">
                {["PO", "Vendor", "Line", "Billed of ordered", "Ordered", "Received", "Billed", "Open"].map((h, i) => (
                  <th key={h} className={`eyebrow px-4 py-2.5 font-normal ${i >= 4 ? "text-right" : "text-left"}`}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {pos.data.flatMap((po) =>
                po.lines.map((ln, i) => (
                  <tr key={`${po.number}-${ln.line_no}`} className="border-b border-line last:border-0">
                    <td className="px-4 py-2.5 font-mono text-[13px] text-ink">{i === 0 ? po.number : ""}</td>
                    <td className="px-4 py-2.5 text-muted">{i === 0 ? po.vendor : ""}</td>
                    <td className="max-w-[280px] truncate px-4 py-2.5 text-text">{ln.description}</td>
                    <td className="min-w-[200px] px-4 py-2.5">
                      <UsageBar ordered={ln.qty} received={ln.received} before={ln.billed} />
                    </td>
                    <td className="num px-4 py-2.5 text-right">{ln.qty}</td>
                    <td className="num px-4 py-2.5 text-right">{ln.received}</td>
                    <td className={`num px-4 py-2.5 text-right ${ln.billed > 0 ? "font-medium text-ink" : "text-muted"}`}>{ln.billed}</td>
                    <td className={`num px-4 py-2.5 text-right ${ln.qty - ln.billed === 0 ? "text-muted" : "text-ink"}`}>{ln.qty - ln.billed}</td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      )}
      {pos.state === "ready" && pos.data.length > 0 && <UsageLegend withThisInvoice={false} />}
    </Page>
  );
}

