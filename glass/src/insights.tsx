import { Check as CheckIcon, Gauge, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { AuditBadge } from "./components/AuditBadge";
import { EmptyState, Page, Section } from "./components/Page";
import { OutcomeNote, Pill } from "./components/Pill";
import { FilterChips, NoMatches, SearchBox, SortTh } from "./components/Table";
import { type Outcome, usePolling } from "./lib/api";
import { OUTCOME, money, reasonText, relativeTime, seconds, usd } from "./lib/format";
import { OUTCOME_RANK, amount, countBy, matchesQuery, sortRows, type Sort } from "./lib/table";

interface ScoreRow {
  file: string;
  note: string;
  expected: string;
  expected_reasons?: string[];
  run: string | null;
  got?: string;
  reasons?: string[];
  match?: boolean;
  system_error?: boolean;
  fields_ok?: number;
  fields_total?: number;
  read_cost_usd?: string;
  read_latency_ms?: number;
}

interface Scorecard {
  label: string;
  evaluated: number;
  total_cases: number;
  decisions_matched: number;
  system_errors: number;
  wrong_approvals: number;
  wrong_approval_upper_bound_95: number | null;
  touchless_on_approvable: string;
  unnecessary_holds: number;
  fields: string;
  cost_per_invoice_usd: string | null;
  cost_basis: string;
  read_latency_p50_ms: number | null;
  read_latency_p95_ms: number | null;
  failed_reads: number;
  latency_note: string;
  rows: ScoreRow[];
}

interface RecentRun {
  id: string;
  created_at: string;
  outcome: Outcome | null;
  invoice_number: string | null;
  vendor_name: string | null;
  total: string | null;
  headline: string | null;
  rerun: boolean;
}

interface Dashboard {
  invoices: number;
  approved: number;
  held: number;
  rejected: number;
  routed: number;
  money_held_for_risk_inr: string;
  money_note: string;
  holds_by_reason: Record<string, number>;
  reason_labels: Record<string, string>;
  recent: RecentRun[];
  avg_cost_per_invoice_usd: string;
  median_decision_seconds: number | null;
}

/** A headline number. Good or bad is said in words on a labelled chip (icon + text + tint), never by
 * colouring the number: dark green on white reads as black. */
function Tile({ label, value, hint, status }: { label: string; value: string; hint?: string; status?: { tone: "good" | "bad"; text: string } }) {
  return (
    <div className="rounded-[var(--radius-card)] border border-line p-4">
      <div className="eyebrow">{label}</div>
      <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="num text-[clamp(1.25rem,2.1vw,1.75rem)] leading-none font-medium tracking-tight text-ink">{value}</span>
        {status && (
          <span
            className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
              status.tone === "good" ? "border-approved-edge bg-approved text-approved-ink" : "border-rejected-edge bg-rejected text-rejected-ink"
            }`}
          >
            {status.tone === "good" ? <CheckIcon className="size-3" strokeWidth={2.5} aria-hidden /> : <X className="size-3" strokeWidth={2.5} aria-hidden />}
            {status.text}
          </span>
        )}
      </div>
      {hint && <div className="mt-2 text-[12px] text-muted">{hint}</div>}
    </div>
  );
}

type ScoreFilter = "all" | "match" | "mismatch" | "notrun";
const SCORE_FILTERS: { key: ScoreFilter; label: string; keep: (r: ScoreRow) => boolean }[] = [
  { key: "all", label: "All cases", keep: () => true },
  { key: "match", label: "As expected", keep: (r) => !!r.run && !!r.match },
  { key: "mismatch", label: "Not as expected", keep: (r) => !!r.run && !r.match },
  { key: "notrun", label: "Not run", keep: (r) => !r.run },
];

export function ScorecardPage() {
  const sc = usePolling<Scorecard>("/scorecard", 10_000);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<ScoreFilter>("all");
  const [sort, setSort] = useState<Sort>(null);
  const rows = sc.state === "ready" ? sc.data.rows : [];
  const searched = rows.filter((r) => matchesQuery(query, r.file, r.note, r.expected, r.got, ...(r.reasons ?? []), ...(r.expected_reasons ?? [])));
  const counts = countBy(searched, Object.fromEntries(SCORE_FILTERS.map((f) => [f.key, f.keep])));
  const keep = SCORE_FILTERS.find((f) => f.key === filter)?.keep ?? (() => true);
  const shown = sortRows(searched.filter(keep), sort, {
    ok: (r) => (r.run ? (r.match ? 1 : 0) : null),
    file: (r) => r.file,
    expected: (r) => OUTCOME_RANK[r.expected] ?? null,
    got: (r) => (r.got ? (OUTCOME_RANK[r.got] ?? null) : null),
    fields: (r) => (r.fields_total ? (r.fields_ok ?? 0) / r.fields_total : null),
    cost: (r) => amount(r.read_cost_usd),
    read: (r) => r.read_latency_ms ?? null,
  });
  const reset = () => {
    setQuery("");
    setFilter("all");
  };
  return (
    <Page eyebrow="Evaluation" title="Scorecard" subtitle="The latest run of every demo invoice, checked against its labelled expected decision and reasons.">
      {sc.state === "loading" ? (
        <EmptyState icon={ShieldCheck} title="Loading scorecard…" body="Comparing runs with ground truth." />
      ) : sc.state === "error" ? (
        <EmptyState icon={ShieldCheck} title="Couldn't load the scorecard" body={`${sc.error}. Retrying every few seconds.`} />
      ) : sc.data.evaluated === 0 ? (
        <EmptyState icon={ShieldCheck} title="No demo invoices run yet" body="Run the demo set (python3 eval/live_run.py) or upload the invoices in eval/data/invoices." />
      ) : (
        <>
          <div className="mb-4 rounded-xl border border-held-edge bg-held/50 px-4 py-2.5 text-[13px] text-held-ink">{sc.data.label}</div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile
              label="Wrong approvals"
              value={String(sc.data.wrong_approvals)}
              status={sc.data.wrong_approvals === 0 ? { tone: "good", text: "None" } : { tone: "bad", text: "Investigate" }}
              hint={sc.data.wrong_approval_upper_bound_95 !== null ? `0 seen, but at n=${sc.data.evaluated} the true rate could still be up to ≈${Math.round(sc.data.wrong_approval_upper_bound_95 * 100)}% (95%)` : undefined}
            />
            <Tile label="Decisions as expected" value={`${sc.data.decisions_matched}/${sc.data.evaluated}`} hint="Outcome and every expected reason" />
            <Tile label="Touchless (approvable)" value={sc.data.touchless_on_approvable} hint={`${sc.data.unnecessary_holds} unnecessary holds`} />
            <Tile label="Fields read correctly" value={sc.data.fields} hint={`${sc.data.system_errors} reader/system errors`} />
            <Tile label="Cost per invoice" value={usd(sc.data.cost_per_invoice_usd)} hint="Both readers, one read" />
            <Tile label="Read time p50" value={seconds(sc.data.read_latency_p50_ms ?? undefined)} hint="Slower of the two parallel readers" />
            <Tile label="Read time p95" value={seconds(sc.data.read_latency_p95_ms ?? undefined)} hint={`${sc.data.failed_reads} failed reads not included`} />
            <Tile label="Cases run" value={`${sc.data.evaluated}/${sc.data.total_cases}`} />
          </div>
          <p className="mt-2 text-[12px] text-muted">Cost basis: {sc.data.cost_basis}.</p>

          <div className="mt-8 mb-3 flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search file, note or reason" />
            <FilterChips label="Filter cases" options={SCORE_FILTERS} value={filter} onChange={setFilter} counts={counts} />
          </div>
          <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line">
            <table className="w-full text-[13px]">
              <thead className="bg-subtle">
                <tr className="border-b border-line">
                  <SortTh label="✓" k="ok" sort={sort} onSort={setSort} pad="px-3" />
                  <SortTh label="Invoice" k="file" sort={sort} onSort={setSort} pad="px-3" />
                  <SortTh label="Expected (reasons)" k="expected" sort={sort} onSort={setSort} pad="px-3" />
                  <SortTh label="Got (reasons)" k="got" sort={sort} onSort={setSort} pad="px-3" />
                  <SortTh label="Fields" k="fields" sort={sort} onSort={setSort} pad="px-3" align="right" />
                  <SortTh label="Cost" k="cost" sort={sort} onSort={setSort} pad="px-3" align="right" />
                  <SortTh label="Read" k="read" sort={sort} onSort={setSort} pad="px-3" align="right" />
                </tr>
              </thead>
              <tbody>
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={7}>
                      <NoMatches onReset={reset} what="cases" />
                    </td>
                  </tr>
                )}
                {shown.map((r) => (
                  <tr key={r.file} className="border-b border-line last:border-0 align-top">
                    <td className="px-3 py-2.5">
                      {r.run ? r.match ? <CheckIcon className="size-4 text-approved-ink" aria-label="as expected" /> : <X className="size-4 text-rejected-ink" aria-label="mismatch" /> : <span className="text-faint">–</span>}
                    </td>
                    <td className="px-3 py-2.5">
                      {r.run ? <Link to={`/runs/${r.run}`} className="font-mono text-ink hover:underline">{r.file}</Link> : <span className="font-mono text-muted">{r.file}</span>}
                      <div className="mt-0.5 max-w-[320px] text-[12px] text-muted">{r.note}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <OutcomeAndReasons outcome={r.expected} reasons={r.expected_reasons} />
                    </td>
                    <td className="px-3 py-2.5">{r.got ? <OutcomeAndReasons outcome={r.got} reasons={r.reasons} /> : <span className="text-faint">not run</span>}</td>
                    <td className="num whitespace-nowrap px-3 py-2.5 text-right">{r.fields_total ? `${r.fields_ok}/${r.fields_total}` : ""}</td>
                    <td className="num whitespace-nowrap px-3 py-2.5 text-right">{r.read_cost_usd ? usd(r.read_cost_usd) : ""}</td>
                    <td className="num whitespace-nowrap px-3 py-2.5 text-right">{r.read_latency_ms ? seconds(r.read_latency_ms) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Page>
  );
}

export function DashboardPage() {
  const d = usePolling<Dashboard>("/dashboard", 10_000);
  const sc = usePolling<Scorecard>("/scorecard", 10_000);
  const [minutes, setMinutes] = useState(12);
  const [review, setReview] = useState(2);
  const [hourly, setHourly] = useState(600);
  const [perMonth, setPerMonth] = useState(500);

  if (d.state === "loading") return <Page eyebrow="Performance" title="Dashboard"><EmptyState icon={Gauge} title="Loading…" body="Reading the latest runs." /></Page>;
  if (d.state === "error") return <Page eyebrow="Performance" title="Dashboard"><EmptyState icon={Gauge} title="Couldn't load the dashboard" body={`${d.error}. Retrying every few seconds.`} /></Page>;
  const x = d.data;
  const touches = x.held + x.rejected + x.routed;
  const manualHours = (x.invoices * minutes) / 60;
  const actualHours = (touches * review) / 60;
  const saved = Math.max(0, manualHours - actualHours);
  const aiCost = Number(x.avg_cost_per_invoice_usd);
  const touchRate = x.invoices ? touches / x.invoices : 0;
  const monthHoursSaved = Math.max(0, (perMonth * minutes) / 60 - (perMonth * touchRate * review) / 60);
  const card = sc.state === "ready" && sc.data.evaluated > 0 ? sc.data : null;
  const seededProblems = card ? card.rows.filter((r) => r.run && r.expected !== "approve").length : 0;

  return (
    <Page eyebrow="Performance" title="Dashboard" subtitle="What the clerk did, what it protected, and what that's worth. Latest run per invoice.">
      <AuditBadge />
      {x.invoices === 0 ? (
        <EmptyState icon={Gauge} title="No runs to measure yet" body="Metrics appear after the first invoices are processed." />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {card ? (
              <Tile label="Touchless on approvable" value={card.touchless_on_approvable} status={card.unnecessary_holds === 0 ? { tone: "good", text: "No extra holds" } : { tone: "bad", text: `${card.unnecessary_holds} extra holds` }} hint={`Clean demo invoices approved with no human touch; ${card.unnecessary_holds} unnecessary holds`} />
            ) : (
              <Tile label="Invoices decided" value={String(x.invoices)} hint={`${x.approved} approved · ${x.held} held · ${x.rejected} rejected`} />
            )}
            <Tile
              label="Touchless overall"
              value={`${Math.round((x.approved / x.invoices) * 100)}%`}
              hint={`${x.approved} approved · ${x.held} held of ${x.invoices}${card ? `; ${seededProblems} of the ${card.evaluated} demo invoices are seeded problems, held by design` : ""}`}
            />
            <Tile label="Seeded risky invoices held" value={money(x.money_held_for_risk_inr)} hint="Demo value: duplicates, over-billing, bank changes, bad maths. Not real savings." />
            <Tile label="Median decision time" value={x.median_decision_seconds ? `${x.median_decision_seconds} s` : "—"} hint="Upload to decision; a replay counts its original read" />
          </div>

          <div className="mt-8">
            <Section label="Decisions">
              <OutcomeBar approved={x.approved} held={x.held} rejected={x.rejected} routed={x.routed} />
            </Section>
            <Section label="Why invoices hold">
              <ReasonBars counts={x.holds_by_reason} labels={x.reason_labels} />
            </Section>
            <Section label="ROI">
              <div className="grid gap-6 lg:grid-cols-[1fr_1fr]">
                <div className="space-y-3 text-[14px]">
                  <Assumption label="Manual minutes per invoice" value={minutes} onChange={setMinutes} />
                  <Assumption label="Review minutes per hold" value={review} onChange={setReview} />
                  <Assumption label="Loaded cost per hour (₹)" value={hourly} onChange={setHourly} />
                  <Assumption label="Invoices per month (projection)" value={perMonth} onChange={setPerMonth} step={50} />
                  <p className="text-[12px] text-muted">
                    Edit the assumptions; the numbers recompute. The
                    projection uses this demo set's touch rate ({Math.round(touchRate * 100)}%), which is seeded with problems on
                    purpose; real vendors' invoices will hold more often at first, mainly on tax lines.
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <Tile label="Hours saved" value={saved.toFixed(1)} hint={`${manualHours.toFixed(1)} h manual vs ${actualHours.toFixed(1)} h on exceptions`} />
                  <Tile label="Labour saved" value={money(String(saved * hourly))} />
                  <Tile label="Reader cost / invoice" value={usd(aiCost)} hint="Model and OCR API calls only, at list prices; no labour or hosting" />
                  <Tile label="Human touches" value={`${touches}/${x.invoices}`} hint="Each with one specific question" />
                  <Tile
                    label={`At ${perMonth} invoices a month`}
                    value={`${monthHoursSaved.toFixed(0)} h`}
                    hint={`≈ ${money(String(Math.round(monthHoursSaved * hourly)))} of AP time a month, for ~${usd(aiCost * perMonth)} of AI`}
                  />
                </div>
              </div>
            </Section>
            <Section label="Recent runs">
              <div className="overflow-hidden rounded-[var(--radius-card)] border border-line">
                <table className="w-full text-[13px]">
                  <thead className="bg-subtle">
                    <tr className="border-b border-line text-left">
                      {["When", "Invoice", "Vendor", "Total", "Decision"].map((h, i) => (
                        <th key={h} className={`eyebrow px-3 py-2 font-normal ${i === 3 ? "text-right" : ""}`}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {x.recent.map((r) => (
                      <tr key={r.id} className="border-b border-line last:border-0 hover:bg-subtle">
                        <td className="whitespace-nowrap px-3 py-2 text-muted">{relativeTime(r.created_at)}</td>
                        <td className="px-3 py-2">
                          <Link to={`/runs/${r.id}`} className="font-medium text-ink hover:underline">{r.invoice_number ?? "—"}</Link>
                          {r.rerun && <span className="ml-2 text-[11px] text-muted">re-run</span>}
                        </td>
                        <td className="max-w-[200px] truncate px-3 py-2 text-text">{r.vendor_name ?? "—"}</td>
                        <td className="num px-3 py-2 text-right text-ink">{money(r.total)}</td>
                        <td className="px-3 py-2">
                          {r.outcome && r.outcome !== "approve" && r.headline ? (
                            <OutcomeNote tone={OUTCOME[r.outcome].tone} label={OUTCOME[r.outcome].label}>
                              {reasonText(r.headline)}
                            </OutcomeNote>
                          ) : (
                            r.outcome && <Pill tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Pill>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          </div>
        </>
      )}
    </Page>
  );
}

/** One slim bar of every decision, split by outcome; each part labelled with its count. */
function OutcomeBar({ approved, held, rejected, routed }: { approved: number; held: number; rejected: number; routed: number }) {
  const parts = [
    { key: "Approved", n: approved, cls: "bg-approved-mark" },
    { key: "Held", n: held, cls: "bg-held-mark" },
    { key: "Rejected", n: rejected, cls: "bg-coral" },
    { key: "Routed", n: routed, cls: "bg-faint" },
  ].filter((p) => p.n > 0);
  const total = parts.reduce((a, p) => a + p.n, 0) || 1;
  return (
    <div>
      <div className="flex h-2.5 gap-[2px]" role="img" aria-label={parts.map((p) => `${p.key} ${p.n}`).join(", ")}>
        {parts.map((p) => (
          <div key={p.key} className={`rounded-[3px] ${p.cls}`} style={{ width: `${(p.n / total) * 100}%` }} title={`${p.key}: ${p.n} of ${total}`} />
        ))}
      </div>
      <div className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-[13px] text-muted">
        {parts.map((p) => (
          <span key={p.key} className="inline-flex items-center gap-1.5">
            <span className={`inline-block size-2 rounded-[2px] ${p.cls}`} aria-hidden />
            {p.key} <span className="num text-ink">{p.n}</span>
            <span className="num">({Math.round((p.n / total) * 100)}%)</span>
          </span>
        ))}
      </div>
    </div>
  );
}

/** An outcome with its reason codes, as one note; a plain pill when there are no reasons. */
function OutcomeAndReasons({ outcome, reasons }: { outcome: string; reasons?: string[] }) {
  const o = OUTCOME[outcome as keyof typeof OUTCOME];
  if (!reasons?.length) return <Pill tone={o?.tone ?? "neutral"}>{o?.label ?? outcome}</Pill>;
  return (
    <OutcomeNote tone={o?.tone ?? "neutral"} label={o?.label ?? outcome}>
      <span className="font-mono text-[11px] [overflow-wrap:anywhere]">{reasons.join(", ")}</span>
    </OutcomeNote>
  );
}

/** Hold reasons ranked by count: the longest bar is the first thing to fix. */
function ReasonBars({ counts, labels }: { counts: Record<string, number>; labels: Record<string, string> }) {
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...rows.map(([, n]) => n));
  if (!rows.length) return <p className="text-[14px] text-muted">No holds.</p>;
  return (
    <ul className="space-y-2">
      {rows.map(([code, n]) => (
        <li key={code} className="grid grid-cols-[minmax(0,1.6fr)_minmax(64px,1fr)_auto] items-center gap-3 text-[13px]" title={code}>
          <span className="truncate text-text">{labels[code] ?? code}</span>
          <span className="h-2 rounded-[3px] bg-sunken">
            <span className="block h-full rounded-[3px] bg-muted" style={{ width: `${(n / max) * 100}%` }} />
          </span>
          <span className="num w-6 text-right text-ink">{n}</span>
        </li>
      ))}
    </ul>
  );
}

function Assumption({ label, value, onChange, step = 1 }: { label: string; value: number; onChange: (v: number) => void; step?: number }) {
  return (
    <label className="flex items-center justify-between gap-4 border-b border-line pb-2">
      <span className="text-muted">{label}</span>
      <input type="number" min={0} step={step} value={value} onChange={(e) => onChange(Math.max(0, Number(e.target.value) || 0))} className="num w-24 rounded-lg border border-line-strong px-2 py-1 text-right text-ink" />
    </label>
  );
}
