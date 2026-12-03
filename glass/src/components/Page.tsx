import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export function Page({
  eyebrow,
  title,
  subtitle,
  actions,
  children,
}: {
  eyebrow?: string;
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-10">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          {eyebrow && <div className="eyebrow mb-2">{eyebrow}</div>}
          <h1 className="text-[32px] leading-[1.1] font-medium tracking-[-0.02em] text-ink">
            {title}
          </h1>
          {subtitle && <p className="mt-2 max-w-2xl text-[15px] text-muted">{subtitle}</p>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  );
}

/** Empty states teach: one icon, one line, one next step. Never just "No data". */
export function EmptyState({
  icon: Icon,
  title,
  body,
  children,
}: {
  icon: LucideIcon;
  title: string;
  body: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center rounded-[var(--radius-card)] border border-dashed border-line-strong bg-subtle px-6 py-14 text-center">
      <div className="mb-4 grid size-10 place-items-center rounded-full border border-line-strong bg-page text-ink">
        <Icon className="size-[18px]" strokeWidth={1.6} aria-hidden />
      </div>
      <h2 className="text-lg font-medium tracking-tight text-ink">{title}</h2>
      <p className="mt-1.5 max-w-md text-[15px] leading-relaxed text-muted">{body}</p>
      {children && <div className="mt-6 w-full">{children}</div>}
    </div>
  );
}

/** The primary action: charcoal, one per screen. */
export function PrimaryButton({
  children,
  disabled,
  title,
  onClick,
}: {
  children: ReactNode;
  disabled?: boolean;
  title?: string;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onClick={onClick}
      className="min-h-10 rounded-full bg-ink px-5 text-sm font-medium text-white transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
    >
      {children}
    </button>
  );
}

/** Zamp-style hairline section: mono label on the left, content on the right. */
export function Section({ label, children, wide = false }: { label: string; children: ReactNode; wide?: boolean }) {
  return (
    <section className={`grid grid-cols-[minmax(0,1fr)] gap-4 border-t border-line py-6 ${wide ? "" : "md:grid-cols-[180px_minmax(0,1fr)]"}`}>
      <div className="eyebrow pt-0.5">{label}</div>
      {/* minmax(0, 1fr) and min-w-0: a wide table scrolls inside its own box, never the whole page. */}
      <div className="min-w-0">{children}</div>
    </section>
  );
}
