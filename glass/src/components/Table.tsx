import { ArrowDown, ArrowUp, ArrowUpDown, Search, X } from "lucide-react";

import { nextSort, type Sort } from "../lib/table";

/** A column header you can click: ascending, descending, then back to the default order. */
export function SortTh({
  label,
  k,
  sort,
  onSort,
  align = "left",
  className = "",
  pad = "px-4",
}: {
  label: string;
  k: string;
  sort: Sort;
  onSort: (s: Sort) => void;
  align?: "left" | "right";
  className?: string;
  pad?: string;
}) {
  const active = sort?.key === k ? sort.dir : null;
  const Icon = active === "asc" ? ArrowUp : active === "desc" ? ArrowDown : ArrowUpDown;
  return (
    <th
      aria-sort={active === "asc" ? "ascending" : active === "desc" ? "descending" : "none"}
      className={`eyebrow px-0 py-0 font-normal ${align === "right" ? "text-right" : "text-left"} ${className}`}
    >
      <button
        type="button"
        onClick={() => onSort(nextSort(sort, k))}
        aria-label={`${label}: ${active === "asc" ? "sorted ascending" : active === "desc" ? "sorted descending" : "not sorted"}`}
        title={active === "asc" ? "Sorted ascending; click for descending" : active === "desc" ? "Sorted descending; click to clear" : "Click to sort"}
        className={`inline-flex w-full items-center gap-1 ${pad} py-2.5 uppercase hover:text-ink ${align === "right" ? "justify-end" : ""} ${active ? "text-ink" : ""}`}
      >
        {label}
        <Icon className={`size-3 shrink-0 ${active ? "" : "opacity-40"}`} aria-hidden />
      </button>
    </th>
  );
}

export function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="relative flex min-w-[220px] flex-1 items-center sm:max-w-[340px]">
      <Search className="pointer-events-none absolute left-3 size-4 text-faint" aria-hidden />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onChange("")}
        placeholder={placeholder}
        aria-label={placeholder}
        className="h-9 w-full rounded-full border border-line-strong bg-page pr-8 pl-9 text-[13px] text-ink placeholder:text-muted focus:border-blue focus:outline-none focus:ring-2 focus:ring-blue/30"
      />
      {value && (
        <button type="button" onClick={() => onChange("")} aria-label="Clear search" className="absolute right-2.5 text-muted hover:text-ink">
          <X className="size-4" aria-hidden />
        </button>
      )}
    </label>
  );
}

/** Filter chips with counts. Every chip stays visible, including those with no matches. */
export function FilterChips<K extends string>({
  options,
  value,
  onChange,
  counts,
  label,
}: {
  options: { key: K; label: string }[];
  value: K;
  onChange: (k: K) => void;
  counts: Record<string, number>;
  label: string;
}) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          aria-pressed={value === o.key}
          onClick={() => onChange(o.key)}
          className={`min-h-9 rounded-full border px-3 text-[13px] ${value === o.key ? "border-ink bg-ink text-white" : "border-line text-muted hover:text-ink"}`}
        >
          {o.label} <span className="num opacity-70">{counts[o.key] ?? 0}</span>
        </button>
      ))}
    </div>
  );
}

/** Shown inside a list when search or filters leave nothing: the controls above stay put. */
export function NoMatches({ onReset, what = "items" }: { onReset: () => void; what?: string }) {
  return (
    <div className="px-4 py-8 text-center text-[14px] text-muted">
      No {what} match these filters.{" "}
      <button type="button" onClick={onReset} className="text-blue-ink hover:underline">
        Clear search and filters
      </button>
    </div>
  );
}

/** Sort control for lists that aren't tables (Review, Mailbox). */
export function SortSelect<K extends string>({ options, value, onChange }: { options: { key: K; label: string }[]; value: K; onChange: (k: K) => void }) {
  return (
    <label className="flex items-center gap-2 text-[13px] text-muted">
      Sort
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as K)}
        className="h-9 rounded-full border border-line-strong bg-page px-3 text-[13px] text-ink focus:border-blue focus:outline-none"
      >
        {options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}
