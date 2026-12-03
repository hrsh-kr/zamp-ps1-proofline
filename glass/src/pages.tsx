import { ClipboardCheck, ScrollText } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, Page } from "./components/Page";
import { OutcomeNote, Pill } from "./components/Pill";
import { FilterChips, NoMatches, SearchBox, SortSelect, SortTh } from "./components/Table";
import { UsageBar, UsageLegend } from "./components/UsageBar";
import { amount, countBy, matchesQuery, sortRows, type Sort } from "./lib/table";

import { resetDemo, useHealth, usePolling, type PolicyOut, type PurchaseOrderOut, type RunSummary } from "./lib/api";
import { money, reasonText, relativeTime } from "./lib/format";

const OWNER_ORDER = ["Treasury", "Buyer", "Procurement", "AP clerk", "Vendor", "Controller"];

type ReviewSort = "oldest" | "newest" | "largest" | "smallest";
const REVIEW_SORTS: { key: ReviewSort; label: string }[] = [
  { key: "oldest", label: "Oldest first" },
  { key: "newest", label: "Newest first" },
  { key: "largest", label: "Largest amount" },
  { key: "smallest", label: "Smallest amount" },
];

export function ReviewPage() {
  const q = usePolling<RunSummary[]>("/review", 5_000);
  const [owner, setOwner] = useState("all");
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<ReviewSort>("oldest");
  const all = q.state === "ready" ? q.data : [];
  const ownerOf = (r: RunSummary) => r.owner ?? "AP clerk";
  const rank = (o: string) => (OWNER_ORDER.includes(o) ? OWNER_ORDER.indexOf(o) : OWNER_ORDER.length);
  // The four everyday owners always show (zero or not), plus any other owner with holds today.
  const owners = [...new Set(["Treasury", "Buyer", "AP clerk", "Vendor", ...all.map(ownerOf)])].sort((a, b) => rank(a) - rank(b));
  const searched = all.filter((r) => matchesQuery(query, r.invoice_number, r.vendor_name, r.filename, r.headline, r.question, r.total));
  const counts = countBy(searched, { all: () => true, ...Object.fromEntries(owners.map((o) => [o, (r: RunSummary) => ownerOf(r) === o])) });
  const shown = sortRows(
    searched.filter((r) => owner === "all" || ownerOf(r) === owner),
    { key: order, dir: order === "newest" || order === "largest" ? "desc" : "asc" },
    { oldest: (r) => r.created_at, newest: (r) => r.created_at, largest: (r) => amount(r.total), smallest: (r) => amount(r.total) },
  );
  const groups = owners.map((o) => [o, shown.filter((r) => ownerOf(r) === o)] as const).filter(([, rows]) => rows.length);
  const reset = () => {
    setQuery("");
    setOwner("all");
  };
  return (
    <Page
      eyebrow="Exceptions"
      title="Review"
      subtitle="Every held invoice, grouped by who has to answer, each with one specific question."
    >
      {q.state === "loading" ? (
        <EmptyState icon={ClipboardCheck} title="Loading the queue…" body="Collecting held invoices." />
      ) : q.state === "error" ? (
        <EmptyState icon={ClipboardCheck} title="Couldn't load the queue" body={`${q.error}. Retrying every few seconds.`} />
      ) : all.length === 0 ? (
        <EmptyState
          icon={ClipboardCheck}
          title="Nothing to review"
          body="No invoice is on hold. When one can't be proven, it lands here with the evidence already assembled."
        />
      ) : (
        <>
          {q.stale && <p role="alert" className="mb-3 text-[13px] text-held-ink">Couldn't refresh ({q.stale}); showing the last copy.</p>}
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search invoice no., vendor, reason or question" />
            <SortSelect options={REVIEW_SORTS} value={order} onChange={setOrder} />
          </div>
          <div className="mb-6">
            <FilterChips
              label="Filter by who must answer"
              options={[{ key: "all", label: "All" }, ...owners.map((o) => ({ key: o, label: o }))]}
              value={owner}
              onChange={setOwner}
              counts={counts}
            />
          </div>
          {groups.length === 0 ? (
            <div className="rounded-[var(--radius-card)] border border-line">
              <NoMatches onReset={reset} what="held invoices" />
            </div>
          ) : (
            groups.map(([o, rows]) => (
              <section key={o} className="mb-8">
                <h2 className="eyebrow mb-2">
                  For {o} · {rows.length}
                </h2>
                <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line">
                  {rows.map((r) => (
                    <li key={r.id}>
                      <Link to={`/runs/${r.id}`} className="grid gap-1 px-4 py-3.5 hover:bg-subtle sm:grid-cols-[minmax(0,1fr)_auto]">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                            <span className="text-[15px] font-medium text-ink">{r.invoice_number ?? r.filename}</span>
                            <span className="truncate text-[13px] text-muted">{r.vendor_name ?? "Vendor not read"}</span>
                            {r.channel && <Pill mono>by email</Pill>}
                          </div>
                          {r.headline && (
                            <div className="mt-1.5">
                              <OutcomeNote inline tone="held" label="Held">
                                {reasonText(r.headline)}
                              </OutcomeNote>
                            </div>
                          )}
                          {r.question && (
                            <div className="mt-1.5 text-[14px] text-ink">
                              <span className="eyebrow mr-2">Question</span>
                              {r.question}
                            </div>
                          )}
                        </div>
                        <div className="flex items-start gap-4 text-right sm:flex-col sm:items-end sm:gap-1">
                          <span className="num text-[15px] text-ink">{money(r.total, r.currency ?? "INR")}</span>
                          <span className="text-[12px] text-muted">{relativeTime(r.created_at)}</span>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            ))
          )}
          <p className="text-[12px] text-muted">
            Open an invoice to answer it: choose the PO for a “which PO?” hold, give the second approval for one over the approval
            limit, or close it as rejected. Bank changes and duplicates are fixed at the source and run again.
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
    ["Freight and packing", Number(p.matching.extra_charge_max_pct) > 0 ? `A freight, packing or delivery line that isn't on the PO is accepted up to ${Number(p.matching.extra_charge_max_pct)}% of the goods billed; more holds.` : "Any line that isn't on the PO holds, freight included."],
    ["No PO printed", p.matching.allow_inferred_po ? "Approved only when exactly one open PO fits every line; two or more fits ask which." : "Always held for a person to confirm the PO."],
    ["Duplicates", `Compared with this vendor's invoices from the last ${p.duplicates.window_days} days; a close match holds.`],
    ["Bank details", "A bank account not verified in the vendor master always holds, and is never overridable in the app. Changes are confirmed by phone, never from an invoice."],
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

type LedgerFilter = "all" | "open" | "billed" | "awaiting";
type LedgerRow = { po: string; vendor: string; status: string; first: boolean } & PurchaseOrderOut["lines"][number];

const LEDGER_FILTERS: { key: LedgerFilter; label: string; keep: (r: LedgerRow) => boolean }[] = [
  { key: "all", label: "All lines", keep: () => true },
  { key: "open", label: "Open", keep: (r) => r.qty - r.billed > 0 },
  { key: "billed", label: "Fully billed", keep: (r) => r.billed >= r.qty },
  { key: "awaiting", label: "Awaiting goods", keep: (r) => r.received < r.qty },
];

export function LedgerPage() {
  const pos = usePolling<PurchaseOrderOut[]>("/master/purchase-orders", 5000);
  const health = useHealth(60_000);
  const local = health.state === "ready" && health.data.env === "local";
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<LedgerFilter>("all");
  const [sort, setSort] = useState<Sort>(null);
  const rows: LedgerRow[] =
    pos.state === "ready"
      ? pos.data.flatMap((po) => po.lines.map((ln, i) => ({ ...ln, po: po.number, vendor: po.vendor, status: po.status, first: i === 0 })))
      : [];
  const searched = rows.filter((r) => matchesQuery(query, r.po, r.vendor, r.description));
  const counts = countBy(searched, Object.fromEntries(LEDGER_FILTERS.map((f) => [f.key, f.keep])));
  const keep = LEDGER_FILTERS.find((f) => f.key === filter)?.keep ?? (() => true);
  const shown = sortRows(searched.filter(keep), sort, {
    po: (r) => r.po,
    vendor: (r) => r.vendor,
    line: (r) => r.description,
    use: (r) => (r.qty ? r.billed / r.qty : null),
    ordered: (r) => r.qty,
    received: (r) => r.received,
    billed: (r) => r.billed,
    open: (r) => r.qty - r.billed,
  });
  // In the default order, lines sit under their PO; once sorted or filtered, every row names its PO.
  const grouped = !sort && filter === "all" && !query;
  const reset = () => {
    setQuery("");
    setFilter("all");
  };
  const cols: [string, string, boolean][] = [
    ["PO", "po", false],
    ["Vendor", "vendor", false],
    ["Line", "line", false],
    ["Billed of ordered", "use", false],
    ["Ordered", "ordered", true],
    ["Received", "received", true],
    ["Billed", "billed", true],
    ["Open", "open", true],
  ];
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
              resetDemo()
                .then(() => window.location.reload())
                .catch((err: unknown) => {
                  window.alert(`Reset failed: ${err instanceof Error ? err.message : String(err)}`);
                  setBusy(false);
                });
            }}
            className="min-h-10 rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40"
          >
            Reset demo data
          </button>
        ) : undefined
      }
    >
      {pos.state === "loading" && <EmptyState icon={ScrollText} title="Loading purchase orders…" body="Reading the PO ledger." />}
      {pos.state === "error" && <EmptyState icon={ScrollText} title="Couldn't load the PO ledger" body={`${pos.error}. Retrying every few seconds.`} />}
      {pos.state === "ready" && (
        <>
          {pos.stale && <p role="alert" className="mb-3 text-[13px] text-held-ink">Couldn't refresh ({pos.stale}); showing the last copy.</p>}
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search PO, vendor or item" />
            <FilterChips label="Filter PO lines" options={LEDGER_FILTERS} value={filter} onChange={setFilter} counts={counts} />
          </div>
          <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line">
            <table className="w-full text-[14px]">
              <thead className="bg-subtle">
                <tr className="border-b border-line">
                  {cols.map(([h, k, right]) => (
                    <SortTh key={k} label={h} k={k} sort={sort} onSort={setSort} align={right ? "right" : "left"} pad="px-3" />
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={8}>
                      <NoMatches onReset={reset} what="PO lines" />
                    </td>
                  </tr>
                )}
                {shown.map((ln) => (
                  <tr key={`${ln.po}-${ln.line_no}`} className="border-b border-line last:border-0">
                    <td className="px-3 py-2.5 font-mono text-[13px] text-ink">{!grouped || ln.first ? ln.po : ""}</td>
                    <td className="px-3 py-2.5 text-muted">{!grouped || ln.first ? ln.vendor : ""}</td>
                    <td className="max-w-[280px] truncate px-3 py-2.5 text-text" title={ln.description}>
                      {ln.description}
                    </td>
                    <td className="min-w-[150px] px-3 py-2.5">
                      <UsageBar ordered={ln.qty} received={ln.received} before={ln.billed} />
                    </td>
                    <td className="num px-3 py-2.5 text-right">{ln.qty}</td>
                    <td className="num px-3 py-2.5 text-right">{ln.received}</td>
                    <td className={`num px-3 py-2.5 text-right ${ln.billed > 0 ? "font-medium text-ink" : "text-muted"}`}>{ln.billed}</td>
                    <td className={`num px-3 py-2.5 text-right ${ln.qty - ln.billed === 0 ? "text-muted" : "text-ink"}`}>{ln.qty - ln.billed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length > 0 && <UsageLegend withThisInvoice={false} />}
        </>
      )}
    </Page>
  );
}

