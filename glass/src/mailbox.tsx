import { Mail, Paperclip, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, Page } from "./components/Page";
import { OutcomeNote, Pill } from "./components/Pill";
import { FilterChips, NoMatches, SearchBox, SortSelect } from "./components/Table";
import { importMailbox, usePolling, type Facts, type InboxEmail, type SenderCheck } from "./lib/api";
import { OUTCOME, money, reasonText } from "./lib/format";
import { countBy, matchesQuery, sortRows } from "./lib/table";
import { sampleFile, useSamples } from "./samples";

const SENDER: Record<string, { label: string; tone: "approved" | "held" | "neutral" | "blue" }> = {
  known_sender: { label: "Known sender", tone: "approved" },
  known_domain: { label: "New sender, known domain", tone: "approved" },
  internal_forward: { label: "Forwarded internally", tone: "neutral" },
  lookalike: { label: "Lookalike domain", tone: "held" },
  not_on_file: { label: "Sender not on file", tone: "held" },
  vendor_unknown: { label: "Vendor unknown", tone: "neutral" },
};

export function SenderPill({ sender }: { sender?: SenderCheck | null }) {
  if (!sender) return <Pill mono>Checking…</Pill>;
  const s = SENDER[sender.status] ?? { label: sender.status, tone: "neutral" as const };
  return (
    <Pill mono tone={s.tone}>
      {s.label}
    </Pill>
  );
}

/** The CSV mailbox: emails as the mail client captured them, and what became of each attachment. */
type MailFilter = "all" | "hold" | "approve" | "reject" | "risky";

export function MailboxPage() {
  const box = usePolling<InboxEmail[]>("/inbox", 2_500);
  const samples = useSamples();
  const input = useRef<HTMLInputElement>(null);
  const [reimport, setReimport] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [mailFilter, setMailFilter] = useState<MailFilter>("all");
  const [mailOrder, setMailOrder] = useState<"newest" | "oldest">("oldest");

  async function importDemo() {
    if (!samples) return;
    setBusy(true);
    setNote(null);
    try {
      const m = samples.mailbox;
      const files = await Promise.all([m.csv, ...m.attachments].map((n) => sampleFile(n === m.csv ? `mailbox/${n}` : `mailbox/attachments/${n}`)));
      setBusy(false);
      await upload(files);
    } catch (err) {
      setNote({ tone: "error", text: err instanceof Error ? err.message : "Couldn't load the demo mailbox." });
      setBusy(false);
    }
  }

  async function upload(files: FileList | File[] | null) {
    if (!files?.length) return;
    setBusy(true);
    setNote(null);
    try {
      const res = await importMailbox([...files], reimport);
      const skipped = res.skipped.length ? `; ${res.skipped.length} skipped (${res.skipped.map((s) => `${s.message_id}: ${s.why}`).join(", ")})` : "";
      setNote({ tone: "ok", text: `${res.runs.length} attachments queued in received order${skipped}.` });
    } catch (err) {
      setNote({ tone: "error", text: err instanceof Error ? err.message : "Import failed." });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  const emails = box.state === "ready" ? box.data : [];
  const atts = emails.flatMap((e) => e.attachments);
  const count = (o: string) => atts.filter((a) => a.outcome === o).length;
  const searched = emails.filter((e) =>
    matchesQuery(
      query,
      e.from_name,
      e.from_email,
      e.subject,
      e.message_id,
      ...e.attachments.flatMap((a) => [a.filename, a.invoice_number, a.vendor_name, a.headline]),
    ),
  );
  const has = (o: string) => (e: InboxEmail) => e.attachments.some((a) => a.outcome === o);
  const mailFilters: Record<MailFilter, (e: InboxEmail) => boolean> = {
    all: () => true,
    hold: has("hold"),
    approve: has("approve"),
    reject: (e) => has("reject")(e) || has("route")(e),
    risky: (e) => e.attachments.some((a) => a.sender && a.sender.status !== "known_sender" && a.sender.status !== "internal_forward"),
  };
  const counts = countBy(searched, mailFilters);
  const shown = sortRows(searched.filter(mailFilters[mailFilter]), { key: "received", dir: mailOrder === "newest" ? "desc" : "asc" }, { received: (e) => e.received_at });
  const reset = () => {
    setQuery("");
    setMailFilter("all");
  };

  return (
    <Page
      eyebrow="Intake · simulated mailbox (CSV)"
      title="Mailbox"
      subtitle="Emails as the company's mail client captures them: sender, time, subject, body and attachments. Each attachment is checked as an invoice; the sender can only add risk, never approve."
    >
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <input ref={input} type="file" multiple accept=".csv,.pdf,.jpg,.jpeg,.png" className="hidden" onChange={(e) => void upload(e.target.files)} />
        <button
          type="button"
          disabled={busy}
          onClick={() => input.current?.click()}
          className="inline-flex min-h-10 items-center gap-2 rounded-full bg-ink px-4 text-sm text-white disabled:opacity-40"
        >
          <Upload className="size-4" aria-hidden /> {busy ? "Importing…" : "Import mailbox CSV + attachments"}
        </button>
        {samples && (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={() => void importDemo()}
              className="inline-flex min-h-10 items-center gap-2 rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40"
            >
              Import the demo mailbox (11 emails)
            </button>
            <a href="/samples/mailbox.zip" download className="text-[13px] text-blue-ink hover:underline">
              Download it (zip)
            </a>
          </>
        )}
        <label className="flex items-center gap-2 text-[13px] text-muted">
          <input type="checkbox" checked={reimport} onChange={(e) => setReimport(e.target.checked)} /> Import already-seen emails again
        </label>
        {note && <span className={`text-[13px] ${note.tone === "error" ? "text-rejected-ink" : "text-muted"}`}>{note.text}</span>}
      </div>
      <p className="-mt-3 mb-6 text-[12px] text-muted">
        Select the CSV (columns: message_id, received_at, from_email, from_name, subject, body, attachments) together with the files it
        names, or use the demo mailbox above. It reuses the demo invoices, so any already approved here hold as duplicates the second time. SPF/DKIM aren't checked: there is no real mail provider.
      </p>

      {box.state === "loading" ? (
        <EmptyState icon={Mail} title="Loading the mailbox…" body="Reading imported emails." />
      ) : box.state === "error" ? (
        <EmptyState icon={Mail} title="Couldn't load the mailbox" body={`${box.error}. Retrying every few seconds.`} />
      ) : emails.length === 0 ? (
        <EmptyState icon={Mail} title="No emails imported yet" body="Import the demo mailbox to see each email and what became of its invoices." />
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2 text-[13px] text-muted">
            <span className="num text-ink">{emails.length}</span> emails · <span className="num text-ink">{atts.length}</span> attachments ·
            <Pill mono tone="approved">approved · {count("approve")}</Pill>
            <Pill mono tone="held">held · {count("hold")}</Pill>
            <Pill mono tone="rejected">rejected · {count("reject")}</Pill>
            <Pill mono>routed · {count("route")}</Pill>
          </div>
          {box.stale && <p role="alert" className="mb-3 text-[13px] text-held-ink">Couldn't refresh ({box.stale}); showing the last copy.</p>}
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search sender, subject, file or invoice no." />
            <SortSelect
              options={[
                { key: "oldest", label: "Received, oldest first" },
                { key: "newest", label: "Received, newest first" },
              ]}
              value={mailOrder}
              onChange={setMailOrder}
            />
          </div>
          <div className="mb-4">
            <FilterChips
              label="Filter emails"
              options={[
                { key: "all", label: "All emails" },
                { key: "hold", label: "With a hold" },
                { key: "approve", label: "With an approval" },
                { key: "reject", label: "Rejected or routed" },
                { key: "risky", label: "Sender flagged" },
              ]}
              value={mailFilter}
              onChange={setMailFilter}
              counts={counts}
            />
          </div>
          {shown.length === 0 && (
            <div className="rounded-[var(--radius-card)] border border-line">
              <NoMatches onReset={reset} what="emails" />
            </div>
          )}
          <ul className="space-y-3">
            {shown.map((e) => (
              <li key={e.message_id} className="rounded-[var(--radius-card)] border border-line">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <span className="text-[15px] font-medium text-ink">{e.from_name || e.from_email}</span>
                      <span className="font-mono text-[12px] text-muted">&lt;{e.from_email}&gt;</span>
                    </div>
                    <div className="mt-0.5 text-[14px] text-text">{e.subject}</div>
                  </div>
                  <div className="flex flex-col items-end gap-1 text-right">
                    <SenderPill sender={e.attachments[0]?.sender} />
                    <span className="text-[12px] text-muted" title={e.received_at ?? ""}>
                      received {e.received_at ? new Date(e.received_at).toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—"} · <span className="font-mono">{e.message_id}</span>
                    </span>
                  </div>
                </div>
                <ul className="divide-y divide-line">
                  {e.attachments.map((a) => {
                    const o = a.outcome ? OUTCOME[a.outcome as keyof typeof OUTCOME] : null;
                    const note = a.status !== "running" && !!o && !!a.headline && a.outcome !== "approve";
                    return (
                      <li key={a.run_id}>
                        <Link to={`/runs/${a.run_id}`} className="grid gap-1 px-4 py-2.5 hover:bg-subtle sm:grid-cols-[minmax(0,1fr)_auto]">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2 text-[14px]">
                              <Paperclip className="size-3.5 text-muted" aria-hidden />
                              <span className="font-mono text-[13px] text-ink">{a.filename}</span>
                              {a.invoice_number && <span className="text-muted">· {a.invoice_number}</span>}
                              {a.vendor_name && <span className="truncate text-muted">· {a.vendor_name}</span>}
                            </div>
                            {note && o && (
                              <div className="mt-1.5">
                                <OutcomeNote inline tone={o.tone} label={o.label}>
                                  {reasonText(a.headline ?? "")}
                                </OutcomeNote>
                              </div>
                            )}
                          </div>
                          <div className="flex items-center gap-3">
                            {a.total && <span className="num text-[14px] text-ink">{money(a.total)}</span>}
                            {a.status === "running" ? <Pill mono tone="blue">checking…</Pill> : note ? null : o ? <Pill tone={o.tone}>{o.label}</Pill> : <Pill mono>—</Pill>}
                          </div>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </li>
            ))}
          </ul>
        </>
      )}
    </Page>
  );
}

/** On a run that arrived by email: who sent it, when, what they wrote, and the sender check. */
export function EmailPanel({ envelope, sender }: { envelope: NonNullable<Facts["envelope"]>; sender?: SenderCheck | null }) {
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <div className="rounded-xl border border-line p-4">
        <div className="eyebrow mb-2">{envelope.channel ?? "email"}</div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-[15px] font-medium text-ink">{envelope.from_name || envelope.from_email}</span>
          <span className="font-mono text-[12px] text-muted">&lt;{envelope.from_email}&gt;</span>
        </div>
        <div className="mt-1 text-[13px] text-muted">
          {envelope.received_at ? new Date(envelope.received_at).toLocaleString() : "—"} · attachment {envelope.attachment_index} of {envelope.attachment_count} ·{" "}
          <span className="font-mono">{envelope.message_id}</span>
        </div>
        <div className="mt-3 text-[14px] text-ink">{envelope.subject}</div>
        <p className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-[13px] text-text">{envelope.body}</p>
        {envelope.body_truncated && <p className="mt-1 text-[12px] text-muted">Body shortened for display; the full text was checked.</p>}
      </div>
      <div className="rounded-xl border border-line p-4">
        <div className="eyebrow mb-2">Sender check · risk only</div>
        <SenderPill sender={sender} />
        {sender?.detail && <p className="mt-2 text-[14px] text-text">{sender.detail.charAt(0).toUpperCase() + sender.detail.slice(1)}</p>}
        {sender?.notes?.map((n) => (
          <p key={n} className="mt-1 text-[13px] text-muted">
            {n}
          </p>
        ))}
        <p className="mt-3 text-[12px] text-muted">{sender?.auth ?? "SPF/DKIM not checked"}. The sender can hold an invoice, never approve one.</p>
      </div>
    </div>
  );
}
