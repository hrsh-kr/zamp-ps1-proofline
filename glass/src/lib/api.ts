import { useEffect, useState } from "react";

/** Mirrors engine/app/api/health.py `Health`. Keep the two in step. */
export interface Health {
  status: "ok" | "degraded";
  version: string;
  env: string;
  time: string;
  database: "up" | "down";
  reader_a_model: string | null;
  spend: { spent_today_usd: string; daily_cap_usd: string } | null;
}

export type Outcome = "approve" | "hold" | "reject" | "route";

export interface Resolution {
  action: "reject" | "second_approval";
  reviewer: string;
  reason: string;
  at: string;
  answers_run: string;
}

/** Mirrors engine/app/api/runs.py. */
export interface RunSummary {
  id: string;
  status: "running" | "done";
  outcome: Outcome | null;
  reasons: string[];
  filename: string;
  invoice_number: string | null;
  vendor_name: string | null;
  total: string | null;
  currency: string | null;
  headline: string | null;
  question?: string | null;
  owner?: string | null;
  replay?: boolean;
  channel?: string | null;
  resolution?: Resolution | null;
  cost_usd: string;
  latency_ms: number;
  created_at: string;
}

export interface Evidence {
  page: number;
  bbox: [number, number, number, number];
  text: string;
}

export interface Grounded {
  value: string | null;
  source_text: string | null;
  evidence?: Evidence | null;
  grounded?: boolean;
  b_value?: string | null;
  agree?: boolean | null;
  trust?: "TRUSTED" | "SUPPORTED" | "DISPUTED" | "MISSING";
}

export interface Check {
  id: string;
  label: string;
  status: "pass" | "fail" | "skip";
  detail: string;
  reason: string | null;
  fields: string[];
}

export interface Finding {
  code: string;
  kind: "hold" | "reject";
  headline: string;
  detail: string;
}

export interface Decision {
  outcome: Outcome;
  reasons: string[];
  headline: string;
  explanation: string;
  question: string | null;
  owner: string | null;
  findings?: Finding[];
  trust_basis?: string;
  policy_version?: number;
  not_yet_checked: string[];
}

export interface MatchRow {
  invoice_line: number;
  description: string;
  matched: boolean;
  po_line_no?: number;
  po_description?: string;
  ordered?: number;
  received?: number;
  billed_by_others?: number;
  this_qty?: number;
  remaining_before?: number;
  remaining_after?: number;
  po_price?: string;
  invoice_price?: string | null;
  price_diff?: string;
  price_tolerance?: string;
}

export interface DuplicateCandidate {
  invoice_number: string;
  invoice_date: string;
  po_number: string | null;
  total: string;
  source: string;
  paid_on: string | null;
  run_id: string | null;
  score: number;
  signals: string[];
  days_apart: number | null;
}

export interface Facts {
  as_of?: string;
  doc?: {
    ground_source?: string;
    pages?: number;
    pages_read?: number;
    text_layer?: boolean;
    doc_type?: string;
    doc_type_basis?: string;
    hidden_text?: string[];
  };
  fields?: Record<string, Grounded>;
  lines?: Record<"description" | "hsn" | "quantity" | "unit_price" | "amount", Grounded>[];
  taxes?: Record<"type" | "rate_percent" | "amount", Grounded>[];
  checks?: Check[];
  decision?: Decision;
  policy_version?: number;
  vendor?: {
    status: string;
    id?: string;
    name?: string;
    gstin?: string;
    vendor_status?: string;
    detail?: string;
    name_similarity?: number;
  };
  bank?: { status: string; detail?: string; notice?: string | null };
  duplicates?: { verdict: string; candidates: DuplicateCandidate[]; trusted?: boolean };
  match?: {
    status: string;
    po?: string;
    basis?: string;
    detail?: string;
    rows?: MatchRow[];
    charges?: { invoice_line: number; description: string; amount: string }[];
    issues?: { reason: string; detail: string }[];
    candidates?: { po: string; remaining_value: string }[];
    chosen_by_reviewer?: boolean;
    override_not_applied?: string;
  };
  po_override?: { po: string; reviewer: string; reason: string; at: string; answers_run: string };
  resolution?: Resolution;
  second_approval?: Resolution;
  envelope?: {
    message_id: string;
    received_at?: string;
    from_email: string;
    from_name?: string;
    subject?: string;
    body?: string;
    body_truncated?: boolean;
    channel?: string;
    attachment?: string;
    attachment_index?: number;
    attachment_count?: number;
  };
  sender?: SenderCheck;
  posting?: { posted: boolean; idempotent?: boolean; detail?: string; reason?: string };
  agreement?: { disputes: { field: string; a: string; b: string | null; grounded: boolean }[]; agreed: number; compared: number };
  reader_b?: { model?: string; pages?: number; usd?: string; latency_ms?: number; cached?: boolean };
  reader?: {
    model?: string;
    input_tokens?: number;
    output_tokens?: number;
    usd?: string;
    latency_ms?: number;
    cached?: boolean;
  };
}

export interface RunEvent {
  seq: number;
  stage: string;
  status: "started" | "done" | "failed";
  payload: { summary?: string; duration_ms?: number; [k: string]: unknown };
  ts: string;
}

export interface RunDetail extends RunSummary {
  document_id: string;
  sha256: string;
  pages: number;
  stages: string[];
  facts: Facts;
  events: RunEvent[];
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function check(res: Response): Promise<Response> {
  if (res.ok) return res;
  if (res.status === 401 && !window.location.pathname.startsWith("/login")) {
    // Signed out, or the session expired: go to the sign-in page and come back here after.
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
  }
  let detail = `${res.status} ${res.statusText}`;
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) detail = body.detail;
  } catch {
    /* not JSON */
  }
  throw new ApiError(res.status, detail);
}

export interface Me {
  user: string | null;
  auth_required: boolean;
}

export async function signIn(username: string, password: string): Promise<Me> {
  const res = await check(
    await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    }),
  );
  return (await res.json()) as Me;
}

export async function signOut(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST" });
}

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`/api${path}`, { signal, headers: { Accept: "application/json" } });
  return (await (await check(res)).json()) as T;
}

export async function uploadInvoice(file: File): Promise<string> {
  const body = new FormData();
  body.append("file", file);
  const res = await check(await fetch("/api/runs", { method: "POST", body }));
  return ((await res.json()) as { run_id: string }).run_id;
}

export async function resetDemo(): Promise<void> {
  await check(await fetch("/api/admin/reset-demo", { method: "POST" }));
}

export interface PolicyOut {
  version: number;
  yaml: string;
  policy: {
    tolerances: { price_pct: string; price_abs_inr: string };
    matching: { three_way: boolean; allow_inferred_po: boolean; extra_charge_max_pct: string };
    duplicates: { window_days: number; possible_threshold: number };
    approvals: { second_approver_over_inr: string };
    tax_master: { hsn_gst_rate: Record<string, string | { from_: string; rate: string }[]> };
  };
}

export interface PurchaseOrderOut {
  number: string;
  vendor: string;
  status: string;
  lines: { line_no: number; description: string; qty: number; unit_price: string; received: number; billed: number }[];
}

export interface SenderCheck {
  status: string;
  detail?: string;
  notes?: string[];
  auth?: string;
  domain?: string;
  imitates?: string;
}

export interface InboxEmail {
  message_id: string;
  received_at: string | null;
  from_email: string;
  from_name: string | null;
  subject: string | null;
  body: string | null;
  body_truncated: boolean | null;
  channel: string | null;
  attachments: {
    run_id: string;
    filename: string;
    status: string;
    outcome: string | null;
    reasons: string[];
    headline: string | null;
    invoice_number: string | null;
    vendor_name: string | null;
    total: string | null;
    sender: SenderCheck | null;
  }[];
}

export async function importMailbox(
  files: File[],
  reimport: boolean,
): Promise<{ batch_id: string; runs: { run_id: string }[]; skipped: { message_id: string; why: string }[] }> {
  const body = new FormData();
  for (const f of files) body.append("files", f);
  const res = await check(await fetch(`/api/mailbox/import${reimport ? "?reimport=true" : ""}`, { method: "POST", body }));
  return (await res.json()) as { batch_id: string; runs: { run_id: string }[]; skipped: { message_id: string; why: string }[] };
}

export async function choosePo(runId: string, po: string, reviewer: string, reason: string): Promise<string> {
  const res = await check(
    await fetch(`/api/runs/${runId}/choose-po`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ po, reviewer, reason }),
    }),
  );
  return ((await res.json()) as { run_id: string }).run_id;
}

export async function resolveRun(
  runId: string,
  action: Resolution["action"],
  reviewer: string,
  reason: string,
): Promise<string> {
  const res = await check(
    await fetch(`/api/runs/${runId}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, reviewer, reason }),
    }),
  );
  return ((await res.json()) as { run_id: string }).run_id;
}

export async function rerun(runId: string): Promise<string> {
  const res = await check(await fetch(`/api/runs/${runId}/rerun`, { method: "POST" }));
  return ((await res.json()) as { run_id: string }).run_id;
}

export type Loadable<T> =
  | { state: "loading" }
  | { state: "ready"; data: T; stale?: string } // stale: the last refresh failed; data is the last good copy
  | { state: "error"; error: string };

/** A failed refresh keeps the data already on screen (marked stale) instead of blanking the page. */
export function afterPollError<T>(prev: Loadable<T>, error: string): Loadable<T> {
  return prev.state === "ready" ? { state: "ready", data: prev.data, stale: error } : { state: "error", error };
}

/** Fetch and re-fetch on an interval (0 = once). */
export function usePolling<T>(path: string | null, intervalMs: number): Loadable<T> {
  const [value, setValue] = useState<Loadable<T>>({ state: "loading" });
  useEffect(() => {
    if (!path) return;
    let alive = true;
    const controller = new AbortController();
    const load = () =>
      getJson<T>(path, controller.signal)
        .then((data) => alive && setValue({ state: "ready", data }))
        .catch((err: unknown) => {
          if (alive && !(err instanceof DOMException && err.name === "AbortError")) {
            const msg = err instanceof Error ? err.message : String(err);
            setValue((prev) => afterPollError(prev, msg));
          }
        });
    void load();
    const timer = intervalMs > 0 ? window.setInterval(load, intervalMs) : undefined;
    return () => {
      alive = false;
      controller.abort();
      if (timer) window.clearInterval(timer);
    };
  }, [path, intervalMs]);
  return value;
}

export function useHealth(intervalMs = 15_000): Loadable<Health> {
  return usePolling<Health>("/health", intervalMs);
}

/** Live run: initial detail, then server-sent stage events, then a final refresh. */
export function useLiveRun(runId: string): Loadable<RunDetail> {
  const [value, setValue] = useState<Loadable<RunDetail>>({ state: "loading" });

  useEffect(() => {
    let alive = true;
    let source: EventSource | null = null;
    const refresh = () =>
      getJson<RunDetail>(`/runs/${runId}`)
        .then((data) => {
          if (alive) setValue({ state: "ready", data });
          return data;
        })
        .catch((err: unknown) => {
          if (alive) setValue({ state: "error", error: err instanceof Error ? err.message : String(err) });
          return null;
        });

    void refresh().then((data) => {
      if (!alive || !data || data.status === "done") return;
      const last = data.events.at(-1)?.seq ?? 0;
      source = new EventSource(`/api/runs/${runId}/events?after=${last}`);
      source.addEventListener("stage", () => void refresh());
      source.addEventListener("end", () => {
        source?.close();
        void refresh();
      });
      source.onerror = () => {
        source?.close();
        void refresh();
      };
    });

    return () => {
      alive = false;
      source?.close();
    };
  }, [runId]);

  return value;
}
