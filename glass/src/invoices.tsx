import { FileUp, Loader2 } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { EmptyState, Page, PrimaryButton, Section } from "./components/Page";
import { Pill } from "./components/Pill";
import { uploadInvoice, usePolling, type RunSummary } from "./lib/api";
import { OUTCOME, money, reasonText, relativeTime, seconds, usd } from "./lib/format";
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
  const runs = usePolling<RunSummary[]>("/runs", 4000);
  const { busy, error, upload } = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void upload(e.dataTransfer.files[0]);
  };

  const all = runs.state === "ready" ? runs.data : [];
  const [filter, setFilter] = useState<Filter>("all");
  const list = all.filter(FILTERS[filter].keep);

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
        {error && (
          <div role="alert" className="mb-6 rounded-xl border border-rejected-edge bg-rejected px-4 py-3 text-sm text-rejected-ink">
            Upload failed: {error}
          </div>
        )}

        {runs.state === "error" && (
          <div role="alert" className="mb-6 rounded-xl border border-held-edge bg-held px-4 py-3 text-sm text-held-ink">
            Couldn't load invoices ({runs.error}). Retrying every few seconds.
          </div>
        )}

        {runs.state === "ready" && list.length === 0 ? (
          <EmptyState
            icon={FileUp}
            title="No invoices yet"
            body="Upload a PDF, or drop it anywhere on this page, and watch each check run live, ending in a decision you can trace back to the page."
          />
        ) : (
          <>
            <div className="mb-3 flex flex-wrap gap-1.5" role="tablist" aria-label="Filter by decision">
              {(Object.keys(FILTERS) as Filter[]).map((k) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  aria-selected={filter === k}
                  onClick={() => setFilter(k)}
                  className={`min-h-9 rounded-full border px-3 text-[13px] ${filter === k ? "border-ink bg-ink text-white" : "border-line text-muted hover:text-ink"}`}
                >
                  {FILTERS[k].label} <span className="num opacity-70">{all.filter(FILTERS[k].keep).length}</span>
                </button>
              ))}
            </div>
            <RunsTable runs={list} loading={runs.state === "loading"} />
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

type Filter = "all" | "review" | "approve" | "reject";

const FILTERS: Record<Filter, { label: string; keep: (r: RunSummary) => boolean }> = {
  all: { label: "All", keep: () => true },
  review: { label: "Needs review", keep: (r) => r.outcome === "hold" && !r.resolution },
  approve: { label: "Approved", keep: (r) => r.outcome === "approve" },
  reject: { label: "Rejected or routed", keep: (r) => r.outcome === "reject" || r.outcome === "route" || r.resolution?.action === "reject" },
};

// Columns a phone hides: the decision matters more than cost and timing.
const WIDE = "hidden md:table-cell";

function RunsTable({ runs, loading }: { runs: RunSummary[]; loading: boolean }) {
  return (
    <div className="overflow-hidden rounded-[var(--radius-card)] border border-line">
      <table className="w-full text-left text-[14px]">
        <thead className="bg-subtle">
          <tr className="border-b border-line">
            {["Invoice", "Vendor", "Total", "Decision", "Cost", "Time", "Received"].map((h, i) => (
              <th key={h} className={`eyebrow px-2.5 py-2.5 md:px-4 font-normal ${i === 2 || i >= 4 ? "text-right" : ""} ${i === 1 || i >= 4 ? WIDE : ""}`}>
                {h}
              </th>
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
                    <Pill tone={OUTCOME[r.outcome].tone}>{OUTCOME[r.outcome].label}</Pill>
                    {r.outcome !== "approve" && r.headline && (
                      <div className="mt-1 hidden max-w-[240px] text-[12px] leading-snug text-muted md:block">
                        {reasonText(r.headline)}
                      </div>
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
