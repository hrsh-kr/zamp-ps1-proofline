import { FileUp, Loader2 } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { EmptyState, Page, PrimaryButton, Section } from "./components/Page";
import { OutcomeNote, Pill } from "./components/Pill";
import { StartHere } from "./components/StartHere";
import { FilterChips, NoMatches, SearchBox, SortTh } from "./components/Table";
import { uploadInvoice, usePolling, type RunSummary } from "./lib/api";
import { OUTCOME, money, reasonText, relativeTime, seconds, usd } from "./lib/format";
import { OUTCOME_RANK, RUN_FILTERS, amount, countBy, matchesQuery, sortRows, type RunFilter, type Sort } from "./lib/table";
import { SampleMenu } from "./samples";

function useUpload() {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      navigate(`/runs/${await uploadInvoice(file)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, upload };
}

export function InvoicesPage() {
  const runs = usePolling<RunSummary[]>("/runs?limit=200", 4000);
  const { busy, error, upload } = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void upload(e.dataTransfer.files[0]);
  };

  const all = runs.state === "ready" ? runs.data : [];
  const [filter, setFilter] = useState<RunFilter>("all");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>(null);
  const searched = all.filter((r) =>
    matchesQuery(query, r.invoice_number, r.vendor_name, r.filename, r.headline, r.total, ...(r.reasons ?? [])),
  );
  const counts = countBy(searched, Object.fromEntries(RUN_FILTERS.map((f) => [f.key, f.keep])));
  const keep = RUN_FILTERS.find((f) => f.key === filter)?.keep ?? (() => true);
  const list = sortRows(searched.filter(keep), sort, {
    invoice: (r) => r.invoice_number ?? r.filename,
    vendor: (r) => r.vendor_name,
    total: (r) => amount(r.total),
    decision: (r) => (r.outcome ? OUTCOME_RANK[r.outcome] : null),
    cost: (r) => (r.replay ? null : amount(r.cost_usd)),
    time: (r) => (r.replay ? null : r.latency_ms),
    received: (r) => r.created_at,
  });
  const reset = () => {
    setQuery("");
    setFilter("all");
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={dragging ? "outline-2 -outline-offset-8 outline-dashed outline-blue" : ""}
    >
      <Page
        eyebrow="Accounts payable"
        title="Invoices"
        subtitle="Every invoice, the decision made on it, and the evidence behind that decision."
        actions={
          <>
            <SampleMenu onPick={(f) => void upload(f)} disabled={busy} />
            <input
              ref={input}
              type="file"
              accept="application/pdf,image/jpeg,image/png"
              className="hidden"
              onChange={(e) => {
                void upload(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <PrimaryButton onClick={() => input.current?.click()} disabled={busy}>
              {busy ? (
                <span className="inline-flex items-center gap-2">
                  <Loader2 className="size-4 animate-spin" aria-hidden /> Uploading…
                </span>
              ) : (
                "Upload invoice"
              )}
            </PrimaryButton>
          </>
        }
      >
        <StartHere />

        {error && (
          <div role="alert" className="mb-6 rounded-xl border border-rejected-edge bg-rejected px-4 py-3 text-sm text-rejected-ink">
            Upload failed: {error}
          </div>
        )}

        {(runs.state === "error" || (runs.state === "ready" && runs.stale)) && (
          <div role="alert" className="mb-6 rounded-xl border border-held-edge bg-held px-4 py-3 text-sm text-held-ink">
            Couldn't {runs.state === "ready" ? "refresh" : "load"} invoices ({runs.state === "error" ? runs.error : runs.stale}). Retrying every few seconds.
          </div>
        )}

        {runs.state === "ready" && all.length === 0 ? (
          <EmptyState
            icon={FileUp}
            title="No invoices yet"
            body="Upload a PDF, or drop it anywhere on this page, and watch each check run live, ending in a decision you can trace back to the page."
          />
        ) : (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-3">
              <SearchBox value={query} onChange={setQuery} placeholder="Search invoice no., vendor, file or reason" />
              <FilterChips label="Filter by decision" options={RUN_FILTERS} value={filter} onChange={setFilter} counts={counts} />
            </div>
            <RunsTable runs={list} loading={runs.state === "loading"} sort={sort} onSort={setSort} onReset={reset} />
          </>
        )}

        <div className="mt-10">
          <Section label="Decisions">
            <div className="flex flex-wrap gap-2">
              <Pill tone="approved">Approved: proven against vendor, PO, receipt and history</Pill>
              <Pill tone="held">Held: one specific question for a person</Pill>
              <Pill tone="rejected">Rejected: duplicate or blocked vendor</Pill>
            </div>
          </Section>
        </div>
      </Page>
    </div>
  );
}

// Columns a phone hides: the decision matters more than cost and timing.
const WIDE = "hidden md:table-cell";

function RunsTable({
  runs,
  loading,
  sort,
  onSort,
  onReset,
}: {
  runs: RunSummary[];
  loading: boolean;
  sort: Sort;
  onSort: (s: Sort) => void;
  onReset: () => void;
}) {
  const pad = "px-2.5 md:px-4";
  return (
    <div className="overflow-hidden rounded-[var(--radius-card)] border border-line">
      <table className="w-full text-left text-[14px]">
        <thead className="bg-subtle">
          <tr className="border-b border-line">
            {(
              [
                ["Invoice", "invoice"],
                ["Vendor", "vendor"],
                ["Total", "total"],
                ["Decision", "decision"],
                ["Cost", "cost"],
                ["Time", "time"],
                ["Received", "received"],
              ] as const
            ).map(([h, k], i) => (
              <SortTh
                key={k}
                label={h}
                k={k}
                sort={sort}
                onSort={onSort}
                pad={pad}
                align={i === 2 || i >= 4 ? "right" : "left"}
                className={i === 1 || i >= 4 ? WIDE : ""}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {loading && (
            <tr>
              <td colSpan={7} className="px-4 py-6 text-center text-muted">
                Loading invoices…
              </td>
            </tr>
          )}
          {!loading && runs.length === 0 && (
            <tr>
              <td colSpan={7}>
                <NoMatches onReset={onReset} what="invoices" />
              </td>
            </tr>
          )}
          {runs.map((r) => (
            <tr key={r.id} className="border-b border-line last:border-0 hover:bg-subtle">
              <td className="px-2.5 py-3 md:px-4">
                <Link to={`/runs/${r.id}`} className="font-medium text-ink hover:underline">
                  {r.invoice_number ?? r.filename}
                </Link>
                {r.invoice_number && <div className="max-w-[110px] truncate font-mono text-[11px] text-muted md:max-w-none">{r.filename}</div>}
                <div className="max-w-[110px] truncate text-[12px] text-muted md:hidden">{r.vendor_name ?? ""}</div>
              </td>
              <td className={`max-w-[220px] truncate px-2.5 py-3 md:px-4 text-text ${WIDE}`}>{r.vendor_name ?? "—"}</td>
              <td className="num px-2.5 py-3 md:px-4 text-right text-ink">{money(r.total, r.currency ?? "INR")}</td>
              <td className="px-2.5 py-3 md:px-4">
                {r.status === "running" ? (
                  <Pill tone="blue">
                    <Loader2 className="size-3 animate-spin" aria-hidden /> Running
                  </Pill>
                ) : r.outcome ? (
                  <>
                    {r.outcome !== "approve" && r.headline ? (
                      <>
                        <span className="lg:hidden">
                          <Pill tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Pill>
                        </span>
                        <div className="hidden w-[210px] lg:block">
                          <OutcomeNote tone={OUTCOME[r.outcome].tone} label={OUTCOME[r.outcome].label}>
                            {reasonText(r.headline)}
                          </OutcomeNote>
                        </div>
                      </>
                    ) : (
                      <Pill tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Pill>
                    )}
                    {r.resolution && (
                      <div className="mt-0.5 text-[12px] text-muted">
                        {r.resolution.action === "reject" ? "Closed as rejected" : "Second approval given"} by {r.resolution.reviewer}
                      </div>
                    )}
                  </>
                ) : (
                  "—"
                )}
              </td>
              <td className={`num px-2.5 py-3 md:px-4 text-right text-muted ${WIDE}`}>{r.replay ? <span title="Cached read: no new AI cost; the original cost is on the run page">cached</span> : usd(r.cost_usd)}</td>
              <td className={`num whitespace-nowrap px-2.5 py-3 md:px-4 text-right text-muted ${WIDE}`}>
                {r.replay ? <span title="Cached read of this exact file; the original read time is on the run page">Replay</span> : seconds(r.latency_ms)}
              </td>
              <td className={`px-2.5 py-3 md:px-4 text-right text-muted ${WIDE}`}>{relativeTime(r.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
