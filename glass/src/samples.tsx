import { ChevronDown, Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/** Demo files shipped with the site (glass/public/samples, made by eval/world/samples.py). */
export interface SampleIndex {
  invoices: { file: string; note: string; expected: string; featured: boolean }[];
  mailbox: { csv: string; attachments: string[] };
  note: string;
}

export function useSamples(): SampleIndex | null {
  const [index, setIndex] = useState<SampleIndex | null>(null);
  useEffect(() => {
    fetch("/samples/index.json")
      .then((r) => (r.ok ? (r.json() as Promise<SampleIndex>) : null))
      .then(setIndex)
      .catch(() => setIndex(null));
  }, []);
  return index;
}

export async function sampleFile(path: string): Promise<File> {
  const res = await fetch(`/samples/${path}`);
  if (!res.ok) throw new Error(`Couldn't load the sample ${path}.`);
  const name = path.split("/").pop() ?? path;
  const type = name.endsWith(".csv") ? "text/csv" : "application/pdf";
  return new File([await res.blob()], name, { type });
}

/** "Try a sample": pick a demo invoice and it is uploaded like any other file. */
export function SampleMenu({ onPick, disabled }: { onPick: (file: File) => void; disabled?: boolean }) {
  const samples = useSamples();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  if (!samples) return null;
  const featured = samples.invoices.filter((s) => s.featured);
  const more = samples.invoices.filter((s) => !s.featured);
  const pick = async (file: string) => {
    setOpen(false);
    setError(null);
    try {
      onPick(await sampleFile(`invoices/${file}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const item = (s: SampleIndex["invoices"][number]) => (
    <li key={s.file}>
      <button type="button" role="menuitem" onClick={() => void pick(s.file)} className="block w-full px-3 py-2 text-left hover:bg-subtle">
        <span className="block font-mono text-[12px] text-ink">{s.file}</span>
        <span className="block text-[12px] text-muted">{s.note}</span>
      </button>
    </li>
  );

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex min-h-10 items-center gap-1.5 rounded-full border border-line-strong px-4 text-sm text-ink hover:bg-subtle disabled:opacity-40"
      >
        Try a sample <ChevronDown className="size-4" aria-hidden />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-20 mt-2 max-h-[70vh] w-[380px] overflow-auto rounded-xl border border-line bg-page shadow-card">
          <div className="eyebrow px-3 pt-3 pb-1">Signature and Indian GST cases</div>
          <ul>{featured.map(item)}</ul>
          <div className="eyebrow border-t border-line px-3 pt-3 pb-1">More cases</div>
          <ul>{more.map(item)}</ul>
          <a href="/samples/invoices.zip" download className="flex items-center gap-2 border-t border-line px-3 py-2.5 text-[13px] text-blue-ink hover:bg-subtle">
            <Download className="size-4" aria-hidden /> Download all {samples.invoices.length} (zip)
          </a>
          <p className="px-3 pb-3 text-[11px] text-muted">{samples.note}</p>
        </div>
      )}
      {error && <p className="absolute right-0 mt-1 text-[12px] text-rejected-ink">{error}</p>}
    </div>
  );
}
