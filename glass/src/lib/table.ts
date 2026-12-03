/** List helpers shared by every table and list: search, filters and 3-click column sorting.
 * Pure functions, so they're unit-tested (table.test.ts) and every page behaves the same way. */

export type SortDir = "asc" | "desc";
export type Sort = { key: string; dir: SortDir } | null;
export type SortValue = string | number | null | undefined;

/** One click on a column header: off → ascending → descending → off. A new column starts ascending. */
export function nextSort(current: Sort, key: string): Sort {
  if (!current || current.key !== key) return { key, dir: "asc" };
  return current.dir === "asc" ? { key, dir: "desc" } : null;
}

/** Sorted copy (the input is never changed). Stable; empty values always last; numbers compared as
 * numbers, text naturally ("KE/1210" before "KE/1219", case-insensitive). With no sort, the original order. */
export function sortRows<T>(rows: readonly T[], sort: Sort, value: Record<string, (row: T) => SortValue>): T[] {
  const copy = [...rows];
  const get = sort ? value[sort.key] : undefined;
  if (!sort || !get) return copy;
  const sign = sort.dir === "asc" ? 1 : -1;
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  return copy
    .map((row, i) => ({ row, i, v: get(row) }))
    .sort((a, b) => {
      const ea = a.v === null || a.v === undefined || a.v === "";
      const eb = b.v === null || b.v === undefined || b.v === "";
      if (ea || eb) return ea === eb ? a.i - b.i : ea ? 1 : -1;
      const c = typeof a.v === "number" && typeof b.v === "number" ? a.v - b.v : collator.compare(String(a.v), String(b.v));
      return c !== 0 ? sign * c : a.i - b.i;
    })
    .map((x) => x.row);
}

/** Every word of the query appears somewhere in the given fields (case- and accent-insensitive). */
export function matchesQuery(query: string, ...fields: (string | number | null | undefined)[]): boolean {
  const norm = (s: string) => s.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  const words = norm(query).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = norm(fields.filter((f) => f !== null && f !== undefined).join(" \u0000 "));
  return words.every((w) => hay.includes(w));
}

/** Count per filter, computed on the searched rows, so chip counts match what a click will show. */
export function countBy<T>(rows: readonly T[], filters: Record<string, (row: T) => boolean>): Record<string, number> {
  return Object.fromEntries(Object.entries(filters).map(([k, keep]) => [k, rows.filter(keep).length]));
}

/** "Amount" text such as "1,13,280.00" or "₹84,960" as a number, for sorting; null when unreadable. */
export function amount(raw: string | null | undefined): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(String(raw).replace(/[^0-9.-]/g, ""));
  return Number.isFinite(n) ? n : null;
}

// --- invoices ---------------------------------------------------------------------------------

/** The fields of a run that search and decision filters look at (a subset of RunSummary). */
export interface RunLike {
  outcome: "approve" | "hold" | "reject" | "route" | null;
  status: string;
  resolution?: { action: "reject" | "second_approval" } | null;
}

export type RunFilter = "all" | "review" | "approve" | "reject";

export const RUN_FILTERS: { key: RunFilter; label: string; keep: (r: RunLike) => boolean }[] = [
  { key: "all", label: "All", keep: () => true },
  { key: "review", label: "Needs review", keep: (r) => r.outcome === "hold" && !r.resolution },
  { key: "approve", label: "Approved", keep: (r) => r.outcome === "approve" },
  {
    key: "reject",
    label: "Rejected or routed",
    keep: (r) => r.outcome === "reject" || r.outcome === "route" || r.resolution?.action === "reject",
  },
];

/** Decisions in order of how much attention they need, for sorting the Decision column. */
export const OUTCOME_RANK: Record<string, number> = { hold: 0, reject: 1, route: 2, approve: 3 };
