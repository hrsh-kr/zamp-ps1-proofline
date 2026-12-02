import type { Outcome } from "./api";
import type { PillTone } from "../components/Pill";

/** Indian digit grouping for INR (1,23,456.78); Western grouping otherwise. */
export function money(raw: string | null | undefined, currency = "INR"): string {
  if (raw == null || raw === "") return "—";
  const n = Number(String(raw).replace(/[^0-9.-]/g, ""));
  if (!Number.isFinite(n)) return String(raw);
  const locale = currency === "INR" ? "en-IN" : "en-US";
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: currency || "INR",
    minimumFractionDigits: 2,
  }).format(n);
}

export function usd(raw: string | number | null | undefined): string {
  const n = Number(raw ?? 0);
  if (n === 0) return "$0";
  return n < 1 ? `$${n.toFixed(3)}` : `$${n.toFixed(2)}`; // AI costs are fractions of a cent
}

export function seconds(ms: number | undefined): string {
  if (!ms) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function relativeTime(iso: string): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export const OUTCOME: Record<Outcome, { label: string; tone: PillTone }> = {
  approve: { label: "Approved", tone: "approved" },
  hold: { label: "Held", tone: "held" },
  reject: { label: "Rejected", tone: "rejected" },
  route: { label: "Routed", tone: "neutral" },
};

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  due_date: "Due date",
  po_number: "PO number",
  vendor_name: "Vendor",
  vendor_gstin: "Vendor GSTIN",
  buyer_name: "Billed to",
  buyer_gstin: "Buyer GSTIN",
  currency: "Currency",
  subtotal: "Subtotal",
  total: "Total",
  bank_account: "Bank account",
  ifsc: "IFSC",
};

/** Bank account numbers are masked by default (doc 02 §19). */
const MONEY_FIELDS = new Set(["subtotal", "total"]);

/** How a header field is shown: bank accounts masked, money formatted, everything else as read. */
export function mask(name: string, value: string | null, currency = "INR"): string | null {
  if (!value) return value;
  const code = currency.trim().toUpperCase();
  if (MONEY_FIELDS.has(name) && /^-?\d+(\.\d+)?$/.test(value)) return money(value, /^[A-Z]{3}$/.test(code) ? code : "INR");
  if (name !== "bank_account") return value;
  return value.length > 4 ? `•••• ${value.slice(-4)}` : value;
}

/** "Held: bank details don't match…" → "Bank details don't match…" (the reason without its verdict). */
export function reasonText(headline: string): string {
  const rest = headline.split(": ").slice(1).join(": ") || headline;
  return rest.charAt(0).toUpperCase() + rest.slice(1);
}
