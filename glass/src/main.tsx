import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { Shell } from "./components/Shell";
import { InvoicesPage } from "./invoices";
import { DashboardPage, ScorecardPage } from "./insights";
import { MailboxPage } from "./mailbox";
import { LedgerPage, PolicyPage, ReviewPage } from "./pages";
import { RunPage } from "./run";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root missing from index.html");

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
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
    </BrowserRouter>
  </StrictMode>,
);
