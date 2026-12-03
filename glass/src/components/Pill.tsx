import type { ReactNode } from "react";

/**
 * Provenance and status pills: small, quiet, hairline, fully rounded. Every number in the app
 * carries one: where it came from (Qwen read, Textract read, text layer) and how sure we are
 * (Trusted, Supported, Disputed). Never removed to make a screen cleaner.
 */
const tones = {
  neutral: "border-line-strong text-muted bg-page",
  blue: "border-blue-edge text-blue-ink bg-blue-soft",
  approved: "border-approved-edge text-approved-ink bg-approved",
  held: "border-held-edge text-held-ink bg-held",
  rejected: "border-rejected-edge text-rejected-ink bg-rejected",
} as const;

export type PillTone = keyof typeof tones;

export function Pill({
  tone = "neutral",
  mono = false,
  children,
}: {
  tone?: PillTone;
  mono?: boolean;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 ${
        mono ? "font-mono text-[11px] uppercase tracking-[0.06em]" : "text-xs font-medium"
      } ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

const notes = {
  neutral: { edge: "border-line-strong", head: "bg-line text-text", body: "bg-page" },
  blue: { edge: "border-blue-edge", head: "bg-blue-edge text-blue-ink", body: "bg-blue-soft" },
  approved: { edge: "border-approved-edge", head: "bg-approved-edge text-approved-ink", body: "bg-approved" },
  held: { edge: "border-held-edge", head: "bg-held-head text-held-ink", body: "bg-held" },
  rejected: { edge: "border-rejected-edge", head: "bg-rejected-head text-rejected-ink", body: "bg-rejected" },
} as const;

/**
 * An outcome and its reason as one piece: the outcome in the tinted header, the reason in plain ink
 * on the paler tint below it (or beside it, inline). Used wherever a held, rejected or routed
 * invoice is listed, so the why is never a separate chip to match up.
 */
export function OutcomeNote({
  tone,
  label,
  children,
  inline = false,
}: {
  tone: PillTone;
  label: string;
  children: ReactNode;
  inline?: boolean;
}) {
  const t = notes[tone];
  if (inline) {
    return (
      <span className={`inline-flex max-w-full items-stretch overflow-hidden rounded-[12px] border text-xs ${t.edge}`}>
        <span className={`flex shrink-0 items-center px-2.5 py-0.5 font-medium ${t.head}`}>{label}</span>
        <span className={`px-2.5 py-0.5 leading-snug text-ink ${t.body}`}>{children}</span>
      </span>
    );
  }
  return (
    <div className={`w-full max-w-[240px] overflow-hidden rounded-[10px] border ${t.edge}`}>
      <div className={`px-2.5 py-0.5 text-xs font-medium ${t.head}`}>{label}</div>
      <div className={`px-2.5 py-1 text-[12px] leading-snug text-ink ${t.body}`}>{children}</div>
    </div>
  );
}
