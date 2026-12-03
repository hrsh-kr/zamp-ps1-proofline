import { X } from "lucide-react";
import { useState } from "react";

const KEY = "proofline.startHere.dismissed";

function wasDismissed(): boolean {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false; // private window or blocked storage: show it
  }
}

const STEPS: [string, string][] = [
  ["Try a sample, in order", "sig1_split_a, then sig1_split_b, then sig1_split_c. Each is fine alone; the third bills past what the PO ordered and is held."],
  ["A perfect invoice, new bank account", "sig3_bank_change matches its PO but pays into an account we don't know: held for a call-back on the number on file."],
  ["Upload one of your own", "It will hold as an unknown vendor, which is correct: the demo company is fictional. Watch every stage run."],
];

/** A short first-visit guide to what is worth trying, dismissed for good once closed. */
export function StartHere() {
  const [open, setOpen] = useState(() => !wasDismissed());
  if (!open) return null;
  const close = () => {
    setOpen(false);
    try {
      localStorage.setItem(KEY, "1");
    } catch {
      /* the card just comes back next visit */
    }
  };
  return (
    <aside aria-label="Where to start" className="mb-6 rounded-[var(--radius-card)] border border-blue-edge bg-blue-soft px-5 py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="eyebrow text-blue-ink">Start here</div>
        <button
          type="button"
          onClick={close}
          aria-label="Dismiss the start-here guide"
          className="-m-1 rounded-full p-1 text-blue-ink hover:bg-blue-edge"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <ol className="mt-2 grid gap-3 text-[14px] text-ink md:grid-cols-3">
        {STEPS.map(([title, body], i) => (
          <li key={title} className="flex gap-3">
            <span className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-blue-ink text-[11px] font-medium text-white" aria-hidden>
              {i + 1}
            </span>
            <span>
              <span className="block font-medium">{title}</span>
              <span className="text-text">{body}</span>
            </span>
          </li>
        ))}
      </ol>
    </aside>
  );
}
