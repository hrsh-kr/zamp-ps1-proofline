import { AlertTriangle, ArrowRight, Check as CheckIcon, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { UsageBar, UsageLegend } from "./components/UsageBar";

import { Pill } from "./components/Pill";
import type { Facts, Finding } from "./lib/api";
import { money } from "./lib/format";

/** Every finding, most serious first. The verdict card shows only the lead one. */
export function Findings({ findings }: { findings: Finding[] }) {
  return (
    <ul className="divide-y divide-line rounded-xl border border-line">
      {findings.map((f, i) => (
        <li key={f.code} className="grid grid-cols-[22px_1fr] gap-3 px-4 py-3">
          <span className="pt-0.5">
            {f.kind === "reject" ? (
              <X className="size-4 text-rejected-ink" aria-label="reject" />
            ) : (
              <AlertTriangle className={`size-4 ${i === 0 ? "text-held-ink" : "text-faint"}`} aria-label="hold" />
            )}
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-[14px] ${i === 0 ? "font-medium text-ink" : "text-text"}`}>{f.headline}</span>
              <Pill mono>{f.code}</Pill>
            </div>
            <p className="mt-0.5 text-[14px] text-muted">{f.detail[0]?.toUpperCase() + f.detail.slice(1)}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

const BANK_TONE: Record<string, "approved" | "held" | "neutral"> = {
  match: "approved",
  absent: "neutral",
  changed: "held",
  unverified: "held",
};

export function VendorBank({ facts }: { facts: Facts }) {
  const v = facts.vendor;
  const b = facts.bank;
  if (!v) return null;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="rounded-xl border border-line p-4">
        <div className="eyebrow mb-2">Vendor master</div>
        {v.status === "resolved" ? (
          <>
            <div className="text-[15px] font-medium text-ink">{v.name}</div>
            <div className="mt-0.5 font-mono text-[12px] text-muted">{v.gstin}</div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Pill tone={v.vendor_status === "approved" ? "approved" : "held"}>{v.vendor_status}</Pill>
              {v.name_similarity !== undefined && <Pill mono>name match {Math.round(v.name_similarity * 100)}%</Pill>}
            </div>
          </>
        ) : (
          <div className="text-[14px] text-held-ink">{v.detail}</div>
        )}
      </div>
      <div className="rounded-xl border border-line p-4">
        <div className="eyebrow mb-2">Bank details</div>
        {b && (
          <>
            <Pill tone={BANK_TONE[b.status] ?? "neutral"}>
              {b.status === "match" ? "Matches verified account" : b.status === "absent" ? "None printed" : b.status === "changed" ? "Account not on file" : "Unverified"}
            </Pill>
            <p className="mt-2 text-[14px] text-muted">{b.detail}</p>
            {b.notice && (
              <p className="mt-2 rounded-lg bg-held px-3 py-2 text-[13px] text-held-ink">Invoice text: “{b.notice}”</p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

type ChooseFn = (po: string, reviewer: string, reason: string) => Promise<void>;

export function PoMatch({ facts, currency, choose }: { facts: Facts; currency: string; choose?: ChooseFn }) {
  const m = facts.match;
  if (!m) return null;
  if (m.status === "ambiguous") {
    return (
      <div className="rounded-xl border border-held-edge bg-held/40 p-4">
        <p className="text-[14px] text-ink">{m.detail}</p>
        {m.override_not_applied && <p className="mt-1 text-[13px] text-held-ink">Reviewer's choice not applied: {m.override_not_applied}</p>}
        {choose ? (
          <ChoosePo candidates={m.candidates ?? []} currency={currency} choose={choose} />
        ) : (
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {m.candidates?.map((c) => (
              <div key={c.po} className="rounded-lg border border-line bg-page px-2 py-2">
                <div className="font-mono text-[13px] text-ink">{c.po}</div>
                <div className="text-[13px] text-muted">{money(c.remaining_value, currency)} still open</div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }
  if (!m.rows) return <p className="text-[14px] text-muted">{m.detail}</p>;
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[14px]">
        <span className="font-mono text-ink">{m.po}</span>
        <span className="text-muted">· {m.basis}</span>
      </div>
      <div className="overflow-x-auto rounded-xl border border-line">
        <table className="w-full text-[13px]">
          <thead className="bg-subtle">
            <tr>
              {["Line", "Use of the line", "Ordered", "Received", "Billed before", "This invoice", "Left after", "Price (PO → invoice)"].map((h, i) => (
                <th key={h} className={`eyebrow px-2 py-2 align-bottom font-normal ${i > 1 ? "text-right" : "text-left"}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {m.rows.map((r) =>
              r.matched ? (
                <tr key={r.invoice_line} className="border-t border-line">
                  <td className="max-w-[200px] truncate px-2 py-2 text-ink" title={r.po_description}>
                    {r.po_line_no}. {r.po_description}
                  </td>
                  <td className="min-w-[160px] px-2 py-2">
                    <UsageBar ordered={r.ordered ?? 0} received={r.received ?? 0} before={r.billed_by_others ?? 0} now={r.this_qty ?? 0} />
                  </td>
                  <td className="num px-2 py-2 text-right">{r.ordered}</td>
                  <td className="num px-2 py-2 text-right">{r.received}</td>
                  <td className="num px-2 py-2 text-right">{r.billed_by_others}</td>
                  <td className="num px-2 py-2 text-right font-medium text-ink">{r.this_qty}</td>
                  <td className={`num px-2 py-2 text-right ${(r.remaining_after ?? 0) < 0 ? "font-medium text-rejected-ink" : ""}`}>
                    {r.remaining_after}
                  </td>
                  <td className="num px-2 py-2 text-right whitespace-nowrap">
                    {money(r.po_price, currency)} <ArrowRight className="inline size-3 text-faint" aria-hidden />{" "}
                    <span className={Number(r.price_diff) !== 0 ? "text-held-ink" : ""}>{money(r.invoice_price, currency)}</span>
                  </td>
                </tr>
              ) : (
                <tr key={r.invoice_line} className="border-t border-line">
                  <td colSpan={8} className="px-2 py-2 text-held-ink">
                    Invoice line {r.invoice_line} ({r.description}) matches no PO line
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      {m.charges && m.charges.length > 0 && (
        <p className="mt-2 text-[13px] text-muted">
          Not on the PO, accepted within the policy limit:{" "}
          {m.charges.map((c) => `line ${c.invoice_line} (${c.description}) ${money(c.amount, currency)}`).join("; ")}.
        </p>
      )}
      <UsageLegend />
    </div>
  );
}

export function Duplicates({ facts, currency, thisNumber, thisTotal }: { facts: Facts; currency: string; thisNumber: string | null; thisTotal: string | null }) {
  const d = facts.duplicates;
  if (!d) return null;
  if (!d.candidates.length) {
    return (
      <p className="flex items-center gap-2 text-[14px] text-muted">
        <CheckIcon className="size-4 text-approved-ink" aria-hidden /> No similar invoice from this vendor in the last 90 days.
      </p>
    );
  }
  const c = d.candidates[0]!;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-xl border border-line p-4">
        <div className="eyebrow mb-2">This invoice</div>
        <div className="font-mono text-[14px] text-ink">{thisNumber}</div>
        <div className="num mt-1 text-[14px]">{money(thisTotal, currency)}</div>
      </div>
      <div className="rounded-xl border border-held-edge bg-held/40 p-4">
        <div className="eyebrow mb-2">
          Looks like · score {Math.round(c.score * 100)}%
        </div>
        <div className="font-mono text-[14px] text-ink">
          {c.run_id ? <Link to={`/runs/${c.run_id}`} className="hover:underline">{c.invoice_number}</Link> : c.invoice_number}
        </div>
        <div className="num mt-1 text-[14px]">{money(c.total, currency)}</div>
        <div className="mt-1 text-[13px] text-muted">
          {c.invoice_date}
          {c.po_number ? ` · ${c.po_number}` : ""}
          {c.paid_on ? ` · paid ${c.paid_on}` : ""}
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {c.signals.map((s) => (
            <Pill key={s} mono>
              {s}
            </Pill>
          ))}
        </div>
      </div>
    </div>
  );
}

/** A reviewer answers "which PO?". Every check runs again with that PO; nothing posts unless all pass. */
function ChoosePo({ candidates, currency, choose }: { candidates: { po: string; remaining_value: string }[]; currency: string; choose: ChooseFn }) {
  const [po, setPo] = useState<string | null>(null);
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = !!po && reviewer.trim() !== "" && reason.trim() !== "" && !busy;
  return (
    <form
      className="mt-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!ready || !po) return;
        setBusy(true);
        setError(null);
        choose(po, reviewer.trim(), reason.trim()).catch((err: unknown) => {
          setError(err instanceof Error ? err.message : "Couldn't record the choice.");
          setBusy(false);
        });
      }}
    >
      <div className="eyebrow mb-2">Choose the PO</div>
      <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Candidate POs">
        {candidates.map((c) => (
          <button
            key={c.po}
            type="button"
            role="radio"
            aria-checked={po === c.po}
            onClick={() => setPo(c.po)}
            className={`rounded-lg border bg-page px-3 py-2 text-left transition-colors ${po === c.po ? "border-blue ring-2 ring-blue/30" : "border-line hover:border-line-strong"}`}
          >
            <div className="font-mono text-[13px] text-ink">{c.po}</div>
            <div className="text-[13px] text-muted">{money(c.remaining_value, currency)} still open</div>
          </button>
        ))}
      </div>
      <div className="mt-3 grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <input
          value={reviewer}
          onChange={(e) => setReviewer(e.target.value)}
          placeholder="Your name"
          aria-label="Your name"
          maxLength={80}
          className="rounded-lg border border-line-strong bg-page px-3 py-2 text-[14px] text-ink"
        />
        <input
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Why this PO (e.g. confirmed with the buyer)"
          aria-label="Reason"
          maxLength={500}
          className="rounded-lg border border-line-strong bg-page px-3 py-2 text-[14px] text-ink"
        />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="submit"
          disabled={!ready}
          className="inline-flex min-h-10 items-center rounded-full bg-ink px-4 text-sm text-white disabled:opacity-40"
        >
          {busy ? "Re-checking…" : "Re-check with this PO"}
        </button>
        <span className="text-[12px] text-muted">Every check runs again; nothing posts unless they all pass. Your answer is recorded in the audit log.</span>
      </div>
      {error && <p className="mt-2 text-[13px] text-rejected-ink">{error}</p>}
    </form>
  );
}
