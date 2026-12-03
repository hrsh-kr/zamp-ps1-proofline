import { AlertTriangle, ArrowLeft, Check as CheckIcon, Circle, CircleCheck, CirclePause, CircleX, CornerUpRight, Loader2, Minus, RotateCw, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { Section } from "./components/Page";
import { EmailPanel } from "./mailbox";
import { Duplicates, Findings, PoMatch, VendorBank } from "./runLedger";
import { Pill } from "./components/Pill";
import {
  choosePo,
  resolveRun,
  rerun,
  useLiveRun,
  type Check,
  type Evidence,
  type Grounded,
  type RunDetail,
  type RunEvent,
} from "./lib/api";
import { FIELD_LABELS, OUTCOME, mask, money, seconds, usd } from "./lib/format";

const STAGE_LABEL: Record<string, string> = {
  intake: "Intake",
  read: "Read",
  classify: "Classify",
  ground: "Ground",
  agree: "Agree",
  validate: "Validate",
  vendor: "Vendor",
  screen: "Screen",
  match: "Match",
  decide: "Decide",
  post: "Post",
  recover: "Recover",
};

const STAGE_WHAT: Record<string, string> = {
  intake: "Store the file, find the text layer",
  read: "Qwen3-VL and Textract read it independently",
  classify: "Invoice, credit note, reminder…",
  ground: "Find each value on the page",
  agree: "Compare the two readers, field by field",
  validate: "Arithmetic, dates, GST rules",
  vendor: "Vendor master, status, name",
  screen: "Duplicates and bank details",
  match: "PO lines, receipts, running balance",
  decide: "Policy rules, plain-language reason",
  post: "Commit to the ledger, exactly once",
};

export function RunPage() {
  const { runId = "" } = useParams();
  const run = useLiveRun(runId);

  if (run.state === "loading") {
    return <div className="px-10 py-16 text-muted">Loading run…</div>;
  }
  if (run.state === "error") {
    return (
      <div className="px-10 py-16">
        <p className="text-ink">Couldn't load this run: {run.error}</p>
        <Link to="/" className="mt-3 inline-block text-blue-ink hover:underline">
          Back to invoices
        </Link>
      </div>
    );
  }
  return <RunView run={run.data} />;
}

function RunView({ run }: { run: RunDetail }) {
  const navigate = useNavigate();
  const [focus, setFocus] = useState<Evidence | null>(null);
  const f = run.facts;
  const currency = f.fields?.currency?.value ?? "INR";

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-10">
      <Link to="/" className="mb-6 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden /> Invoices
      </Link>

      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="eyebrow mb-2">
            Run {run.id.slice(0, 8)} · {run.filename}
          </div>
          <h1 className="text-[32px] leading-[1.1] font-medium tracking-[-0.02em] text-ink">
            {run.invoice_number ?? run.filename}
          </h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-2 text-[15px] text-muted">
            {run.vendor_name ?? "Vendor not read yet"}
            {run.facts.reader?.cached && (
              <Pill mono tone="blue">
                Replay: cached read of this exact file
              </Pill>
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void rerun(run.id).then((id) => navigate(`/runs/${id}`))}
          disabled={run.status !== "done"}
          className="inline-flex min-h-10 items-center gap-2 rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40"
        >
          <RotateCw className="size-4" aria-hidden /> Run again
        </button>
      </div>

      <Verdict run={run} currency={currency} />
      <Resolve run={run} onDone={(id) => (id === run.id ? location.reload() : navigate(`/runs/${id}`))} />

      <div className="mt-8">
        {f.envelope && (
          <Section label="Received by email">
            <EmailPanel envelope={f.envelope} sender={f.sender} />
          </Section>
        )}

        <Section label="Live run">
          <Timeline stages={run.stages} events={run.events} running={run.status === "running"} reasons={run.status === "done" ? run.reasons : []} />
        </Section>

        {(f.decision?.findings?.length ?? 0) > 1 && (
          <Section label="All findings">
            <Findings findings={f.decision!.findings!} />
          </Section>
        )}

        {f.vendor && (
          <Section label="Vendor & bank">
            <VendorBank facts={f} />
          </Section>
        )}

        {f.match && (
          <Section label="PO & ledger" wide>
            <PoMatch
              facts={f}
              currency={currency}
              choose={
                run.status === "done" && run.reasons.includes("AMBIGUOUS_PO")
                  ? async (po, reviewer, reason) => navigate(`/runs/${await choosePo(run.id, po, reviewer, reason)}`)
                  : undefined
              }
            />
          </Section>
        )}

        {f.duplicates && (
          <Section label="Duplicates">
            <Duplicates facts={f} currency={currency} thisNumber={run.invoice_number} thisTotal={run.total} />
          </Section>
        )}

        {f.fields && Object.keys(f.fields).length > 0 && (
          <Section label="Evidence" wide>
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
              <div className="min-w-0">
                <PageViewer run={run} focus={focus} />
              </div>
              <div className="min-w-0 space-y-8">
                <Fields fields={f.fields} onFocus={setFocus} />
                {f.lines && f.lines.length > 0 && <Lines lines={f.lines} currency={currency} onFocus={setFocus} />}
                {f.taxes && f.taxes.length > 0 && <Taxes taxes={f.taxes} currency={currency} onFocus={setFocus} />}
              </div>
            </div>
          </Section>
        )}

        {f.checks && f.checks.length > 0 && (
          <Section label="Checks">
            <Checks checks={f.checks} />
          </Section>
        )}

        {f.reader && (
          <Section label="Cost & provenance">
            <dl className="grid grid-cols-2 gap-x-8 gap-y-3 text-[14px] sm:grid-cols-4">
              <Meta k="Reader A" v={f.reader.model ?? "—"} mono />
              <Meta k="Reader B" v={f.reader_b ? `${f.reader_b.model ?? "textract"}${f.reader_b.cached ? " (cached)" : ""}` : "—"} mono />
              <Meta k="Readers agree" v={f.agreement ? `${f.agreement.agreed} of ${f.agreement.compared} fields` : "—"} />
              <Meta k="Values located in" v={f.doc?.ground_source ?? "—"} />
              <Meta
                k="Tokens"
                v={f.reader.input_tokens ? `${f.reader.input_tokens.toLocaleString()} in / ${f.reader.output_tokens?.toLocaleString()} out` : "—"}
              />
              <Meta k="Cost this run" v={usd(run.cost_usd)} />
              <Meta k="Total time" v={seconds(run.latency_ms)} />
              <Meta k="Document type" v={`${f.doc?.doc_type ?? "—"} · ${f.doc?.doc_type_basis ?? ""}`} />
              <Meta k="Text layer" v={f.doc?.text_layer ? "Yes (digital PDF)" : "No (scan)"} />
              <Meta k="Pages" v={String(run.pages)} />
              <Meta k="File SHA-256" v={`${run.sha256.slice(0, 12)}…`} mono />
              <Meta k="Decided as of" v={f.as_of ?? "—"} />
              <Meta k="Policy version" v={f.policy_version ? `v${f.policy_version}` : "—"} />
              <Meta k="Posted to ledger" v={f.posting ? (f.posting.posted ? (f.posting.idempotent ? "Yes (earlier run)" : "Yes") : "No") : "—"} />
              <Meta k="Hidden text" v={f.doc?.hidden_text?.length ? `${f.doc.hidden_text.length} run(s), ignored` : "None"} />
            </dl>
          </Section>
        )}
      </div>
    </div>
  );
}

/** A reviewer answers a hold: close it as rejected (any hold), or give the second approval a hold
 * over the approval limit needs. Bank changes, duplicates and failed checks can't be approved here. */
function Resolve({ run, onDone }: { run: RunDetail; onDone: (runId: string) => void }) {
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const r = run.facts.resolution;
  if (r) {
    return (
      <div className="mt-3 rounded-xl border border-line bg-subtle px-4 py-3 text-[14px] text-ink">
        <span className="eyebrow mr-2">{r.action === "reject" ? "Closed as rejected" : "Second approval given"}</span>
        {r.reviewer} · {new Date(r.at).toLocaleString()} · “{r.reason}”
      </div>
    );
  }
  if (run.status !== "done" || run.outcome !== "hold") return null;
  const canApprove = run.reasons.length === 1 && run.reasons[0] === "NEEDS_SECOND_APPROVER";
  const ready = reviewer.trim() !== "" && reason.trim() !== "" && !busy;
  const act = (action: "reject" | "second_approval") => {
    if (!ready) return;
    setBusy(true);
    setError(null);
    resolveRun(run.id, action, reviewer.trim(), reason.trim())
      .then(onDone)
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Couldn't record the answer.");
        setBusy(false);
      });
  };
  return (
    <div className="mt-3 rounded-xl border border-line px-4 py-3">
      <div className="eyebrow mb-2">Resolve this hold</div>
      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="Your name" aria-label="Your name" maxLength={80} className="rounded-lg border border-line-strong bg-page px-3 py-2 text-[14px] text-ink" />
        <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What you checked, or what the vendor said" aria-label="Reason" maxLength={500} className="rounded-lg border border-line-strong bg-page px-3 py-2 text-[14px] text-ink" />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {canApprove && (
          <button type="button" disabled={!ready} onClick={() => act("second_approval")} className="inline-flex min-h-10 items-center rounded-full bg-ink px-4 text-sm text-white disabled:opacity-40">
            Give second approval
          </button>
        )}
        <button type="button" disabled={!ready} onClick={() => act("reject")} className="inline-flex min-h-10 items-center rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40">
          Close as rejected
        </button>
        <span className="text-[12px] text-muted">
          {canApprove
            ? "A second approval runs every check again; nothing posts unless they all pass."
            : "Fix the cause at the source (the vendor, the master data) and run it again, or close it as rejected."}{" "}
          Recorded in the audit log.
        </span>
      </div>
      {error && <p className="mt-2 text-[13px] text-rejected-ink">{error}</p>}
    </div>
  );
}

const VERDICT_ICON = { approve: CircleCheck, hold: CirclePause, reject: CircleX, route: CornerUpRight } as const;

const VERDICT_TONE = {
  approve: "border-approved-edge bg-approved text-approved-ink",
  hold: "border-held-edge bg-held text-held-ink",
  reject: "border-rejected-edge bg-rejected text-rejected-ink",
  route: "border-line-strong bg-sunken text-ink",
} as const;

function Verdict({ run, currency }: { run: RunDetail; currency: string }) {
  const d = run.facts.decision;
  if (run.status === "running" || !d) {
    const current = run.events.at(-1);
    return (
      <div className="flex items-center gap-4 rounded-[var(--radius-card)] border border-blue-edge bg-blue-soft px-6 py-6 text-blue-ink">
        <Loader2 className="size-6 animate-spin" aria-hidden />
        <div>
          <div className="text-xl font-medium tracking-tight">Checking this invoice…</div>
          <div className="mt-0.5 text-[14px]">
            {current ? `${STAGE_LABEL[current.stage] ?? current.stage}: ${current.payload.summary ?? "working"}` : "Starting"}
          </div>
        </div>
      </div>
    );
  }
  const o = OUTCOME[d.outcome];
  return (
    <div className={`rounded-[var(--radius-card)] border px-6 py-6 ${VERDICT_TONE[d.outcome]}`}>
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="max-w-2xl">
          {d.headline !== o.label && <div className="eyebrow mb-2 !text-current opacity-80">{o.label}</div>}
          <div className="flex items-start gap-2.5 text-[26px] leading-tight font-medium tracking-[-0.01em]">
            {(() => {
              const Icon = VERDICT_ICON[d.outcome];
              return <Icon className="mt-[3px] size-7 shrink-0" strokeWidth={1.8} aria-hidden />;
            })()}
            <span>{d.headline}</span>
          </div>
          <p className="mt-2 text-[15px] leading-relaxed opacity-90">{d.explanation}</p>
        </div>
        {run.total && (
          <div className="text-right">
            <div className="eyebrow !text-current opacity-80">Invoice total</div>
            <div className="num text-[34px] font-medium tracking-tight">{money(run.total, currency)}</div>
          </div>
        )}
      </div>
      {d.question && (
        <div className="mt-5 rounded-xl border border-current/20 bg-white/60 px-4 py-3 text-[15px] text-ink">
          <span className="eyebrow mr-2">Question for {d.owner ?? "a reviewer"}</span>
          {d.question}
        </div>
      )}
      {run.facts.po_override && (
        <div className="mt-4 rounded-xl border border-current/20 bg-white/60 px-4 py-2.5 text-[13px] text-ink">
          <span className="eyebrow mr-2">PO chosen by a reviewer</span>
          {run.facts.po_override.po} · {run.facts.po_override.reviewer} · {new Date(run.facts.po_override.at).toLocaleString()} · “{run.facts.po_override.reason}” ·{" "}
          <Link to={`/runs/${run.facts.po_override.answers_run}`} className="text-blue-ink hover:underline">
            the held run
          </Link>
        </div>
      )}
      {run.facts.second_approval && (
        <div className="mt-4 rounded-xl border border-current/20 bg-white/60 px-4 py-2.5 text-[13px] text-ink">
          <span className="eyebrow mr-2">Second approval</span>
          {run.facts.second_approval.reviewer} · {new Date(run.facts.second_approval.at).toLocaleString()} · “{run.facts.second_approval.reason}” ·{" "}
          <Link to={`/runs/${run.facts.second_approval.answers_run}`} className="text-blue-ink hover:underline">
            the held run
          </Link>
        </div>
      )}
      {d.trust_basis && d.outcome === "approve" && (
        <div className="mt-4 text-[13px] opacity-80">Trusted on: {d.trust_basis}</div>
      )}
      {d.not_yet_checked.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center gap-2 text-[13px] opacity-90">
          <span>Not checked in this build:</span>
          {d.not_yet_checked.map((x) => (
            <Pill key={x} mono>
              {x}
            </Pill>
          ))}
        </div>
      )}
    </div>
  );
}

// Which stage raises each finding, so the stage list shows where the problem was found.
const FINDING_STAGE: Record<string, string> = {
  PAGES_EXCEEDED: "intake",
  MULTIPLE_INVOICES: "ground",
  UNSURE_DOC_TYPE: "classify",
  HIDDEN_TEXT: "ground", UNGROUNDED_VALUE: "ground", NEEDS_SECOND_READER: "ground", MISSING_FIELD: "ground",
  DISPUTED_VALUE: "agree",
  TAX_ID_INVALID: "validate", TAX_ID_MISSING: "validate", TOTAL_MISMATCH: "validate", SUBTOTAL_MISMATCH: "validate",
  LINE_ARITHMETIC: "validate", TAX_TYPE_MISMATCH: "validate", TAX_AMOUNT_MISMATCH: "validate", DATE_IN_FUTURE: "validate",
  TAX_RATE_MISMATCH: "validate", AMOUNT_IN_WORDS_MISMATCH: "validate", EINVOICE_QR_MISMATCH: "validate",
  TAX_NOT_VERIFIABLE: "validate", NO_LINE_ITEMS: "validate",
  DATE_INVALID: "validate", DATE_STALE: "validate", NOT_ADDRESSED_TO_US: "validate",
  NEGATIVE_AMOUNT: "validate", BUYER_GSTIN_MISSING: "validate", CURRENCY_MISMATCH: "match", PREVIOUSLY_REJECTED: "screen",
  VENDOR_BLOCKED: "vendor", VENDOR_NAME_MISMATCH: "vendor", VENDOR_TAX_ID_MISMATCH: "vendor", UNKNOWN_VENDOR: "vendor",
  VENDOR_NOT_ACTIVE: "vendor",
  DUPLICATE_FILE: "screen", DUPLICATE: "screen", POSSIBLE_DUPLICATE: "screen", INVOICE_NUMBER_REUSED: "screen",
  BANK_DETAILS_CHANGED: "screen", BANK_CHANGE_NOTICE: "screen", BANK_DETAILS_UNVERIFIED: "screen",
  SENDER_LOOKALIKE: "screen", SENDER_NOT_ON_FILE: "screen",
  PO_OVER_BILLED: "match", QTY_OVER_RECEIVED: "match", PRICE_VARIANCE: "match", UNMATCHED_LINE: "match",
  AMBIGUOUS_PO: "match", PO_NOT_FOUND: "match", PO_VENDOR_MISMATCH: "match", PO_CLOSED: "match",
  PO_LINES_MISMATCH: "match", INFERRED_PO_NOT_ALLOWED: "match", LINE_VALUE_MISSING: "match",
  NEEDS_SECOND_APPROVER: "decide", INCOMPLETE_CHECKS: "decide",
};

function Timeline({ stages, events, running, reasons }: { stages: string[]; events: RunEvent[]; running: boolean; reasons: string[] }) {
  const flagged = new Set(reasons.map((r) => FINDING_STAGE[r]).filter(Boolean));
  const rows = useMemo(() => {
    let t = 0;
    return stages.map((name) => {
      const done = events.find((e) => e.stage === name && (e.status === "done" || e.status === "failed"));
      const started = events.some((e) => e.stage === name && e.status === "started");
      const ms = done?.payload.duration_ms ?? 0;
      const row = { name, done, started, ms, start: t };
      t += ms;
      return row;
    });
  }, [stages, events]);
  const total = Math.max(rows.reduce((a, r) => a + r.ms, 0), 1);

  return (
    <ul className="space-y-1">
      {rows.map(({ name, done, started, ms, start }) => {
        const failed = done?.status === "failed";
        const active = started && !done && running;
        const warn = !!done && !failed && flagged.has(name);
        return (
          <li key={name} className="grid grid-cols-[22px_92px_1fr] items-start gap-3 py-1.5 sm:grid-cols-[22px_92px_minmax(0,1fr)_minmax(0,220px)_64px]">
            <span className="pt-0.5">
              {failed ? (
                <X className="size-4 text-rejected-ink" aria-label="failed" />
              ) : warn ? (
                <AlertTriangle className="size-4 text-held-ink" aria-label="found a problem" />
              ) : done ? (
                <CheckIcon className="size-4 text-approved-ink" aria-label="done" />
              ) : active ? (
                <Loader2 className="size-4 animate-spin text-blue" aria-label="running" />
              ) : (
                <Circle className="size-3.5 text-faint" aria-label="pending" />
              )}
            </span>
            <span className={`eyebrow pt-0.5 ${done || active ? "!text-ink" : ""}`}>{STAGE_LABEL[name] ?? name}</span>
            <span className={`text-[14px] ${failed ? "text-rejected-ink" : warn ? "text-held-ink" : done ? "text-text" : "text-muted"}`}>
              {done?.payload.summary ?? (active ? "Working…" : STAGE_WHAT[name])}
            </span>
            <span className="relative hidden h-4 sm:block">
              {(done || active) && (
                <span
                  className={`absolute inset-y-0 rounded-[3px] border ${failed ? "border-rejected-edge bg-rejected" : "border-blue-edge bg-blue-soft"} ${active ? "animate-pulse" : ""}`}
                  style={{
                    left: `${(start / total) * 100}%`,
                    width: active ? "12%" : `${Math.max((ms / total) * 100, 1.5)}%`,
                  }}
                />
              )}
            </span>
            <span className="num hidden text-right text-[12px] text-muted sm:block">{done ? seconds(ms) : ""}</span>
          </li>
        );
      })}
    </ul>
  );
}

function PageViewer({ run, focus }: { run: RunDetail; focus: Evidence | null }) {
  const [page, setPage] = useState(1);
  const shown = focus?.page ?? page;
  const boxes: Evidence[] = useMemo(() => {
    const all: (Grounded | undefined)[] = [
      ...Object.values(run.facts.fields ?? {}),
      ...(run.facts.lines ?? []).flatMap((l) => Object.values(l)),
      ...(run.facts.taxes ?? []).flatMap((t) => Object.values(t)),
    ];
    return all.flatMap((g) => (g?.evidence && g.evidence.page === shown ? [g.evidence] : []));
  }, [run.facts, shown]);

  return (
    <div className="lg:sticky lg:top-4 lg:self-start">
      <div className="relative overflow-hidden rounded-xl border border-line bg-white shadow-card">
        <img
          src={`/api/documents/${run.document_id}/pages/${shown}.png`}
          alt={`Page ${shown} of ${run.filename}`}
          className="block w-full"
        />
        {boxes.map((b, i) => (
          <span
            key={i}
            className={`pointer-events-none absolute rounded-[2px] border border-blue/40 transition-opacity ${focus ? "opacity-25" : ""}`}
            style={box(b)}
          />
        ))}
        {focus && focus.page === shown && (
          <span
            data-evidence-focus
            className="pointer-events-none absolute rounded-[3px] bg-[#ffe066]/50 ring-2 ring-blue"
            style={box(focus, 0.004)}
          />
        )}
      </div>
      <div className="mt-2 flex items-center justify-between text-[12px] text-muted">
        <span>
          {run.facts.doc?.ground_source && run.facts.doc.ground_source !== "none"
            ? `Outlined: values found on the page (${run.facts.doc.ground_source}). Hover a field to highlight it.`
            : "Values couldn't be located on this page."}
        </span>
        {run.pages > 1 && (
          <span className="flex gap-1">
            {Array.from({ length: run.pages }, (_, i) => (
              <button key={i} type="button" onClick={() => setPage(i + 1)} className={`rounded px-2 ${shown === i + 1 ? "bg-sunken text-ink" : ""}`}>
                {i + 1}
              </button>
            ))}
          </span>
        )}
      </div>
    </div>
  );
}

function box(e: Evidence, pad = 0.002) {
  const [x0, y0, x1, y1] = e.bbox;
  return {
    left: `${(x0 - pad) * 100}%`,
    top: `${(y0 - pad) * 100}%`,
    width: `${(x1 - x0 + 2 * pad) * 100}%`,
    height: `${(y1 - y0 + 2 * pad) * 100}%`,
  };
}

function Provenance({ g }: { g: Grounded }) {
  if (!g.value) return <Pill mono>Not printed</Pill>;
  if (g.trust === "TRUSTED")
    return (
      <Pill mono tone="blue">
        Trusted
      </Pill>
    );
  if (g.trust === "DISPUTED")
    return (
      <Pill mono tone="held">
        {g.grounded ? "Readers differ" : "Not found"}
      </Pill>
    );
  return g.grounded ? <Pill mono>On page</Pill> : <Pill mono tone="held">Not found</Pill>;
}

function Fields({ fields, onFocus }: { fields: Record<string, Grounded>; onFocus: (e: Evidence | null) => void }) {
  const order = Object.keys(FIELD_LABELS).filter((k) => fields[k]);
  const currency = fields.currency?.value ?? "INR";
  return (
    <div>
      <h3 className="eyebrow mb-2">Header</h3>
      <ul className="divide-y divide-line rounded-xl border border-line">
        {order.map((k) => {
          const g = fields[k]!;
          return (
            <li
              key={k}
              onMouseEnter={() => onFocus(g.evidence ?? null)}
              onMouseLeave={() => onFocus(null)}
              className="grid grid-cols-[120px_1fr_auto] items-center gap-3 px-3 py-2 hover:bg-subtle"
            >
              <span className="text-[13px] text-muted">{FIELD_LABELS[k]}</span>
              <span className={`min-w-0 text-[14px] ${g.value ? "text-ink" : "text-faint"} ${["subtotal", "total"].includes(k) ? "num" : ""}`}>
                <span className="block truncate">{mask(k, g.value, currency) ?? "—"}</span>
                {g.agree === false && (
                  <span className="block truncate text-[12px] text-held-ink">Reader B: {mask(k, g.b_value ?? null, currency)}</span>
                )}
              </span>
              <Provenance g={g} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Lines({
  lines,
  currency,
  onFocus,
}: {
  lines: NonNullable<RunDetail["facts"]["lines"]>;
  currency: string;
  onFocus: (e: Evidence | null) => void;
}) {
  return (
    <div>
      <h3 className="eyebrow mb-2">Line items</h3>
      <div className="overflow-x-auto rounded-xl border border-line">
        <table className="w-full text-[13px]">
          <thead className="bg-subtle">
            <tr>
              {["Description", "Qty", "Rate", "Amount"].map((h, i) => (
                <th key={h} className={`eyebrow px-3 py-2 font-normal ${i ? "text-right" : "text-left"}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((ln, i) => (
              <tr
                key={i}
                className="border-t border-line hover:bg-subtle"
                onMouseEnter={() => onFocus(ln.amount.evidence ?? null)}
                onMouseLeave={() => onFocus(null)}
              >
                <td className="max-w-[160px] truncate px-3 py-2 text-ink" title={ln.description.value ?? ""}>{ln.description.value}</td>
                <td className="num px-3 py-2 text-right">{ln.quantity.value}</td>
                <td className="num px-3 py-2 text-right whitespace-nowrap">{money(ln.unit_price.value, currency)}</td>
                <td className={`num px-3 py-2 text-right whitespace-nowrap ${ln.amount.grounded ? "text-ink" : "text-held-ink"}`}>
                  {money(ln.amount.value, currency)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Taxes({
  taxes,
  currency,
  onFocus,
}: {
  taxes: NonNullable<RunDetail["facts"]["taxes"]>;
  currency: string;
  onFocus: (e: Evidence | null) => void;
}) {
  return (
    <div>
      <h3 className="eyebrow mb-2">Tax</h3>
      <ul className="divide-y divide-line rounded-xl border border-line">
        {taxes.map((t, i) => (
          <li
            key={i}
            onMouseEnter={() => onFocus(t.amount.evidence ?? null)}
            onMouseLeave={() => onFocus(null)}
            className="grid grid-cols-[120px_1fr_auto] items-center gap-3 px-3 py-2 hover:bg-subtle"
          >
            <span className="text-[13px] text-muted">
              {t.type.value} {t.rate_percent.value ? `@ ${t.rate_percent.value}%` : ""}
            </span>
            <span className="num text-[14px] text-ink">{money(t.amount.value, currency)}</span>
            <Provenance g={t.amount} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Checks({ checks }: { checks: Check[] }) {
  return (
    <ul className="divide-y divide-line rounded-xl border border-line">
      {checks.map((c) => (
        <li key={c.id} className="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-x-3 gap-y-1 px-4 py-3 sm:grid-cols-[22px_220px_minmax(0,1fr)]">
          <span className="pt-0.5">
            {c.status === "pass" ? (
              <CheckIcon className="size-4 text-approved-ink" aria-label="passed" />
            ) : c.status === "fail" ? (
              <X className="size-4 text-rejected-ink" aria-label="failed" />
            ) : (
              <Minus className="size-4 text-faint" aria-label="skipped" />
            )}
          </span>
          <span className={`text-[14px] ${c.status === "fail" ? "font-medium text-rejected-ink" : "text-ink"}`}>{c.label}</span>
          <span className="col-start-2 text-[14px] text-muted [overflow-wrap:anywhere] sm:col-start-auto">{c.detail}</span>
        </li>
      ))}
    </ul>
  );
}

function Meta({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <div>
      <dt className="eyebrow">{k}</dt>
      <dd className={`mt-1 truncate text-ink ${mono ? "font-mono text-[12px]" : ""}`}>{v}</dd>
    </div>
  );
}
