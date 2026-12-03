import { StrictMode, useEffect, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";

import { Shell } from "./components/Shell";
import { InvoicesPage } from "./invoices";
import { getJson, type Me } from "./lib/api";
import { LoginPage } from "./login";
import { DashboardPage, ScorecardPage } from "./insights";
import { MailboxPage } from "./mailbox";
import { LedgerPage, PolicyPage, ReviewPage } from "./pages";
import { RunPage } from "./run";
import "./styles.css";

/** Pages need a signed-in session when the server asks for one; otherwise go to /login. */
function SignedIn({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | "error" | null>(null);
  const location = useLocation();
  useEffect(() => {
    getJson<Me>("/auth/me")
      .then(setMe)
      .catch(() => setMe("error")); // engine unreachable: show the app; its status pill says so
  }, []);
  if (me === null) return null;
  if (me !== "error" && me.auth_required && !me.user) {
    return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  }
  return <>{children}</>;
}

const root = document.getElementById("root");
if (!root) throw new Error("#root missing from index.html");

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="*"
          element={
            <SignedIn>
              <Shell>
                <Routes>
                  <Route path="/" element={<InvoicesPage />} />
                  <Route path="/runs/:runId" element={<RunPage />} />
                  <Route path="/mailbox" element={<MailboxPage />} />
                  <Route path="/review" element={<ReviewPage />} />
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route path="/ledger" element={<LedgerPage />} />
                  <Route path="/policy" element={<PolicyPage />} />
                  <Route path="/scorecard" element={<ScorecardPage />} />
                </Routes>
              </Shell>
            </SignedIn>
          }
        />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
