import { BookOpen, ClipboardCheck, Gauge, Inbox, LogOut, Mail, ScrollText, ShieldCheck } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { getJson, signOut, useHealth, type Me } from "../lib/api";
import { StatusPill } from "./StatusPill";

const nav = [
  { to: "/", label: "Invoices", icon: Inbox },
  { to: "/mailbox", label: "Mailbox", icon: Mail },
  { to: "/review", label: "Review", icon: ClipboardCheck },
  { to: "/dashboard", label: "Dashboard", icon: Gauge },
  { to: "/ledger", label: "PO ledger", icon: BookOpen },
  { to: "/policy", label: "Policy", icon: ScrollText },
  { to: "/scorecard", label: "Scorecard", icon: ShieldCheck },
];

export function Shell({ children }: { children: ReactNode }) {
  const health = useHealth();
  const spend = health.state === "ready" ? health.data.spend : null;
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    getJson<Me>("/auth/me").then(setMe, () => setMe(null));
  }, []);
  const out = () => void signOut().then(() => window.location.assign("/login"));

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-page px-4 py-6 md:flex">
        <div className="mb-10 flex items-center gap-2.5 px-2">
          <img src="/favicon.svg" alt="" className="size-7" />
          <span className="text-[17px] font-semibold tracking-[-0.02em] text-ink">Proofline</span>
        </div>

        <div className="eyebrow mb-2 px-3">Workspace</div>
        <nav className="flex flex-col gap-0.5" aria-label="Main">
          {nav.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex min-h-10 items-center gap-3 rounded-lg px-3 text-[14px] transition-colors ${
                  isActive
                    ? "bg-sunken font-medium text-ink"
                    : "text-muted hover:bg-subtle hover:text-ink"
                }`
              }
            >
              <Icon className="size-[17px]" strokeWidth={1.6} aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="mt-auto space-y-4 px-3">
          {spend && <SpendMeter spent={spend.spent_today_usd} cap={spend.daily_cap_usd} />}
          {health.state === "ready" && (
            <div className="font-mono text-[11px] text-muted">
              v{health.data.version} · {health.data.env}
            </div>
          )}
          {me?.auth_required && me.user && (
            <button type="button" onClick={out} className="flex min-h-9 items-center gap-2 text-[13px] text-muted hover:text-ink">
              <LogOut className="size-4" strokeWidth={1.6} aria-hidden /> Sign out ({me.user})
            </button>
          )}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-line bg-page px-4 sm:px-10">
          <span className="text-[15px] font-semibold text-ink md:hidden">Proofline</span>
          <span className="eyebrow hidden md:block">Northline Components Pvt Ltd · demo company</span>
          <StatusPill health={health} />
        </header>
        {/* Phones: the sidebar is hidden, so the same links scroll across under the header. */}
        <nav className="flex gap-1 overflow-x-auto border-b border-line bg-page px-3 py-2 md:hidden" aria-label="Main">
          {nav.map(({ to, label }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `shrink-0 rounded-full px-3 py-1.5 text-[13px] ${isActive ? "bg-sunken font-medium text-ink" : "text-muted"}`
              }
            >
              {label}
            </NavLink>
          ))}
          {me?.auth_required && me.user && (
            <button type="button" onClick={out} className="shrink-0 rounded-full px-3 py-1.5 text-[13px] text-muted">
              Sign out
            </button>
          )}
        </nav>
        <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}

function SpendMeter({ spent, cap }: { spent: string; cap: string }) {
  const s = Number(spent);
  const c = Number(cap);
  const pct = c > 0 ? Math.min(100, (s / c) * 100) : 100;
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between">
        <span className="eyebrow">AI spend today</span>
        <span className="num text-xs text-ink">
          ${s.toFixed(2)} <span className="text-muted">/ ${c.toFixed(2)}</span>
        </span>
      </div>
      <div
        className="h-1 overflow-hidden rounded-full bg-sunken"
        role="meter"
        aria-label="AI spend against today's cap"
        aria-valuemin={0}
        aria-valuemax={c}
        aria-valuenow={s}
      >
        <div
          className={`h-full rounded-full ${pct >= 80 ? "bg-coral" : "bg-blue"}`}
          style={{ width: `${Math.max(pct, 2)}%` }}
        />
      </div>
    </div>
  );
}
