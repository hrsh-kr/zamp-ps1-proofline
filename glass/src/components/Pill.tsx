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
