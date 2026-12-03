import { Loader2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { ApiError, signIn } from "./lib/api";

/** Only paths inside this site: never send someone to another origin after sign-in. */
function safeNext(raw: string | null): string {
  return raw && raw.startsWith("/") && !raw.startsWith("//") && !raw.startsWith("/login") ? raw : "/";
}

export function LoginPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = username.trim() !== "" && password !== "" && !busy;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    signIn(username.trim(), password)
      .then(() => navigate(safeNext(params.get("next")), { replace: true }))
      .catch((err: unknown) => {
        setError(err instanceof ApiError ? err.message : "Couldn't reach the server. Try again.");
        setPassword("");
        setBusy(false);
      });
  };

  return (
    <div className="flex min-h-full items-center justify-center bg-subtle px-4 py-12">
      <div className="w-full max-w-[380px]">
        <div className="mb-8 flex items-center justify-center gap-2.5">
          <img src="/favicon.svg" alt="" className="size-8" />
          <span className="text-[20px] font-semibold tracking-[-0.02em] text-ink">Proofline</span>
        </div>

        <form onSubmit={submit} className="rounded-[var(--radius-card)] border border-line bg-page p-6 shadow-sm" noValidate>
          <h1 className="text-[20px] font-medium tracking-tight text-ink">Sign in</h1>
          <p className="mt-1 text-[14px] text-muted">Evidence-first invoice decisions for accounts payable.</p>

          <label className="mt-6 block">
            <span className="eyebrow">User name</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus
              maxLength={80}
              className="mt-1.5 block w-full rounded-lg border border-line-strong bg-page px-3 py-2 text-[15px] text-ink focus:border-blue focus:outline-none focus:ring-2 focus:ring-blue/30"
            />
          </label>
          <label className="mt-4 block">
            <span className="eyebrow">Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              maxLength={200}
              className="mt-1.5 block w-full rounded-lg border border-line-strong bg-page px-3 py-2 text-[15px] text-ink focus:border-blue focus:outline-none focus:ring-2 focus:ring-blue/30"
            />
          </label>

          {error && (
            <p role="alert" className="mt-4 rounded-lg border border-rejected-edge bg-rejected px-3 py-2 text-[13px] text-rejected-ink">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={!ready}
            className="mt-6 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-full bg-ink px-4 text-[15px] text-white disabled:opacity-40"
          >
            {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <p className="mx-auto mt-6 max-w-[320px] text-center text-[12px] leading-relaxed text-muted">
          A demo for the Zamp case study. Northline Components is a fictional company. The login was shared
          with you separately.
        </p>
      </div>
    </div>
  );
}
