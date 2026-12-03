import { Check as CheckIcon, Gauge, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, Page, Section } from "./components/Page";
import { Pill } from "./components/Pill";
import { type Outcome, usePolling } from "./lib/api";
import { OUTCOME, money, reasonText, relativeTime, seconds, usd } from "./lib/format";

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

function Tile({ label, value, hint, tone }: { label: string; value: string; hint?: string; tone?: "good" | "bad" }) {
  return (
    <div className="rounded-[var(--radius-card)] border border-line p-4">
      <div className="eyebrow">{label}</div>
      <div className={`num mt-2 text-[28px] leading-none font-medium tracking-tight ${tone === "bad" ? "text-rejected-ink" : tone === "good" ? "text-approved-ink" : "text-ink"}`}>
        {value}
      </div>
      {hint && <div className="mt-2 text-[12px] text-muted">{hint}</div>}
    </div>
  );
}

export function ScorecardPage() {
  const sc = usePolling<Scorecard>("/scorecard", 10_000);
  return (
    <Page eyebrow="Evaluation" title="Scorecard" subtitle="The latest run of every demo invoice, checked against its labelled expected decision and reasons.">
      {sc.state !== "ready" ? (
        <EmptyState icon={ShieldCheck} title="Loading scorecard…" body="Comparing runs with ground truth." />
      ) : sc.data.evaluated === 0 ? (
        <EmptyState icon={ShieldCheck} title="No demo invoices run yet" body="Run the demo set (python3 eval/live_run.py) or upload the invoices in eval/data/invoices." />
      ) : (
        <>
          <div className="mb-4 rounded-xl border border-held-edge bg-held/50 px-4 py-2.5 text-[13px] text-held-ink">{sc.data.label}</div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile
              label="Wrong approvals"
              value={String(sc.data.wrong_approvals)}
              tone={sc.data.wrong_approvals === 0 ? "good" : "bad"}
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

          <div className="mt-8 overflow-x-auto rounded-[var(--radius-card)] border border-line">
            <table className="w-full text-[13px]">
              <thead className="bg-subtle">
                <tr className="border-b border-line">
                  {["", "Invoice", "Expected", "Got", "Reasons", "Fields", "Cost", "Read"].map((h, i) => (
                    <th key={i} className={`eyebrow px-3 py-2.5 font-normal ${i >= 5 ? "text-right" : "text-left"}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sc.data.rows.map((r) => (
                  <tr key={r.file} className="border-b border-line last:border-0 align-top">
                    <td className="px-3 py-2.5">
                      {r.run ? r.match ? <CheckIcon className="size-4 text-approved-ink" aria-label="as expected" /> : <X className="size-4 text-rejected-ink" aria-label="mismatch" /> : <span className="text-faint">–</span>}
                    </td>
                    <td className="px-3 py-2.5">
                      {r.run ? <Link to={`/runs/${r.run}`} className="font-mono text-ink hover:underline">{r.file}</Link> : <span className="font-mono text-muted">{r.file}</span>}
                      <div className="mt-0.5 max-w-[320px] text-[12px] text-muted">{r.note}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <Pill tone={OUTCOME[r.expected as keyof typeof OUTCOME]?.tone ?? "neutral"}>{r.expected}</Pill>
                      {r.expected_reasons?.length ? <div className="mt-1 font-mono text-[11px] text-muted">{r.expected_reasons.join(", ")}</div> : null}
                    </td>
                    <td className="px-3 py-2.5">{r.got ? <Pill tone={OUTCOME[r.got as keyof typeof OUTCOME]?.tone ?? "neutral"}>{r.got}</Pill> : <span className="text-faint">not run</span>}</td>
                    <td className="max-w-[260px] px-3 py-2.5 font-mono text-[11px] text-muted">{r.reasons?.join(", ")}</td>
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
  const [manualCost, setManualCost] = useState(9.4);
  const [perMonth, setPerMonth] = useState(500);

  if (d.state !== "ready") return <Page eyebrow="Performance" title="Dashboard"><EmptyState icon={Gauge} title="Loading…" body="Reading the latest runs." /></Page>;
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
      {x.invoices === 0 ? (
        <EmptyState icon={Gauge} title="No runs to measure yet" body="Metrics appear after the first invoices are processed." />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {card ? (
              <Tile label="Touchless on approvable" value={card.touchless_on_approvable} tone="good" hint={`Clean demo invoices approved with no human touch; ${card.unnecessary_holds} unnecessary holds`} />
            ) : (
              <Tile label="Invoices decided" value={String(x.invoices)} hint={`${x.approved} approved · ${x.held} held · ${x.rejected} rejected`} />
            )}
            <Tile
              label="Touchless overall"
              value={`${Math.round((x.approved / x.invoices) * 100)}%`}
              hint={`${x.approved} approved · ${x.held} held of ${x.invoices}${card ? `; ${seededProblems} of the ${card.evaluated} demo invoices are seeded problems, held by design` : ""}`}
            />
            <Tile label="Seeded risky invoices held" value={money(x.money_held_for_risk_inr)} hint="Demo value: duplicates, over-billing, bank changes, bad maths. Not real savings." />
            <Tile label="Median decision time" value={x.median_decision_seconds ? `${x.median_decision_seconds} s` : "—"} hint="Replays count their original read; industry 3–13 days" />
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
                  <Assumption label="Industry cost per invoice ($)" value={manualCost} onChange={setManualCost} step={0.1} />
                  <Assumption label="Invoices per month (projection)" value={perMonth} onChange={setPerMonth} step={50} />
                  <p className="text-[12px] text-muted">
                    Edit the assumptions; the numbers recompute. Industry cost: Ardent Partners 2025 average (secondary source). The
                    projection uses this demo set's touch rate ({Math.round(touchRate * 100)}%), which is seeded with problems on
                    purpose; real vendors' invoices will hold more often at first, mainly on tax lines.
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <Tile label="Hours saved" value={saved.toFixed(1)} hint={`${manualHours.toFixed(1)} h manual vs ${actualHours.toFixed(1)} h on exceptions`} />
                  <Tile label="Labour saved" value={money(String(saved * hourly))} />
                  <Tile label="AI cost / invoice" value={usd(aiCost)} hint={`vs ~$${manualCost.toFixed(2)} industry average`} tone="good" />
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
                          {r.outcome && <Pill tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Pill>}
                          {r.outcome !== "approve" && r.headline && (
                            <span className="ml-2 text-[12px] text-muted">{reasonText(r.headline)}</span>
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

/** Hold reasons ranked by count: the longest bar is the first thing to fix. */
function ReasonBars({ counts, labels }: { counts: Record<string, number>; labels: Record<string, string> }) {
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...rows.map(([, n]) => n));
  if (!rows.length) return <p className="text-[14px] text-muted">No holds.</p>;
  return (
    <ul className="space-y-2">
      {rows.map(([code, n]) => (
        <li key={code} className="grid grid-cols-[minmax(0,1fr)_minmax(80px,2fr)_auto] items-center gap-3 text-[13px]" title={code}>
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
      <input type="number" min={0} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} className="num w-24 rounded-lg border border-line-strong px-2 py-1 text-right text-ink" />
    </label>
  );
}
