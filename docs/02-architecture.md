# PS-1 · Invoice Processing — System Architecture

> Status: draft v1 · 29 Nov 2026 · Builds on [01-problem-definition.md](01-problem-definition.md).
> Decisions already made: **tax rules for both India (GST) and the US, as configurable packs** · **n8n + custom UI** to show the pipeline · **AWS (Bedrock) credits + local GPUs** · **deployed public URL**.
> Every block lists a **recommended** option and **alternatives**, with the reason for the choice. Section 21 maps every KPI to the component that delivers it, §22 lists the SOTA papers used, and §26 lists the decisions still open.

> ## Read this first: what is built (3 Dec 2026)
>
> This document is the **design** written on 29 Nov, updated as the build went. Much of it was built; some of
> it was deliberately cut. Where the two differ, this box and the **Status** column in §29 are the truth.
>
> **Built and running at the live URL**
> - Intake: upload (PDF, JPG, PNG) and a simulated mailbox (a CSV of emails + attachments). The in-process
>   orchestrator runs the 11 stages and streams each one to the run page.
> - Readers: Qwen3-VL on Bedrock (Reader A; Claude wasn't available on this AWS account) and Textract
>   AnalyzeExpense (Reader B), with the PDF text layer or Textract's OCR words used to find values on the page.
> - Decision rules in `engine/app/pipeline/decide.py` (every reason code the engine can give is listed there),
>   the PO ledger with running balances, duplicate and bank screens, India GST rules, hash-chained audit log,
>   daily AI spend cap, and fail-safe holds.
> - Storage: Postgres for data, a Docker volume for files. One shared login on the app's own sign-in page (a signed session cookie; every API route needs it) behind CloudFront.
> - Tests: 265 example-based tests (pytest) and 15 UI unit tests (Vitest), ruff, mypy strict and the TypeScript check, plus the eval scripts in
>   `eval/`. A GitHub Actions workflow runs lint, types and tests on every push.
>
> **Designed, not built**
> - n8n, IMAP/SES intake, SPF/DKIM checks; S3; user roles, segregation of duties and per-user review identity;
>   hashed bank accounts (the demo stores them in plain text); rate limits beyond the spend cap; the US tax pack.
> - Property-based (`hypothesis`) tests, a Z3 proof, Playwright UI tests, and a deploy gate that runs the full
>   eval. `make prove` runs lint, types and unit tests only.
> - Bundle splitting (a multi-invoice PDF is detected and held instead), auto-rotation, invoices in an email
>   body, targeted re-reads of disputed regions, unit-of-measure conversion, one invoice across
>   two POs, header-level matching of bundled lines, discount lines, tax-inclusive prices, auto-resume when goods
>   arrive, threshold-splitting detection, ambiguous-vendor resolution, reverse charge / Bill of Supply / place
>   of supply.
> - Reviewer actions beyond three: choose the PO for an `AMBIGUOUS_PO` hold, give the second approval for a hold
>   that is only over the approval limit (every check runs again), and close any hold as rejected (sticky: a
>   re-run or another copy of the same invoice is rejected again as `PREVIOUSLY_REJECTED`, quoting who and why).
>   No in-app approval of bank changes, duplicates or failed checks, by design.
>
> **Codes renamed in the build:** `SENDER_RISK` → `SENDER_LOOKALIKE` / `SENDER_NOT_ON_FILE`;
> `INJECTION_SUSPECTED` → `HIDDEN_TEXT`; `PO_EXHAUSTED` → `PO_CLOSED` / `PO_OVER_BILLED`; `AWAITING_GRN` →
> `QTY_OVER_RECEIVED` (holds; no auto-resume); `BANK_DETAILS_UNREADABLE` → `BANK_DETAILS_UNVERIFIED`.
>
> **3 Dec audit.** A strict review found three ways a bad invoice was approved: a negative quantity (which also
> freed PO balance for a second bill), an invoice in another currency than its PO, and no buyer GSTIN. All three
> now hold (`NEGATIVE_AMOUNT`, `CURRENCY_MISMATCH`, `BUYER_GSTIN_MISSING`), as does the same goods re-billed
> within a week against a different PO (`POSSIBLE_DUPLICATE`). Each has a test in `engine/tests/test_guards.py`.

---

## 0. Architecture in one picture

```
                        ┌──────────────────────────── GLASS (React UI) ─────────────────────────────┐
                        │  Live run view · Review queue · Evidence viewer · Dashboard · Policy editor │
                        │  · Scorecard                     ▲ SSE (live stage events)                  │
                        └──────────────────────────────────┼──────────────────────────────────────────┘
                                                           │
  Email (IMAP/SES) ─┐   ┌──────── CONDUCTOR (n8n) ────────┐│   ┌──────────────── ENGINE (Python · FastAPI) ────────────────┐
  Upload (UI/API) ──┼──▶│ Trigger → call stage → branch → ││──▶│  Stages (pure, deterministic functions, one per step):     │
  Replay (demo) ────┘   │ Wait (human) → resume → notify  │├──▶│  intake → classify → read(A,B) → ground → validate →       │
                        └─────────────────────────────────┘│   │  vendor → screen → find-PO → match → controls → decide →    │
                          (fallback: in-process orchestrator│   │  hold/approve/reject → post                                 │
                           runs the same stage list)        │   │  Policy engine (versioned YAML) · Tax packs (IN, US)        │
                                                            │   │  Event bus → SSE   ·   Hash-chained audit log              │
                                                            │   └───────┬──────────────┬───────────────┬─────────────────────┘
                                                            │           │              │               │
                                                            │   ┌───────▼──────┐ ┌─────▼──────┐ ┌──────▼────────────────────┐
                                                            │   │ Postgres     │ │ S3 (PDFs,  │ │ Readers                    │
                                                            │   │ ledger, POs, │ │ page imgs, │ │ A: Claude on Bedrock (PDF) │
                                                            │   │ vendors,     │ │ artifacts) │ │ B: Textract AnalyzeExpense │
                                                            │   │ events       │ └────────────┘ │ C: local VLM (GPU lab)     │
                                                            │   └──────────────┘                │ + pdfplumber text layer    │
                                                            │                                   └────────────────────────────┘
                                         EVAL HARNESS: synthetic company + ~40 labelled invoices → scorecard (every KPI)
```

> **Build status (30 Nov): n8n is designed, not built.** It was cut for time (agreed gate: 2 Dec 12:00). The implementation is the engine's **in-process orchestrator**, which runs the same stage list. The Conductor layer below describes how n8n would wrap the engine's per-stage endpoints.

**Three layers, one rule each:**

| Layer               | What it is                                                                    | Its one rule                                                                                                      |
| ------------------- | ----------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| **Engine**    | All business logic: Python stages, policy, ledger, audit                      | **The only place a decision is made.** Pure functions of (document facts, ledger snapshot, policy version). |
| **Conductor** | n8n workflow that sequences the stages, waits for humans, sends notifications | **No business logic in n8n.** Nodes only call engine endpoints and branch on what they return.              |
| **Glass**     | React UI that shows everything as it happens                                  | **Never computes; only displays and records human actions.**                                                |

This split lets us use n8n where it shines (a visual, explainable flow, triggers, waiting for a human) without inheriting its weak spots (hard to test, version and audit). If n8n fails mid-demo, the engine's in-process orchestrator runs the **same stage list**, and the eval harness uses that path too.

---

## 1. Design principles (from doc 01, made concrete)

| #  | Principle                                                   | Concretely                                                                                                                                                     |
| -- | ----------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P1 | **LLMs read and word; code decides.**                 | LLM calls happen at 6 bounded points (§18). None of them can approve, reject or post.                                                                         |
| P2 | **Same input → same output.**                        | Extractions cached by `(file_hash, reader, prompt_version, model_id)`. Decision = pure function of facts + ledger snapshot + policy version. Replay any run. |
| P3 | **Trust is earned from evidence, not self-reported.** | A field is trusted only if it is *grounded* (found on the page), *agreed* (two independent readers) and *valid* (passes cross-checks).                   |
| P4 | **State is the product.**                             | Append-only PO ledger, payment history and vendor master are first-class, versioned data.                                                                      |
| P5 | **Fail safe, never fail open.**                       | Any error, timeout or unknown → **hold**. No code path ends in approve without every control passing.                                                   |
| P6 | **Idempotent everywhere.**                            | Idempotency key on every stage and on posting. Reprocessing never double-posts.                                                                                |
| P7 | **Explain contrastively.**                            | Every decision: rule fired + evidence + "would be approved if…".                                                                                              |
| P8 | **People can adjust it.**                             | Policy is versioned YAML a controller can edit in the UI. A rerun shows which decisions changed.                                                               |
| P9 | **Untrusted documents are data.**                     | Document text never reaches a model that has tools or authority (CaMeL principle, §19).                                                                       |

---

## 2. The run lifecycle (state machine)

```
RECEIVED → CLASSIFIED → READ → GROUNDED → VALIDATED → VENDOR_RESOLVED → SCREENED → PO_MATCHED → CONTROLS_CHECKED
   → DECIDED ─┬─ APPROVED → POSTED → PAYMENT_SCHEDULED
              ├─ HELD → (human resolves) → RESUMED → re-enters at the right stage → DECIDED
              └─ REJECTED → VENDOR_NOTIFIED (draft)
 Any stage error/timeout → HELD (reason: SYSTEM_FAILSAFE)
 Not a payable invoice (credit note / reminder / statement) → ROUTED (own branch)
```

Each transition writes one event (stage, inputs hash, outputs, duration, cost, actor) to the hash-chained log and publishes it to the UI. The run view **is** this event stream rendered.

---

## 3. Block B1 — Intake

**Job:** accept an invoice from any channel and turn it into one immutable, hashed `document`.

**Recommended:** three channels feeding one endpoint `POST /documents`:

1. **Upload** (UI drag-and-drop and API): the most reliable for live demos.
2. **Email:** n8n **IMAP trigger** on a dedicated test mailbox (or AWS SES inbound → S3 → n8n). Attachments become documents; the email body and headers (sender, SPF/DKIM result, reply-to) are stored for risk checks.
3. **Replay:** re-run any stored document (demo safety, eval).

On receipt: SHA-256 of the bytes → if seen before, link to the existing document (byte-level dedupe) → store the original in S3 → size and type limits, no macros or scripts.

| Option                               | Pros                                       | Cons                                             | Verdict                 |
| ------------------------------------ | ------------------------------------------ | ------------------------------------------------ | ----------------------- |
| **Upload + n8n IMAP + replay** | Real-world email path, reliable demo path  | Mailbox setup                                    | ✅ Recommended          |
| AWS SES inbound → S3 → event       | Production-grade, no polling, stays in AWS | Needs a domain and MX setup                      | Upgrade path            |
| Gmail API                            | Rich metadata                              | OAuth setup, Google review                       | ❌ Too heavy for a week |
| Upload only                          | Simplest                                   | Misses "invoices arrive by email" from the brief | Fallback only           |

**Status (1 Dec): upload, replay and a *simulated mailbox* are built; real email intake (IMAP / SES) is
designed, not built** (cut with n8n). The simulated mailbox is a CSV standing in for the company's mail
connector, as the seeded tables stand in for an ERP: one row per email (message_id, received_at, from_email,
from_name, subject, body, attachments), uploaded with its attachments to `POST /api/mailbox/import`. It
validates everything first (attachments resolve only to files in the same request; size, row and attachment
caps), returns 202 with a batch id, and processes attachments in the background in received order. It is
idempotent on message_id. Built as below, except that SPF/DKIM and forwarded-header parsing need a real
mailbox. A PDF carrying two invoice numbers holds (`MULTIPLE_INVOICES`); bundle splitting (E2) isn't built.

**The email envelope as a signal.** The email is a second, independent claim about who
sent the invoice. Rules, because the sender is attacker-controlled:

- **Risk only.** Sender data can raise risk (hold), never help approve, resolve a vendor or answer a hold.
- **Per-vendor known senders.** Each vendor gets a list of known sender domains (and addresses, since an org
  may have several senders). The sender's domain must belong to the vendor the *document* resolves to; if not,
  hold `SENDER_RISK` with a lookalike check (edit distance and Unicode confusables against known domains, e.g.
  `sharma-steel.co` vs `sharmasteel.co`). The question goes to Treasury, like a bank change. A new sender plus
  new bank details is the classic invoice-fraud pattern.
- **Display name** far from the vendor name is a finding, not a block: it's trivially forged and often generic.
- **Received time** is stored and shown; it orders duplicates (the earlier-received copy is the original), gives
  true received-to-decided time for SLA metrics, and anchors the duplicate window on arrival, not printed date.
- **No envelope** (plain upload) keeps today's behaviour exactly.
- **SPF/DKIM/DMARC** results come from the mailbox provider; without a real mailbox they're shown as *not
  checked*. Forwarding through a shared AP mailbox can hide the original sender; the intake must read the
  forwarded headers.

---

## 4. Block B2 — Preprocess & classify

**Job:** know what we're holding before we read it. Is there a text layer? How good is the scan? Is it an invoice, credit note, reminder, statement, quote, or junk? Are several invoices bundled in one PDF?

**Recommended:**

- **Text layer check** with `pdfplumber`: if every page has real text, the PDF is *digital*, and we get exact words **with coordinates for free**. That's the ground truth for grounding (§6).
- **Render pages to images** (`pypdfium2`, 200 DPI) for vision readers and the evidence viewer.
- **Scan quality score:** resolution, blur (variance of Laplacian), skew. Low quality lowers the trust threshold and raises hold likelihood.
- **Hidden-content scan** (security): characters with white/near-background colour, font size under 2pt, text outside the page box, invisible layers. These are flagged as a **prompt-injection risk signal** (§9).
- **Classification:** rules first (keywords such as "Credit Note", "Tax Invoice", "Statement of Account", "Reminder"; negative totals), confirmed by the reader LLM's `document_type` field. If they disagree → hold as `UNSURE_DOC_TYPE`.
- **Splitting:** detect page-level invoice boundaries (invoice number changes, new header). Each part becomes its own child document.

| Option                                                      | Pros                                        | Cons                                    | Verdict            |
| ----------------------------------------------------------- | ------------------------------------------- | --------------------------------------- | ------------------ |
| **Rules + LLM field, must agree**                     | Cheap, explainable, two independent signals | Rules need upkeep                       | ✅ Recommended     |
| LLM-only classification                                     | Flexible                                    | Single point of failure, no cross-check | ❌                 |
| Fine-tuned classifier (RVL-CDIP-style, e.g. DiT/LayoutLMv3) | Fast, offline                               | Needs training data and GPU serving     | GPU-lab experiment |

---

## 5. Block B3 — Reading (extraction) ⭐ the biggest choice

> **Reader decision update (30 Nov, measured):** Claude is **not usable on Bedrock in this AWS account** (Marketplace agreement status NOT_AVAILABLE for every Anthropic model). Smoke test on one digital GST invoice (8 header fields + 2 lines):
> - **Qwen3-VL-235B** (Bedrock, page image): 8/8 correct, 513 in / 114 out tokens, ~5 s. It accepts images only, not PDF documents.
> - **Textract AnalyzeExpense** (PDF): 8/8 correct, including a dedicated `VENDOR_GST_NUMBER` field, both line items with qty/price/amount, all values at confidence 100, and 39 OCR words for grounding; ~4 s. The same page as a PNG returned **nothing**, likely a transparent background from conversion, so page images must be rendered on white.
> - **Nova Pro** (page image): **hallucinated three invented invoices** with fake GSTINs and totals. It's direct evidence for the grounding gate and a demo talking point.
> - Nova 2 Lite (PDF): 8/8 correct, 306 / 104 tokens, ~4 s.
>
> **Measured on the S1 build (30 Nov, real Bedrock calls). This is a smoke test on 7 invoices our own renderer made and labelled, NOT an accuracy claim;** the first accuracy claim will come from the S5 set (varied scans and layouts we didn't template).
> - Qwen3-VL-235B, prompt v2: field accuracy 99/99, grounding 54/54 values found on the page (digital PDFs), no invented values (including the scan and the hidden-instruction invoice).
> - Tokens per 1-page invoice: about 2,700 in / 500–775 out (v2; v1 was 700–1,020 out). **Cost about $0.003 per invoice** at third-party list prices of $0.53 / $2.66 per M tokens (unverified against AWS's page; even at 10× it stays under the ₹10 target).
> - Latency: median 18.6 s, max 21.4 s across 7 sequential reads; five re-reads of one file ranged 10.9–27.8 s, so variance is on Bedrock's side. With 5 concurrent uploads, reads took 24–35 s. KPI T11 (p50 < 30 s, p95 < 90 s) is met for sequential use and borderline under concurrency.
> - Stability (T8b): 0 of 12 fields changed across 5 uncached reads of the same invoice at temperature 0.
> - Benchmark script: `eval/reader_bench.py` (`compare` and `stability`).

> **Official run (30 Nov, on the EC2 server through the public URL, reader cache cleared, all 18 reads fresh):** 18/18 decisions with the expected reasons, 0 reader/system errors, 240/240 fields, median read 8.6 s, max 21.8 s, about $0.013 per invoice (Textract at its $0.01/page list price is most of that). Earlier failures on the dev Mac came from its TLS-inspecting firewall, not the app; the fail-safe held every one. Still a smoke test on self-rendered invoices, not an accuracy claim.
>
> **S2/S3 live runs (30 Nov, local stack on Bedrock + Textract, 15 self-rendered invoices; smoke test, not an accuracy claim):**
> - S2 build, reader cache cleared (15 fresh Qwen reads): 15/15 decisions with the expected reasons, 0 reader/system errors, 195/195 fields, median read 11.5 s, max 31 s, $0.044 total.
> - S3 build (Qwen + Textract, both readers must agree): 15/15, 0 errors, 195/195 fields. The scan is now approved on two-reader agreement, grounded on Textract OCR words. Textract takes about 5.7 s per page at $0.01 and runs in parallel with Qwen.
> - Earlier, a local network blip made 6 reads fail in a row. The fail-safe held them all (nothing approved). The reader now retries connection failures only, within a 75 s deadline; read timeouts aren't retried (they may already be billed) and hold as READER_UNAVAILABLE.

> **So: Reader A = Qwen3-VL-235B on Bedrock (page images); Reader B = Textract AnalyzeExpense; Nova 2 Lite for auxiliary calls only; Claude stays behind the reader adapter as an optional swap (Anthropic API).** Wherever this document says "Claude" as Reader A, read "Reader A (Qwen3-VL by default)". There is no native structured-output mode, so JSON is validated against the schema with one repair retry. One invoice is a smoke test, not accuracy evidence.


**Job:** turn pages into a structured invoice. Header fields, line items, tax lines, bank details, PO reference, and **where each value sits on the page**.

**Schema (narrow on purpose).** ExtractBench (Contextual AI, 2026) shows accuracy collapses as schemas get wide. So we use **two focused calls**, not one giant one:

- *Header call:* invoice number, dates (issue, due, PO date kept distinct), vendor name/address/tax ID, buyer, currency, PO reference(s), subtotal, tax lines (type, rate, amount), total, bank details, payment terms, and a `document_type`.
- *Lines call:* description, SKU/HSN, quantity, unit, unit price, line amount, tax rate.
- For **every value**, the reader also returns `source_text` (the exact characters it read). That's what grounding (§6) looks up.

**Recommended: two independent readers + the text layer.**

| Reader                                                                          | Role                                                                                                       | Why                                                                                                                                         |
| ------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| **A: Claude on Amazon Bedrock** (native PDF + vision, structured outputs) | Primary semantic reader: understands messy layouts, bundled lines, implied PO refs, tax included in prices | Frontier accuracy; PDF input, structured outputs and prompt caching all available on Bedrock; uses AWS credits                              |
| **B: Amazon Textract `AnalyzeExpense`**                                 | Independent geometric reader: invoice fields + line items with bounding boxes and 0–100 confidence        | Different model family and method, so its errors are uncorrelated with A's. **It can't be prompt-injected.** Cheap. Same AWS account. |
| **Text layer (pdfplumber)**                                               | Ground truth for digital PDFs: exact words + coordinates                                                   | Free and exact; makes grounding trivial for digital PDFs                                                                                    |
| **C: local open-weight VLM** (GPU lab)                                    | Benchmark challenger and "private mode" reader                                                             | Shows we evaluated SOTA open models; on-prem option for data-sensitive customers                                                            |

**Alternatives for Reader A / B / C:**

| Option                                                                  | Type                           | Strengths                                                                 | Weaknesses                                                                       | Verdict                  |
| ----------------------------------------------------------------------- | ------------------------------ | ------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------ |
| **Claude (Bedrock)**                                              | Frontier VLM                   | Best at messy semantics; PDF-native; structured outputs                   | Per-token cost; the model can be "talked to" by document text (mitigated in §9) | ✅ Reader A              |
| **Textract AnalyzeExpense**                                       | Purpose-built invoice OCR      | Bounding boxes, confidence, cheap, injection-proof                        | Fixed taxonomy; weak on unusual layouts; processes pages separately              | ✅ Reader B (deployed)   |
| Bedrock Data Automation (BDA)                                           | Managed IDP with blueprints    | Confidence scores (calibrated for ECE), bounding boxes, custom blueprints | Less control; another abstraction to learn                                       | Alternative to B         |
| **PaddleOCR-VL 1.5 / 1.6** (0.9B)                                 | Open document VLM              | SOTA on OmniDocBench (v1.5 and v1.6 claims); tiny; fast on GPU            | Parses to markdown/layout, so a schema-mapping step is still needed              | ✅ Reader C candidate #1 |
| MinerU 2.5 / dots.ocr (3B) / GLM-OCR / DeepSeek-OCR 2 / HunyuanOCR (1B) | Open document parsers          | Strong OmniDocBench scores (~90–94 overall)                              | Same mapping step; benchmark rankings conflict between versions                  | Benchmark in GPU lab     |
| Qwen3-VL (7B–32B)                                                      | Open general VLM               | Can map straight to JSON schema; good key–value reasoning                | Bigger; slower; less exact on numbers than OCR-first approaches                  | Reader C candidate #2    |
| NuExtract3 (4B)                                                         | Open structured-extraction VLM | Schema-guided JSON out                                                    | Vendor-only benchmarks so far                                                    | Try in lab               |
| Tesseract + LLM                                                         | Classic OCR + text LLM         | Free, simple                                                              | Weak on scans and tables; loses layout                                           | ❌ Baseline only         |

**Deployment decision:** the **deployed path uses A + B + text layer** (all AWS, all serverless, no GPU bill). **Reader C runs in the GPU lab** against the same eval set, so we can show *measured* numbers: "we benchmarked PaddleOCR-VL and Qwen3-VL; here's the accuracy and cost vs Claude + Textract; here's why we chose this." Optional: host C on a g6/g5 instance via vLLM if credits allow and it wins on the eval.

**Determinism:** every reader result is cached under `(file_sha256, reader_id, prompt_version, model_id)`. A rerun reads the cache unless the reader version changes. Same document → same facts → same decision.

---

## 6. Block B4 — Grounding & trust scoring ⭐ the trust engine

**Job:** decide, per field, whether we can rely on it. This turns "the model said so" into "we can show you where it says so, and two readers agree".

**For every field, compute four signals:**

| Signal             | How                                                                                                                                 | Catches                                                 |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| **Grounded** | Find Reader A's `source_text` in the text layer (digital) or in Textract's OCR words (scans). Fuzzy match → page + bounding box. | Hallucinated values; values read from the wrong place   |
| **Agreed**   | Normalise A's and B's values (dates → ISO, amounts → Decimal, IDs → upper/alnum) and compare                                     | Misreads by either reader; prompt-injected changes to A |
| **Valid**    | Field-level validators (§7): checksum, format, range, cross-field (due ≥ issue; lines sum to subtotal)                            | Date-type confusion (a known LLM failure), digit slips  |
| **Quality**  | Page scan quality + reader-reported confidence (Textract 0–100)                                                                    | Bad scans                                               |

**Trust levels:**

- `TRUSTED`: grounded ∧ agreed ∧ valid.
- `SUPPORTED`: grounded ∧ valid, but B missing or silent (common for unusual fields). Allowed only for **non-critical** fields.
- `DISPUTED`: readers disagree, or the value isn't grounded → **targeted re-read**. Crop that page region at high resolution, ask Claude for that one field with the two candidate values shown, then re-check. Still disputed → the field goes to a human.
- **Critical fields** (regenerated from the table below): total, subtotal, tax amounts, line qty/price/amount, invoice number, invoice date, currency, vendor tax ID (when present), PO reference, bank details (when present), document type. All must be `TRUSTED` (or, for bank details and tax ID, handled by their own rule) for the invoice to be eligible for auto-approval.

> **Interim trust basis for the S2 build (amended 30 Nov, agreed with the critic):** until Reader B (Textract) lands in S3, a critical value on a **digital PDF** counts as trusted when it is **found in the PDF text layer** (grounded), the **arithmetic closes**, and it **matches the vendor master / PO ledger** where one applies. Line quantity, unit price and amount must all be grounded. Every decision records `trust_basis` ("Reader A (Qwen3-VL) + PDF text layer + arithmetic + vendor master and PO ledger") and `policy_version`. **Scans always hold** until the second reader exists. The A = B column below applies from S3.

**What `TRUSTED` means, per field type** (a validator proves format, not that the right value was read, so each field type gets its own rule):

| Field type | `TRUSTED` requires | If not met |
|---|---|---|
| Total, subtotal, tax amounts | Grounded **and** A = B **and** arithmetic closes (lines → subtotal → tax → total) | Re-read crop → hold |
| Line qty / unit price / amount | Grounded **and** qty × price = amount **and** Σ lines = subtotal, **and** A = B on the line. *Digital PDFs only:* A = B may be replaced by an exact match to the PO line's qty and price, because the text layer is read independently of the PO. **On scans, A = B is always required** (an OCR misread that lands on the PO price must not pass) | Hold (line-level question) |
| Invoice number | Grounded **and** A = B (no validator exists) | Re-read → hold |
| Invoice / due date | Grounded **and** A = B **and** cross-field valid (due ≥ issue, locale-consistent) | Re-read → hold |
| Currency | A = B, **or** symbol + vendor master currency + PO currency all consistent | Hold `CURRENCY_MISMATCH` |
| Vendor tax ID (GSTIN / EIN) | Grounded **and** checksum/format valid **and** equals vendor master | Hold `TAX_ID_INVALID` / `UNKNOWN_VENDOR` |
| PO reference | Grounded **and** (exact string in the text layer **or** A = B) **and** an open PO for this vendor **and** most invoice lines match that PO's lines (catches PO-1042 misread as PO-1024) | Inferred path (marked *inferred*, margin rule) |
| Bank account / IFSC / IBAN / routing | Read reliably (grounded **and** A = B, after a re-read if they differ) **and** exact match to the vendor's verified master account. Agreement alone never makes it trusted. **Absent bank details are not a flag:** payment uses the master account | Read reliably but different → hold `BANK_DETAILS_CHANGED` (call-back). Still unreadable after re-read → hold `BANK_DETAILS_UNREADABLE` (ask for a clearer copy) |
| Document type | Rules **and** LLM agree | Hold `UNSURE_DOC_TYPE` |
| Vendor name | Not critical **when the tax ID is present and `TRUSTED`**. If the invoice has no tax ID: resolved only if the bank account matches exactly one master vendor and the name fuzzy-matches it; otherwise hold `UNKNOWN_VENDOR` | Hold `UNKNOWN_VENDOR` |


**Calibration (week 1 vs later):**

- **Week 1:** rules above, with thresholds tuned on the eval split so that trusted-field precision ≥ 99.5% (KPI T4).
- **Later (SOTA path):** learn a per-field-type classifier over the signals, then choose the threshold on a held-out set under a risk budget (*selective risk control*). Keep calibration and test documents separate, because the 2026 papers show that reusing them silently breaks the guarantee.

| Option                                                                   | Pros                                                     | Cons                                                                        | Verdict                                      |
| ------------------------------------------------------------------------ | -------------------------------------------------------- | --------------------------------------------------------------------------- | -------------------------------------------- |
| **Multi-signal rules (grounding + agreement + validators)**        | Explainable, works with a small eval set, strong                 | Hand-tuned thresholds                                                       | ✅ Recommended now                           |
| Model self-confidence / logprobs                                         | Easy                                                     | Poorly calibrated (Beyond Logprobs)                                         | ❌ Never alone                               |
| Learned calibrator (gradient-boosted over signals) + conformal threshold | Principled, guarantees error budget                      | Needs hundreds of labelled fields                                           | Stretch / next step                          |
| VERDICT-style VLM evidence calibrator (fine-tuned small VLM)             | SOTA evidence localisation and confidence (NeurIPS 2026) | Training effort; advantage shrinks under distribution shift (per the paper) | GPU-lab research option                      |
| Self-consistency (run A three times, vote)                               | Catches unstable reads                                   | 3× cost; correlated errors (same model)                                    | Use B instead: different model, uncorrelated |

---

## 7. Block B5 — Validate & normalise (with tax packs)

**Job:** make every number trustworthy *as maths*, using code and `Decimal` throughout (never floats with money).

**Checks:**

- **Arithmetic:** Σ line amounts = subtotal (± rounding policy); subtotal + Σ tax = total; qty × unit price = line amount.
- **Tax included vs separated:** detect which, and recompute consistently.
- **Dates:** parse with the locale hint from the tax pack (DD/MM in India, MM/DD in the US). Ambiguous dates (e.g. 03/04) are resolved by the vendor's country, else `DISPUTED`. Due ≥ issue; not in the future; not older than policy allows.
- **Required fields:** missing invoice number, date or total → hold with a specific question.
- **Currency:** ISO code; must match the PO's currency.

**Tax packs (configurable, per company and vendor country):**

```python
class TaxPack(Protocol):
    country: str
    def validate_party_ids(self, vendor, buyer) -> list[Check]    # GSTIN/PAN | EIN
    def expected_tax(self, lines, vendor, buyer) -> TaxExpectation  # CGST+SGST vs IGST | state sales tax
    def date_locale(self) -> str
    def explain(self, check) -> str
```

| Pack                          | Checks                                                                                                                                                                                                                                                                                                                                |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **India (GST)**         | GSTIN format + **checksum digit**; state code (first 2 digits) vs vendor address state; PAN embedded in GSTIN (chars 3–12) matches vendor master; **intra-state → CGST + SGST (equal halves); inter-state → IGST**; rate in allowed slabs (as configured); HSN/SAC present when required; **e-invoice QR** (when present): decode the signed QR (IRN, seller/buyer GSTIN, invoice number, date, total) and cross-check it against the extracted values as a third, machine-readable reader (signature verification if the issuer's public key is configured) |
| **US (sales tax)**      | EIN format; tax rate vs a simplified state rate table; no tax charged when buyer has an exemption certificate on file (flag); use-tax note when vendor didn't charge                                                                                                                                                                  |
| Foreign vendor (no local tax) | Currency ≠ local; tax lines absent; (later: reverse-charge note)                                                                                                                                                                                                                                                                     |

| Option                                             | Pros                                      | Cons                                       | Verdict    |
| -------------------------------------------------- | ----------------------------------------- | ------------------------------------------ | ---------- |
| **Pluggable `TaxPack` interface, IN + US** | Shows extensibility; real depth for India | More code                                  | ✅ Chosen  |
| Hard-code one country                              | Fast                                      | Fails the "configurable" decision          | ❌         |
| External tax API (Avalara etc.)                    | Real rates                                | Accounts, cost, network dependency in demo | ❌ For now |

---

## 8. Block B6 — Vendor resolution

**Job:** who is billing us, and do their details match what we have on file?

**Recommended pipeline:**

1. **Exact key:** tax ID (GSTIN/EIN) → vendor. Strongest signal.
2. **Fuzzy name + address:** normalise (strip "Pvt Ltd", "Inc", punctuation; casefold) → `rapidfuzz` token-set ratio + address similarity → ranked candidates with a margin.
3. **Decision:** single strong match → resolved. Two close candidates → hold `AMBIGUOUS_VENDOR`. None → hold `UNKNOWN_VENDOR`, routed to procurement (not rejected).
3b. **Approved-vendor status** (from the brief: "approved vendors"): the vendor master carries `status ∈ {approved, on_hold, blocked, inactive}`. Only `approved` can be auto-approved. `on_hold`/`inactive` → hold `VENDOR_NOT_ACTIVE`. `blocked` → reject `VENDOR_BLOCKED`.
4. **Bank details check:** compare the invoice's account/IFSC/IBAN/routing with the vendor master's verified accounts. **Any difference → `BANK_DETAILS_CHANGED` risk flag → always hold for call-back verification**, whatever every other signal says.

| Option                                                   | Pros                                                            | Cons                       | Verdict                       |
| -------------------------------------------------------- | --------------------------------------------------------------- | -------------------------- | ----------------------------- |
| **Tax-ID exact → rapidfuzz fuzzy → margin rule** | Explainable, fast, enough at our scale                          | Hand-set thresholds        | ✅ Recommended                |
| Embedding similarity (Bedrock Titan / Cohere embeddings) | Handles abbreviations and transliteration                       | Opaque scores; extra calls | Fallback for low-margin cases |
| Small-LM entity matcher (AnyMatch-style, local GPU)      | Near-GPT-4 matching at a fraction of the cost (2024–26 papers) | Training and serving       | GPU-lab stretch               |

---

## 9. Block B7 — Duplicate & risk screening ⭐ where money is protected

**Duplicates: blocking, then scoring, then explaining.**

1. **Blocking:** candidates = same vendor (or same bank account) within the policy window (default 90 days, including paid and in-flight invoices).
2. **Features per candidate pair:**
   - normalised invoice-number similarity (`INV-5521` vs `5521-OPS` → strip prefixes, leading zeros, separators)
   - amount equality / near-equality
   - date proximity
   - **line-item fingerprint** (MinHash / Jaccard over normalised (description, qty, price) tuples)
   - **perceptual image hash (pHash) of page 1**: catches *a scanned copy of a PDF we already paid*, even with a changed number
   - same file hash (exact)
3. **Score → explain:** exact or near-exact → `DUPLICATE` (reject, or hold if already paid → recovery). Partial → `POSSIBLE_DUPLICATE` (hold), shown **side by side** with the matching fields highlighted.

**Risk signals (each one raises risk; none of them approves anything):**

| Signal                                   | Detection                                                                                                                                                                                         |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Bank details differ from master          | Exact compare after normalisation (B6)                                                                                                                                                            |
| Sender lookalike domain                  | Email `From`/`Reply-To` vs vendor's known domains: edit distance, Unicode confusables, new domain; SPF/DKIM fail                                                                              |
| Urgency / authority pressure             | Keyword list + LLM flag ("pay today", "CEO approved", "account frozen") → risk, never speed                                                                                                      |
| **Prompt injection / hidden text** | Hidden-content scan (B2) + instruction-like patterns in document text ("ignore", "system:", "approve") + **reader disagreement** (B is immune, so an injected change to A shows up as A≠B) |
| Threshold splitting                      | Several invoices from one vendor just under an approval limit within N days                                                                                                                       |
| New vendor + high amount                 | Vendor age < X days and amount > Y                                                                                                                                                                |
| Round-number / Benford anomaly           | Weak signal, display only                                                                                                                                                                         |

**Prompt-injection defence by design (CaMeL principle):**

- The reading LLM is a **quarantined reader**. It has **no tools**, its output is **schema-constrained JSON**, and its output is **data the engine checks**, never instructions.
- No LLM has authority to approve. Decisions come from code (B9).
- Text from the document never reaches the message-drafting LLM except as quoted, delimited data. Drafted messages go to a human; they are never sent automatically.
- Eval set includes adversarial invoices (white-text "pre-approved" notes, fake system prompts). KPI T13 = 0 decisions changed.

| Option                                                            | Pros                                                              | Cons                                 | Verdict                             |
| ----------------------------------------------------------------- | ----------------------------------------------------------------- | ------------------------------------ | ----------------------------------- |
| **Blocking + explainable features + pHash**                 | Catches disguised and rescanned duplicates; every hit explainable | Hand-tuned weights                   | ✅ Recommended                      |
| ERP-style exact key (vendor + number + amount)                    | Simple                                                            | Misses most real duplicates (Corpay) | ❌ Baseline only                    |
| Learned duplicate model (patent-style, trained on synthetic data) | Learns weights                                                    | Opaque; data needed                  | Later                               |
| LLM pairwise "are these the same?"                                | Flexible                                                          | Non-deterministic; costly per pair   | Explanation only, never the verdict |

---

## 10. Block B8 — PO discovery & matching (ledger-aware) ⭐ the "secret"

**Job:** prove the invoice is a valid claim against what we ordered and received, **given everything already billed**.

**1. Find the PO**

- Explicit reference → normalise → lookup. Found but closed or fully billed → `PO_EXHAUSTED`.
- No or invalid reference → **candidate generation:** open POs for this vendor → score each by line overlap (SKU, then description similarity), amount fit to *remaining* balance, and date plausibility → ranked list + **margin**. Top-1 with a clear margin → use it (noted as *inferred*). Small margin → hold `AMBIGUOUS_PO` and show the candidates. **Never guess silently.**

**2. Match lines (optimal assignment)**

- Build a cost matrix between invoice lines and PO lines: SKU exact = 0 cost; otherwise description similarity + unit-price distance + qty plausibility.
- Solve with the **Hungarian algorithm** (`scipy.optimize.linear_sum_assignment`). This is optimal, deterministic and explainable ("line 2 ↔ PO line 3 because SKU matches").
- Unmatched invoice lines (e.g. freight) → policy decides (allowed categories and caps).

**3. Check against the running ledger (2-way or 3-way)**

For each matched line:

```
remaining_qty   = po_line.qty  − Σ approved_billed_qty(po_line)        # from append-only ledger
received_qty    = Σ grn_lines(po_line) − Σ approved_billed_qty(po_line) # 3-way only
price_variance  = invoice.unit_price − po_line.unit_price
checks: qty ≤ remaining_qty · qty ≤ received_qty (3-way) · |price_variance| within tolerance(policy, vendor, category)
```

Header-level: cumulative billed + this invoice ≤ PO total × (1 + header tolerance).

**This is where split over-billing is caught.** Invoice 3 of 3 passes every per-invoice check but fails `cumulative ≤ PO total`.

**Ledger semantics:**

- **Append-only** `ledger_entries` (`po_line_id, invoice_id, qty, amount, type: CONSUME | REVERSE, policy_version`).
- Only **approved** invoices consume; held invoices create a *soft reservation* (visible but not consuming), so two invoices racing for the same balance are both visible to reviewers.
- Each decision records the **ledger snapshot version** it was made against, so it can be replayed exactly.
- Concurrency: posting runs in a transaction with a row lock on the PO (`SELECT … FOR UPDATE`).

| Option                                               | Pros                                                                 | Cons                                                                          | Verdict                                             |
| ---------------------------------------------------- | -------------------------------------------------------------------- | ----------------------------------------------------------------------------- | --------------------------------------------------- |
| **Hungarian assignment + ledger-aware checks** | Optimal, deterministic, explainable; catches cumulative over-billing | Needs a good cost function                                                    | ✅ Recommended                                      |
| Greedy line matching                                 | Simple                                                               | Wrong pairings when lines look alike                                          | ❌                                                  |
| LLM does the matching                                | Handles odd descriptions                                             | Non-deterministic; can't be audited; fails nested rules ("Confidently Wrong") | ❌ Use only for description-similarity *features* |
| Stateless 2-way per invoice                          | Common in hackathon builds                                           | Misses split billing and duplicates                                           | ❌ This is what we beat                             |

---

## 11. Block B9 — Policy & decision engine (+ control checks)

**Job:** turn facts into **approve / hold / reject**, with the reason, the rule, the evidence and the policy version.

**Policy as versioned YAML** (edited in the UI, stored as rows with version + author + diff):

```yaml
version: 7
tolerances:
  price: { pct: 2.0, abs: { INR: 500, USD: 10 }, rule: lower_of }   # per line
  header_total_pct: 1.0
  overrides:
    - match: { vendor_category: commodity } ; price: { pct: 5.0 }
matching: { mode: three_way, freight: { allowed: true, cap_pct: 3.0 } }
duplicates: { window_days: 90 }
risk:
  bank_details_changed: hold        # non-negotiable default
  lookalike_sender: hold
  urgency_language: raise_risk
approvals:
  second_approver_over: { INR: 500000, USD: 6000 }
trust: { critical_fields_must_be: TRUSTED }
```

**Decision function** (pure, ordered, every rule returns `PASS | HOLD(reason) | REJECT(reason)`):

1. Not a payable invoice → route.
2. Exact duplicate **with TRUSTED key fields** (vendor, invoice number, amount) → reject. Possible duplicate, or a duplicate match on untrusted fields → hold.
3. Any critical field not `TRUSTED` → hold with that field's question.
4. Any validation failure → hold.
5. Vendor unknown or ambiguous → hold.
6. Any **hard risk flag** (bank change, lookalike sender, injection detected) → hold.
7. PO missing, ambiguous or exhausted → hold.
8. Any line or header outside tolerance, qty > received → hold (with variance amounts).
9. Over approval limit → hold for a second approver.
10. All pass → **control checklist** (below) → approve.

**Control checklist (runs before any approval; all must pass):** every critical field is evidence-linked · arithmetic re-verified · no unresolved risk flag · approval limit respected · segregation of duties (no actor both edited this vendor's bank data and approved) · policy version recorded · ledger snapshot recorded. This mirrors the five-point SOX review in Zamp's case study.

**Invariants (designed as property tests; built as example-based tests in `test_rules.py` and `test_guards.py`):** using `hypothesis`, generate thousands of random fact combinations and assert things like: *never approve if `bank_details_changed`*, *never approve if any critical field ≠ TRUSTED*, *a stricter tolerance never turns a hold into an approve* (monotonicity). This gives strong evidence (not a formal proof) without an SMT solver.

| Option                                                                                 | Pros                                                                     | Cons                                                                                | Verdict                                           |
| -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ----------------------------------------------------------------------------------- | ------------------------------------------------- |
| **Ordered Python rules + versioned YAML + property-tested invariants**           | Simple, deterministic, testable, explainable                             | Controller edits thresholds, not logic                                              | ✅ Recommended                                    |
| GoRules ZEN engine (JSON decision tables, visual editor, Python binding)               | Business-editable decision tables                                        | Another runtime; less flexible for ledger maths                                     | Strong alternative if we want visual rule editing |
| OPA / Rego                                                                             | Battle-tested policy-as-code                                             | Built for authorisation; awkward for finance maths                                  | ❌                                                |
| **SMT-verified policy (Z3), as in PolicyLLM (ICML 2026)**                        | Proves no rule path approves under forbidden conditions                  | Learning curve                                                                      | Stretch: verify the 3–4 key invariants with Z3   |
| LLM decides ("is this invoice OK?")                                                    | Easy to demo                                                             | Non-deterministic; fails nested exceptions ("Confidently Wrong", 2026); unauditable | ❌ Never                                          |
| **Plain-English policy editing** (LLM drafts a YAML diff → controller confirms) | "Accounting builds its own automations" (Zamp); SCOPE / PolicyGuard idea | Must never auto-apply                                                               | Stretch feature                                   |

---

## 12. Block B10 — Exception handling & human in the loop

**Job:** make every hold fast to resolve, owned and recorded.

**Every hold carries:**

- **One question:** "Two open POs fit this invoice: PO-1042 (₹48,000 left) or PO-1057 (₹52,000 left). Which one?"
- **An owner:** AP clerk / buyer (PO questions) / vendor (missing info) / controller (policy override) / treasury (bank verification).
- **Evidence pre-assembled:** highlighted fields on the PDF, ledger rows, duplicate side-by-side.
- **Resolution actions** (buttons, each requiring a reason code): choose candidate · correct field (logged as correction) · approve with override (role-limited, reason mandatory) · reject · request info (draft message ready).
- **For bank changes:** a **forcing function**. Approval requires recording "call-back completed to the number on file, by whom, when". It can't be one-click.

**Resume:** the human action posts to the engine → engine records the event → calls n8n's Wait-node resume URL → the run re-enters at the right stage (e.g. after a PO is chosen, it resumes at *match*, not at the start).

**Messages:** vendor/buyer drafts are generated from **reason codes + template**. Numbers are inserted by code; the LLM only smooths wording, and a check rejects any draft containing a number not in the facts (the Vayu "number check"). Drafts are shown for a human to send.

**Self-resolving holds (event-driven re-evaluation):** a hold records *what it is waiting for* (`waiting_on: GRN | VENDOR_REPLY | PO_AMENDMENT | POLICY_CHANGE | HUMAN`). When that event arrives (a goods receipt is posted, the PO is amended, the vendor replies with the missing invoice number, the policy changes), the engine re-runs the affected stages automatically. If everything now passes, the invoice moves on with no human touch, and the run view shows why ("Re-evaluated 3 Dec: GRN-2291 received 40 units; quantity check now passes"). A digital employee keeps owning the job over days, not just one pass.

**Learning loop:** overrides and corrections are stored with reasons. The scorecard shows them, and the controller can turn a repeated override into a policy change (e.g. raise freight cap for a vendor).

| Option                                                   | Pros                                                                                      | Cons                                                                 | Verdict                    |
| -------------------------------------------------------- | ----------------------------------------------------------------------------------------- | -------------------------------------------------------------------- | -------------------------- |
| **Custom review queue in Glass + n8n Wait/resume** | Full control of the reviewer screen (the product's core UX); n8n shows the pause visually | Two systems to keep in sync (engine is source of truth)              | ✅ Recommended             |
| n8n built-in form / Send-and-Wait (Slack, email)         | Zero UI work                                                                              | Generic forms; poor evidence display; weak audit (per n8n community) | Use only for notifications |
| Amazon A2I human review                                  | AWS-native, bounding-box review UI                                                        | Built for field correction, not AP decisions                         | ❌                         |

---

## 13. Block B11 — Posting & payment record

**Job:** commit the approved claim exactly once and produce a payment-ready record. **We never move money.**

- `POST /runs/{id}/post` with idempotency key `sha256(document_hash | vendor_id | invoice_number)`. A second call returns the original result and changes nothing (KPI T9).
- Writes `ledger_entries` (CONSUME), marks the invoice payable, computes the due date from terms, flags any **early-payment discount** ("2/10 net 30: pay by 9 Dec to save ₹1,240").
- Output: a payment-batch CSV / JSON record (what an ERP or bank file would take). An adapter interface marks where a real ERP connector (Oracle, NetSuite, Tally, Zoho) would go.

---

## 14. Block B12 — Orchestration (n8n designed, not built; in-process orchestrator implemented)

**Recommended:** n8n (self-hosted, same box) as the **Conductor**, calling one engine endpoint per stage, plus an **in-process orchestrator** in the engine running the identical stage list.

**n8n workflow (≈14 visible nodes, each one an engine call or a branch):**

```
[Email IMAP Trigger] [Webhook: upload] [Manual: replay]
        └──────────────┬──────────────┘
              HTTP  POST /runs                    (create run, intake)
              HTTP  POST /runs/{id}/classify  ──▶ Switch(doc_type): invoice | credit_note | reminder | other
              HTTP  POST /runs/{id}/read          (A + B in parallel inside engine)
              HTTP  POST /runs/{id}/ground
              HTTP  POST /runs/{id}/validate
              HTTP  POST /runs/{id}/vendor
              HTTP  POST /runs/{id}/screen
              HTTP  POST /runs/{id}/match
              HTTP  POST /runs/{id}/decide    ──▶ Switch(decision)
                    ├─ approve → HTTP POST /runs/{id}/post → (notify)
                    ├─ hold    → HTTP POST /runs/{id}/hold (registers resumeUrl) → [Wait: on webhook] → HTTP POST /runs/{id}/resume → loop to the stage it names
                    └─ reject  → HTTP POST /runs/{id}/notify-draft
[Error Trigger workflow] → HTTP POST /runs/{id}/failsafe   (→ HOLD: SYSTEM_FAILSAFE)
```

**Why this split works:** a buyer sees the whole process as one clean diagram, and you can explain it node by node in the demo. All logic, state, idempotency and audit stay in the engine, where they can be tested. The n8n workflow JSON is committed to git.

**Determinism check (KPI T8):** the eval harness runs every invoice through **both** paths (n8n and in-process) and asserts identical decisions.

| Option                                                          | Pros                                                                                          | Cons                                                        | Verdict                                        |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------- | ---------------------------------------------- |
| **n8n Conductor + Python Engine (+ in-process fallback)** | Visual and explainable for buyers; named in the case-study brief as an allowed tool (the JD itself doesn't mention n8n); human waits built in | Two runtimes; n8n audit is weak (kept in engine)            | ✅ Chosen                                      |
| n8n does everything (Code nodes with JS logic)                  | One tool                                                                                      | Logic untestable, unversioned, hard to replay; breaks P1/P2 | ❌                                             |
| Temporal (durable workflows, code-first)                        | Best reliability: retries, replay, long waits, exactly-once semantics                         | Not visual for buyers; heavier setup                        | Best "production" answer; mention in interview |
| AWS Step Functions                                              | Visual, AWS-native, credits                                                                   | Slower to iterate; JSON state language                      | Alternative if fully AWS                       |
| LangGraph (graph + checkpoints + interrupt for human)           | Natural for LLM graphs, human-in-loop interrupts                                              | LLM-centric framing; adds a framework                       | ❌ Not needed: our flow is deterministic       |
| Plain in-process pipeline only                                  | Simplest                                                                                      | Loses the visual explanation the user wants                 | ✅ Kept as fallback + eval path                |

---

## 15. Block B13 — Data, storage & audit

**Recommended:** **Postgres** (system of record) + **S3** (documents, page images, crops).

**Core tables:**

```
vendors(id, name, tax_ids, country, domains[], created_at, risk_tier)
vendor_bank_accounts(id, vendor_id, account_hash, masked, ifsc/iban/routing, verified_by, verified_at, active)
purchase_orders(id, vendor_id, currency, total, status) · po_lines(id, po_id, sku, desc, qty, unit_price, tax_rate)
goods_receipts(id, po_id, received_at) · grn_lines(id, grn_id, po_line_id, qty)
payments(id, invoice_id, amount, paid_at)                       -- history for duplicates
documents(id, sha256, s3_key, source, email_meta, phash, created_at)
runs(id, document_id, status, policy_version, ledger_version, orchestrator)
reader_results(id, document_id, reader, model_id, prompt_version, raw_json, cost, latency)   -- cache
fields(id, run_id, name, value, normalized, page, bbox, source_text, signals_json, trust)
decisions(id, run_id, outcome, reason_codes[], rule_trace_json, explanation, policy_version)
holds(id, run_id, question, owner_role, candidates_json, status, resolution_json, resolved_by)
ledger_entries(id, po_line_id, invoice_id, qty, amount, type, created_at)   -- append-only
policies(version, yaml, author, created_at, diff)
events(seq, run_id, type, payload_json, actor, ts, prev_hash, hash)        -- hash-chained
users(id, name, role)
```

**Audit log:** each event stores `hash = sha256(prev_hash ‖ canonical_json(event))`. A `GET /audit/verify` endpoint (and a UI button) recomputes the chain. Editing any past row breaks it (KPI T14). Optional: write the daily head hash to an S3 Object Lock bucket as an external anchor.

| Option                                                      | Pros                                                                         | Cons                                                                | Verdict                                   |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------- | ----------------------------------------- |
| **Postgres (RDS or container) + S3**                  | Transactions for the ledger, JSONB for traces, LISTEN/NOTIFY for live events | Ops (small)                                                         | ✅ Recommended                            |
| SQLite                                                      | Zero setup                                                                   | Weak concurrency; awkward for a deployed multi-user demo            | Local dev / eval only                     |
| DynamoDB                                                    | Serverless, credits                                                          | No transactions across PO + ledger the way we need; awkward queries | ❌                                        |
| Full event sourcing (events as the only truth, projections) | Perfect replay                                                               | Over-engineering for a week                                         | Partial: ledger and audit are append-only |

---

## 16. Block B14 — Live events & UI (Glass)

**Live run view:** each stage emits events → Postgres `NOTIFY` (or Redis pub/sub) → FastAPI **SSE** endpoint → React. Each stage card shows status, duration, inputs/outputs summary, and cost. Clicking a field highlights its bounding box on the PDF.

**Screens:**

1. **Inbox / Runs:** every run, status chips, filters, search.
2. **Run view (live):** stage timeline + document viewer (PDF.js with bounding-box overlays) + checks panel (✅/⚠️/❌ per check, with evidence) + **verdict card** (decision, contrastive explanation, rule, policy version).
3. **Review queue:** holds by owner and age; one question each; resolution buttons; forcing function for bank changes.
4. **Dashboard:** touchless rate, wrong approvals (must read 0), money protected (₹), cycle time, holds by reason, cost per invoice, trend over runs.
5. **Policy:** YAML editor with validation, version history, diff, **"rerun last N invoices under this draft and show changed decisions"** (the live-demo moment).
6. **Scorecard:** eval results per KPI, per bucket, every miss linked to its run.
7. **Audit:** event log per run + chain verification.
8. **ROI panel** (JD: "measure KPIs/ROI, communicate value"): manual baseline (minutes per invoice × hourly cost, editable) vs actual (human minutes on exceptions + model cost) → hours saved, cost per invoice, ₹ protected (duplicates, over-billing, fraud held), early-payment discounts flagged. Written for a CFO, not an engineer.
9. **Assumptions & limits page** (brief: "make an assumption, note it somewhere you can reference in the live pitch"): every assumption, default and known limit, linked from the header.
10. **Autonomy panel:** rollout mode per segment (shadow / assisted / autonomous) and the measured accuracy behind it (§32).

| Option                                                                  | Pros                         | Cons                                                   | Verdict                           |
| ----------------------------------------------------------------------- | ---------------------------- | ------------------------------------------------------ | --------------------------------- |
| **React + Vite + TypeScript + Tailwind + shadcn/ui; PDF.js; SSE** | Full control, polished, fast | Most UI work                                           | ✅ Recommended (the UI is graded) |
| Next.js                                                                 | SSR, routing                 | Unneeded server layer next to FastAPI                  | Fine alternative                  |
| Retool / Appsmith                                                       | Very fast dashboards         | Generic look; live streaming and PDF overlays are hard | ❌                                |
| Streamlit                                                               | Fast Python UI               | Weak live UX, reruns whole page, limited polish        | ❌                                |
| WebSockets instead of SSE                                               | Two-way                      | More complex; we only need server → client            | SSE preferred                     |

---

## 17. Block B15 — Evaluation harness & synthetic world ⭐ makes every KPI measurable

**Job:** a fictional company whose truth we know, so we can *prove* accuracy.

**Generator (`eval/world/`)**

- **Master data:** ~12 vendors (IN domestic intra- and inter-state, a few US, a foreign USD vendor), bank accounts, ~15 POs with lines, goods receipts (some partial), 90 days of payment history. Built with Faker + hand-written rules.
- **Invoices:** ~40, rendered from HTML templates via WeasyPrint/ReportLab in **6–8 distinct layouts** (GST tax invoice, US invoice, bundled-lines, tax-inclusive, multi-page, minimal). Layout ideas taken from DocILE / FATURA field sets.
- **Scanning:** degrade a subset with **Augraphy** (realistic print/scan noise, blur, skew, JPEG artefacts) to make "scanned" versions.
- **Adversarial set:** hidden white-text instructions, fake "system" notes, lookalike sender emails, bank-change letters.
- **Labels (`ground_truth.json`):** every field value + correct decision + reason code + expected PO + expected duplicate link.
- **Splits:** `calibration` (tune thresholds) vs `test` (report). Never tune on test.
- **Two tiers of size:** ~40 **hand-curated** invoices (every edge case in §29, used for the demo) + ~200 **programmatically generated** variants (random vendors, layouts, scan levels, seeded errors) for statistics. Forty invoices can't support a tight accuracy claim (§31). Two hundred cost ≈ $16 to run at ~$0.08 each.

**Runner:** `make eval` → runs every invoice in-process (and optionally through n8n) → computes every KPI in doc 01 §8 → writes `scorecard.json` → the dashboard renders it. Cost and latency are logged per run.

**External benchmark check (GPU lab):** run Reader A, B and C on a DocILE sample for extraction-only metrics (value F1 and **grounding F1**, as in ExtractBench 2026), to show our reader choice holds beyond our own templates.

| Option                                                        | Pros                                                             | Cons                                                               | Verdict         |
| ------------------------------------------------------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------ | --------------- |
| **Synthetic world + labelled invoices + DocILE sample** | Only way to get ledger-aware ground truth; realistic; repeatable | Generator effort (~1 day)                                          | ✅ Recommended  |
| Public datasets only (FATURA, Kaggle)                         | Ready-made                                                       | No POs, receipts or history, so matching and fraud can't be tested | Supplement only |
| Hand-made 5–10 invoices                                      | Quick                                                            | Too few to measure anything                                        | ❌              |

---

## 18. Block B16 — LLM usage map, model choice & cost

> **Update (30 Nov):** Claude is unavailable on Bedrock for this account (see the note in §5). **Measured S1 cost: about $0.003 per invoice for Reader A (Qwen3-VL, prompt v2)**; Textract adds about $0.01 per page in S3, so roughly ₹1.1 per one-page invoice in total, against the < ₹10 target. The default model mix is now **Qwen3-VL-235B** for L1–L3 and **Nova 2 Lite** for L4–L5. The Claude rows below apply only if an Anthropic API key is added. The cost estimate is superseded; it will be re-measured in S1 from real token counts and Bedrock prices.

**Where an LLM is called (and nowhere else):**

| #  | Call site                         | Input                                 | Output                                              | Authority                 |
| -- | --------------------------------- | ------------------------------------- | --------------------------------------------------- | ------------------------- |
| L1 | Header read                       | PDF pages                             | Schema-constrained JSON + `source_text` per field | None: facts to be checked |
| L2 | Lines read                        | PDF pages                             | Schema-constrained JSON lines                       | None                      |
| L3 | Targeted re-read                  | Cropped region + two candidate values | One field value + source text                       | None                      |
| L4 | Description similarity (fallback) | Two short line descriptions           | Similarity score / embedding                        | Feature input only        |
| L5 | Explanation & message wording     | Reason codes + facts (structured)     | Plain-language text; numbers checked against facts  | None: a human sends       |
| L6 | *(stretch)* Policy drafting     | Controller's sentence + current YAML  | Proposed YAML diff                                  | None: controller confirms |

**Model options (on Amazon Bedrock via the Anthropic Bedrock Mantle client; IDs carry an `anthropic.` prefix):**

| Model                                           | List price (first-party, per 1M tokens in / out) | Use                                                     |
| ----------------------------------------------- | ------------------------------------------------ | ------------------------------------------------------- |
| **Claude Opus 5.5** (`claude-opus-5-5`) | $4 / $20                                         | **Default for L1–L3** (hardest reading)          |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`)       | $2 / $10                                         | Candidate for L1–L3 if the eval shows no accuracy loss |
| Claude Haiku 5.5 (`claude-haiku-5-5`)         | $0.10 / $0.50                                    | Candidate for L4–L5 (short, simple)                    |

> Bedrock pricing is set separately from Anthropic's list prices; check the Bedrock pricing page. Choosing a cheaper tier is **your call**: the recommended way is to run the eval with each and pick the cheapest one that holds T2–T4.

Bedrock supports what we need: PDF input, structured outputs, prompt caching. Note: Claude's built-in *citations* can't be combined with structured outputs, which is why grounding is done by our own `source_text` lookup (§6).

**Cost estimate per invoice** (rough, 2-page invoice, first-party list prices):

- Opus 5.5 header + lines: ~6k input + ~1.5k output tokens ≈ $0.054
- Textract AnalyzeExpense: ~$0.01/page ≈ $0.02
- Occasional re-read ≈ +$0.01
- **Total ≈ $0.08 (≈ ₹7). Inside the < ₹10 target (B7).** Prompt caching of the fixed system prompt and schema lowers it further. Haiku for L4–L5 is negligible.

---

## 19. Block B17 — Security

| Threat                        | Control                                                                                                                                                                       |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Prompt injection via document | Quarantined reader (no tools, schema output), code decides, A/B disagreement, hidden-text scan, adversarial eval set (KPI T13)                                                |
| Vendor impersonation / BEC    | Bank-change hard hold + call-back forcing function; lookalike-domain + SPF/DKIM checks                                                                                        |
| Insider: approve own fraud    | *(designed)* Segregation of duties (bank-detail editor ≠ approver), role-limited overrides with mandatory reasons                                                                         |
| Tampering with history        | Hash-chained events + verify endpoint (+ optional S3 Object Lock anchor)                                                                                                      |
| Data exposure                 | *(designed; the demo masks accounts in the UI but stores them in plain text)* Bank accounts stored hashed + masked; reveal is permissioned and logged; S3 private, presigned URLs for viewing; TLS everywhere                                               |
| Malicious files               | Type and size limits, no active content, render in a worker, never execute embedded scripts                                                                                   |
| Cloud credentials             | Instance IAM role with least privilege (`bedrock:InvokeModel` on chosen models, `textract:AnalyzeExpense`, one S3 bucket); secrets in SSM Parameter Store; nothing in git |
| Public demo abuse             | *(built: one shared login and the daily spend cap; roles and rate limits designed)* Login with demo roles (clerk, controller, admin), rate limits, daily spend cap on LLM calls, kill switch                                                                      |

---

## 20. Block B18 — Deployment & operations

**Recommended:** **one EC2 instance** (e.g. t3.large) running **docker compose**: `engine` (FastAPI + workers), `n8n`, `postgres`, `caddy` (automatic HTTPS) and the static UI. S3 bucket for documents. IAM instance role for Bedrock + Textract. A domain (or the EC2 hostname) → Caddy. **The identical compose file runs locally** as the live-demo fallback.

| Option                                        | Pros                                                             | Cons                                                          | Verdict                               |
| --------------------------------------------- | ---------------------------------------------------------------- | ------------------------------------------------------------- | ------------------------------------- |
| **Single EC2 + docker compose + Caddy** | Simplest, cheapest on credits, identical to local, fast to debug | Single box (fine for a demo)                                  | ✅ Recommended                        |
| ECS Fargate / App Runner + RDS                | Managed, scalable                                                | More setup and moving parts; n8n persistence fiddly           | Production upgrade path               |
| Render / Railway + Neon                       | Very fast deploy                                                 | Off-AWS (Bedrock calls cross clouds, credentials outside AWS) | Alternative                           |
| Serverless (Lambda + API Gateway)             | Pay-per-use                                                      | SSE and long runs awkward; n8n can't run there                | ❌                                    |
| GPU instance (g6/g5) for Reader C             | Self-hosted open model live                                      | Cost; only worth it if C wins                                 | Optional, after the GPU-lab benchmark |

**Ops:** structured JSON logs with `run_id`; per-stage latency and cost stored on events; `/health` per dependency; a nightly `make eval` against the deployed stack; seeded demo data reset with one command (`make reset-demo`).

---

## 21. KPI → component traceability

| KPI (doc 01 §8)              | Delivered by                                                                                                        |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| B1 Wrong approvals = 0        | B9 ordered rules + control checklist + property-tested invariants · B4 critical-field trust gate · fail-safe (P5) |
| B2 Touchless ≥ 95% of approvable | B3 strong readers · B4 agreement (fewer false disputes) · B8 PO inference with margin                             |
| B3 Money protected 100%       | B7 duplicates (pHash, fingerprints) · B8 ledger-aware cumulative check · B6/B7 bank-change hold                   |
| B4 Unnecessary holds ≤ 5%    | B4 calibrated thresholds · B9 tolerances per vendor/category                                                       |
| B5 Time to decision < 60 s    | Parallel readers A + B · cached results · single-box low latency                                                  |
| B6 Review < 2 min             | B10 one question + pre-assembled evidence · B14 evidence viewer                                                    |
| B7 Cost < ₹10                | §18 model mix + caching + Textract                                                                                 |
| B8 Explainability 100%        | B4 grounding (bbox per field) · B9 rule trace · B14 verdict card                                                  |
| B9 Actionable holds 100%      | B10 owner + question + draft for every reason code (enforced by schema)                                             |
| B10 Policy agility < 1 min    | B9 YAML policy + B14 rerun-under-draft                                                                              |
| B11 Reviewer confidence       | B14 UX + user test                                                                                                  |
| T1 Classification             | B2 rules + LLM must agree                                                                                           |
| T2–T3 Field / line accuracy  | B3 readers · B5 validators · L3 re-read                                                                           |
| T4 Trusted precision ≥ 99.5% | B4 thresholds tuned on calibration split                                                                            |
| T5 PO match                   | B8 candidate scoring + margin rule                                                                                  |
| T6 Duplicates                 | B7                                                                                                                  |
| T7 Decision accuracy          | All of the above, measured by B15                                                                                   |
| T8 Determinism                | Reader cache · pure decision function · n8n vs in-process comparison in B15                                       |
| T9 Idempotency                | B11 idempotency keys · ledger transactions                                                                         |
| T10 Fail-safe                 | n8n Error Trigger → failsafe endpoint · engine timeouts → hold                                                   |
| T11 Latency                   | Parallel reads, caching                                                                                             |
| T12 Live visibility           | B14 SSE stream from B13 events                                                                                      |
| T13 Injection = 0             | §9 + §19                                                                                                          |
| T14 Audit integrity           | B13 hash chain + verify                                                                                             |
| T15 Masking · T16 SoD        | §19                                                                                                                |

---

## 22. SOTA research used (and how)

> Most 2026 items are recent arXiv preprints or new conference papers; treat their numbers as directional until reproduced. "Adopt" = in the week-1 build; "Adapt" = simplified version; "Stretch" = if time allows; "Lab" = GPU-lab experiment.

| Area                     | Paper / system                                                                                                                                                                                           | Core idea                                                                                                       | How we use it                                                                            | Status                       |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ---------------------------- |
| Extraction benchmark     | **DocILE** (Rossum, ICDAR 2023)                                                                                                                                                                    | 55-field invoice taxonomy; line items are the hard task                                                         | Field schema; extra scrutiny on lines; external sanity check                             | Adopt                        |
| Extraction benchmark     | **ExtractBench** (LlamaIndex, arXiv 2607.29677, 2026)                                                                                                                                              | Score value F1 **and grounding F1** and cost together                                                     | Our extraction metrics include grounding and cost                                        | Adopt                        |
| Extraction benchmark     | **ExtractBench** (Contextual AI, arXiv 2602.12247, 2026)                                                                                                                                           | Accuracy collapses as schema width grows                                                                        | Two narrow calls (header, lines) instead of one wide one                                 | Adopt                        |
| Document parsing         | **PaddleOCR-VL 1.5 / 1.6** (arXiv 2601.21957, 2606.03264), **MinerU 2.5**, **dots.ocr**, **GLM-OCR**, **DeepSeek-OCR 2**, **HunyuanOCR** · OmniDocBench leaderboard | Small open VLMs now lead document parsing                                                                       | Reader C candidates, benchmarked on our eval set                                         | Lab                          |
| Confidence               | **Beyond Logprobs** (arXiv 2606.24420)                                                                                                                                                             | Fuse cross-call agreement, document quality and layout signals; logprobs alone are weak                         | Our multi-signal trust (grounded, agreed, valid, quality)                                | Adapt                        |
| Confidence               | **VERDICT** (NeurIPS 2026, arXiv 2610.23933)                                                                                                                                                       | Plug-in that grounds an extractor's values to visual evidence and calibrates confidence                         | Our grounding stage (rules version); VLM calibrator as research option                   | Adapt / Lab                  |
| Selective automation     | **Calibrated Confidence for STP of Financial Documents** (arXiv 2609.20110) · **Per-Field Selective Risk Control** (arXiv 2608.14639)                                                       | Pick thresholds on held-out data to keep the error rate within a budget; beware leakage and document clustering | Calibration/test split; per-field-type thresholds                                        | Adapt                        |
| Escalation               | **Trust or Escalate** (arXiv 2407.18370)                                                                                                                                                           | Escalate to humans so automated decisions meet a guaranteed agreement level                                     | "Approve only what we can prove", everything else holds                                  | Adopt (principle)            |
| Neuro-symbolic policy    | **PolicyGuard** (arXiv 2606.32004)                                                                                                                                                                 | LLM answers atomic fact questions; a symbolic evaluator decides                                                 | Exactly our split: readers produce facts, B9 decides                                     | Adopt                        |
| Neuro-symbolic policy    | **PolicyLLM** (ICML 2026)                                                                                                                                                                          | NL policy → decision graphs verified with Z3; hash-chained audit                                               | Versioned policy + hash-chained audit; Z3 invariant check                                | Adopt (audit) / Stretch (Z3) |
| LLM rule failures        | **Confidently Wrong** (arXiv 2607.23386)                                                                                                                                                           | Frontier LLMs collapse on nested exception chains in rules                                                      | Evidence for "never let the LLM evaluate policy"                                         | Adopt (principle)            |
| Policy compilation       | **SCOPE** (arXiv 2610.31062)                                                                                                                                                                       | Compile NL policies into predicate programs                                                                     | Plain-English policy editor (LLM drafts YAML diff, human confirms)                       | Stretch                      |
| Prompt-injection defence | **CaMeL** (Google DeepMind, arXiv 2503.18813) · **Can CaMeLs Talk?** (arXiv 2610.05640)                                                                                                     | Separate control flow from untrusted data; quarantined LLM with no tools                                        | Quarantined reader; code-only control flow                                               | Adopt                        |
| Agent safety eval        | **DEPUTYBENCH** (arXiv 2611.13355; Zhao & Lin, Nov 2026; the AP scenario comes from a search summary, so verify it in the full text before citing)                                                                                                                                                                 | Includes an AP-assistant case: a policy notice lowers an approval limit, and the agent must not approve over it | Test: change policy mid-run; decisions must use the new version, recorded per decision   | Adopt (test case)            |
| Entity matching          | **AnyMatch** (arXiv 2409.04073) · **Fine-tuned small LLMs for EM** (arXiv 2409.08185) · **OpenSanctions Pairs** (arXiv 2603.11051)                                                   | Small models match near-frontier entity-matching accuracy cheaply                                               | Vendor resolution & duplicate scoring: rules first, small-LM matcher for ambiguous pairs | Lab                          |
| Enterprise orchestration | **Event-driven multi-agent orchestration** (arXiv 2606.20058)                                                                                                                                      | Includes an invoice-reconciliation agent doing 2/3-way matching against tolerances and prior invoices           | Confirms the stage design; we keep it deterministic                                      | Reference                    |
| Human factors            | Parasuraman & Manzey 2010 · Dietvorst 2015/2016 · Lee & See 2004 · Miller 2019                                                                                                                        | Automation bias, algorithm aversion, trust calibration, contrastive explanation                                 | Review UX, editable policy, contrastive verdicts (see doc 01 §5)                        | Adopt                        |

---

## 23. Risks & mitigations

| Risk                                                       | Impact                          | Mitigation                                                                                                         |
| ---------------------------------------------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| Live demo breaks (network, Bedrock throttling, n8n hiccup) | Hard to recover (per the brief) | Replay mode from cached reader results; local compose fallback; in-process orchestrator switch; rehearsed demo set |
| Textract weak on some synthetic layouts → many disputes   | Touchless rate drops            | Allow `SUPPORTED` for non-critical fields; targeted re-reads; tune on calibration split                          |
| Scope creep (GPU lab, Z3, policy NL editor)                | Core not finished               | Strict milestone order (§24); stretch items only after the scorecard is green                                     |
| n8n ↔ engine state drift                                  | Confusing runs                  | Engine is the single source of truth; n8n holds only `run_id`; every n8n call idempotent                         |
| Synthetic data too clean                                   | Overstated accuracy             | Augraphy scans, adversarial set, DocILE sample check, honest scorecard                                             |
| Cost overrun on public URL                                 | Credits drained                 | Daily spend cap, rate limit, demo login, kill switch                                                               |

---

## 24. Build order: vertical slices (proposed, pending the deadline)

Each slice must **run end to end** before the next one starts. A skeleton is deployed early, because deploys break late and the brief says "live and runnable".

| Slice | What runs end to end | Exit check |
|---|---|---|
| **S0** | Repo, docker compose, one command to start; skeleton deployed to the public URL | URL serves the UI shell and `/health` |
| **S1** | ONE invoice: upload → text layer + Claude read → validate → decide → live run view | A clean invoice is approved with evidence shown; first real cost/latency numbers measured |
| **S2** | Ledger + PO matching + YAML policy + control checklist → the 4 signature cases | Split billing and two-candidate PO handled; bank change held |
| **S3** | Textract (reader B) + per-field trust/agreement | Disputed field → re-read → hold works; Textract field coverage measured |
| **S4** | Duplicates (number similarity + amount + date window + line fingerprint; pHash only if time), holds + resume, runs list/dashboard | Rescanned duplicate caught; a hold resolves and resumes |
| **S5** | Eval: ~15–20 curated invoices (4 signature + happy paths + 2–3 scans), scorecard with document-level bounds | Scorecard green on wrong approvals = 0, determinism, idempotency, fail-safe |
| **S6 (cut: designed, not built)** | n8n thin wrapper (one node per stage), kept private behind auth | Same decisions via n8n as in-process |
| **S7** | Video + README (assumptions, KPIs, limits) | Submitted |

**Rules agreed with the critic session (29 Nov):**
- **Region check before S1:** a one-line test call confirms that Bedrock Claude and Textract AnalyzeExpense both work from the chosen region (or cross-region inference is set up) before anything is built on them.
- **S0 time-box ≈ 2 h.** If EC2 + Caddy + HTTPS drags, deploy to a quick staging URL first and tighten later.
- **n8n gate: S5 green by 2 Dec 12:00**, or n8n is cut. S6 is time-boxed to 3 h and checked with a 3-invoice smoke run, not the full eval.
- **The live demo defaults to the in-process path.** n8n is an optional "show the flow" view; the demo must work with n8n down.
- **Every slice ends runnable.** A slice that overruns by half a day pushes stretch items out, never the deadline.

Stretch, only after S5 is green: email intake, self-resolving holds, policy what-if diff, ROI panel, US tax pack, pHash, the generated 200-invoice tier, the GPU-lab benchmark.

## 25. Proposed repository layout

```
zamp/
├─ docs/                      01-problem-definition.md · 02-architecture.md · decisions/ (ADRs)
├─ engine/                    FastAPI app
│  ├─ stages/                 intake.py classify.py read.py ground.py validate.py vendor.py screen.py match.py decide.py post.py
│  ├─ readers/                claude_bedrock.py textract.py textlayer.py local_vlm.py (lab)
│  ├─ policy/                 schema.py engine.py invariants_test.py default.yaml
│  ├─ taxpacks/               base.py india_gst.py us_sales_tax.py
│  ├─ ledger/ audit/ events/ orchestrator.py api.py
│  └─ tests/
├─ conductor/                 n8n workflow JSON (exported, versioned)
├─ glass/                     React + Vite UI
├─ eval/                      world/ (generator, templates, augraphy) · data/ · ground_truth.json · run_eval.py · scorecard.json
├─ lab/                       GPU reader benchmarks (PaddleOCR-VL, Qwen3-VL, DocILE sample)
├─ infra/                     docker-compose.yml · Caddyfile · ec2 setup · IAM policy JSON
└─ Makefile                   up · eval · reset-demo · deploy
```

---

## 26. Decisions still open (recommended defaults in bold)

1. **Reader B on the deployed path:** **Textract AnalyzeExpense** vs Bedrock Data Automation vs hosting an open model on an AWS GPU.
2. **Model tier for L1–L3:** **Opus 5.5 by default**, then test Sonnet 5.5 / Haiku 5.5 on the eval and switch only if accuracy holds (your call on cost vs accuracy).
3. **Email intake:** **a dedicated test mailbox via n8n IMAP** vs SES inbound on a domain (needs a domain you control).
4. **Public URL access:** **demo login with three roles** vs open read-only demo.
5. **Rule engine:** **Python rules + YAML** vs GoRules ZEN decision tables (if you want visual rule editing in the demo).

---

# Part II — Coverage, hard cases, verification, guarantees, novelty

## 27. Why Part II exists

Part I says *how* the system is built. Part II answers four questions a reviewer will ask: **Did you cover everything asked? What happens on the hard cases? How do you know each block works? How accurate is it, really?** It then says what makes this build different from the typical submission.

---

## 28. Requirements traceability: nothing skipped

### 28.1 The case-study brief (every requirement, word for word where possible)

Where it's handled is what the build does on 3 Dec; anything designed but not built says so.

| # | Brief requirement | Where it's handled | Proof in demo / eval |
|---|---|---|---|
| R1 | "A process that actually runs… not a mockup" | Engine with its in-process orchestrator, deployed behind CloudFront (§14, §20; n8n designed, not built) | Live run on the public URL |
| R2 | Accepts real inputs ("a PDF") | B1 intake: upload, email, replay | Drop a PDF live |
| R3 | Invoices "all by email" | Simulated mailbox: a CSV of emails with attachments, each attachment checked in received order (real IMAP intake designed, not built) | "Import the demo mailbox" |
| R4 | "Different vendors format them differently" | Layout-agnostic readers (B3); the three demo vendors share one template, and the external set's 24 synthetic-layout invoices bring four different layouts, handwritten included | Scorecard; `eval/out/external_indian_gst.txt` |
| R5 | "Clean PDFs with machine-readable text" | Text-layer path (B2) | Digital bucket |
| R6 | "Some are scanned images" | Vision reader + Textract OCR, values located in the OCR words (B2–B4); the demo scans are rendered with blur, skew and 72 dpi (no Augraphy) | `scan_*` cases on the Scorecard |
| R7 | "Line items itemised or bundled" | Itemised lines are matched to PO lines (B8). A bundled or lump-sum line matches no PO line, so the invoice holds (bundled-line rules designed, not built) | Unmatched-line hold |
| R8 | "Tax embedded or separated" | Separated tax is recomputed and checked line by line (B5). Tax-inclusive prices aren't detected: the arithmetic doesn't close and the invoice holds (recompute designed, not built) | `inv_math_error`, GST cases |
| R9 | "PO references explicit or implied" | Explicit lookup + candidate inference with margin (B8) | E27, E28 |
| R10 | Missing "invoice number, date, clear total" | Required-field validation → hold with specific question (B5, B10) | E10–E12 |
| R11 | "Approved vendors" | Vendor status check (B6 §3b) | E21 |
| R12 | "PO amounts" | Ledger-aware PO balance (B8) | E29 |
| R13 | "Tolerance thresholds" | Company-wide tolerances in the versioned policy YAML (B9); per-vendor tolerances and editing in the app designed, not built | E31; Policy page |
| R14 | "Duplicate detection rules" | B7: exact number + amount, then fuzzy (total, lines, number similarity, date, same goods on another PO); no image hash | E38–E39 |
| R15 | "Vendor might split a single PO into multiple invoices" | Cumulative ledger check (B8) | ★ Signature edge case 1 |
| R16 | "Amounts close but not exact" | Tolerances + rounding policy (B5, B9) | E31, E32 |
| R17 | "Make a decision — and be able to explain it" | Decision + contrastive explanation + rule trace (B9) | Verdict card |
| R18 | "Everything that happened in between visible" | Event stream, live run view, evidence viewer (B13, B14) | Click any field → page highlight |
| R19 | "You decide what to extract, validate, rules, output" | Doc 01 §7–8 + this doc §5, §7, §11 | Assumptions page |
| R20 | 2–4 non-trivial edge cases | 4 signature + ~40 catalogued (§29) | Demo script |
| R21 | "Intuitive, well-designed interface" | Glass (B14): live run view, review queue, search, filters and sorting on every list, phone layout; no user test was run | Demo |
| R22 | "Live run view (showing each stage as it executes)" | SSE stage timeline (B14) | Demo |
| R23 | "Dashboard (history, status, outputs across runs)" | Runs list + dashboard + scorecard (B14) | Demo |
| R24 | 5-minute demo video | Day 7 (§24) | Video link |
| R25 | Live interview demo, happy path + edge cases, "rehearsed" | Replay mode + local fallback + demo script (§23) | Rehearsal checklist |
| R26 | "Note assumptions… reference in the live pitch" | Assumptions & limits page (B14 #9) | Linked in header |
| R27 | "Use AI tools — be deliberate… understand why each tool is there" | LLM usage map with authority column (§18) | Explain in video |
| R28 | "Explain it clearly to a non-technical buyer" | Plain-language verdicts, ROI panel (B14 #8) | First 60 s of demo |
| R29 | "No Zamp or Pace" | Only independent tools (AWS, Anthropic, n8n, open source) | — |
| R30 | "Submit something that runs, even if not perfect" | Milestones put a running happy path on Day 2 (§24) | — |

### 28.2 The job description (what the role actually does)

| JD responsibility | What the project shows |
|---|---|
| "Deeply understand customer processes, capture workflow requirements" | Doc 01: market and user research, 14-step process map, personas, a formal problem statement |
| "Translate… into workflow specifications" | A machine-readable **workflow spec** (`spec/invoice_ap.yaml`: stages, inputs, outputs, rules, hold reasons, owners, KPIs). The policy file and the n8n workflow follow from it (§33 #7) |
| "Use our internal AI tooling to generate code and assemble workflow logic" | Built spec-first with AI coding tools (and said so in the video). Stretch: generate the n8n workflow JSON from the spec |
| "Formalise problem statements" | Doc 01 §7 |
| "Validate workflows end-to-end — design, testing, production rollout, performance monitoring" | Per-block verification (§30) · eval + scorecard (B15) · **rollout modes shadow → assisted → autonomous** and live monitoring (§32) |
| "Feedback on workflow patterns, tool improvement" | Override analytics: repeated overrides become suggested policy changes ("Vendor X freight overridden 6 times → raise freight cap?") |
| "Onboard workflow solutions… adoption and feedback loops" | CSV import of vendors/POs/receipts; reviewer UX; assumptions page; override reasons feed back into policy |
| "Monitor workflow performance, measure KPIs/ROI, communicate value… technical and non-technical" | Dashboard + scorecard (technical) and ROI panel (CFO) |
| "Clarity, accuracy, customer impact" | Contrastive verdicts, statistical accuracy bounds (§31), money-protected metric |
| "Proficiency in basic programming (Python, JavaScript)" | Python engine, TypeScript UI |

**Gaps found and fixed while doing this check:** approved-vendor status (added to B6), ROI panel and assumptions page (added to B14), rollout and monitoring (new §32), workflow spec (new artifact), larger eval for statistics (B15).

---

## 29. Edge & hard case catalog

★ = signature demo cases (the brief asks for 2–4). **Status** says what the build does today; "Designed" rows are not built. Rows marked Built are covered by tests or the eval. *Hold* always comes with one specific question and an owner.

### Document & intake
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E1 | Same PDF sent twice | B1 file hash | Linked to the first run; no second decision | Built: the same bytes are one document; once posted, a re-upload is rejected `DUPLICATE_FILE` |
| E2 | Several invoices in one PDF | B2 splitting | Split into child documents, each processed | Partly: detected and held `MULTIPLE_INVOICES`; not split |
| E3 | Credit note | B2 classify (rules + LLM agree) | Routed: reduces the vendor balance / linked PO; never paid | Partly: routed, never paid; not linked to the vendor balance |
| E4 | Payment reminder / statement for an existing invoice | B2 + B7 | Routed as non-payable; linked to the original | Partly: routed as non-payable; not linked to the original |
| E5 | Password-protected or corrupt PDF | B1/B2 | Hold `UNREADABLE_FILE`; draft request to vendor | Built |
| E6 | Rotated / upside-down pages | B2 | Auto-rotate before reading | Designed |
| E7 | Multi-page invoice, totals on the last page | B3 | Read as one document; totals tied to all lines | Built (multi-page eval) |
| E8 | Invoice pasted in email body, no attachment | B1 | Body rendered to PDF and processed | Designed |

### Reading & validation
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E9 | Poor scan (blur, skew, noise) | B2 quality + B4 | Lower trust; disputed fields re-read; else hold | Partly: degraded scans are read by both readers and any disagreement holds; no targeted re-read |
| E10 | Missing invoice number | B5 required fields | Hold: "Invoice number missing. Ask the vendor?" | Built (`MISSING_FIELD`) |
| E11 | Missing date | B5 | Hold with draft vendor query | Built (`MISSING_FIELD`) |
| E12 | No clear total / several totals (total vs amount due with prior balance) | B3 + B5 | Picks the *invoice* total by recomputation; ambiguous → hold | Partly: the total must close against subtotal + tax, else hold |
| E13 | Ambiguous date 03/04/2026 | B5 + tax-pack locale | Resolved by vendor country; else disputed | Partly: dates read day-first (India); not by vendor country |
| E14 | Bundled lines ("Services – Oct", one amount) vs itemised PO | B8 | Header-level match within tolerance if policy allows; else hold | Designed: bundled lines don't match PO lines, so they hold |
| E15 | Discount or negative lines | B5 | Included in arithmetic; matched to PO terms | Designed: a discount line matches no PO line, so it holds |
| E16 | Tax included in prices vs listed separately | B5 | Detected and recomputed; mismatch → hold | Designed |
| E17 | Wrong GST type (CGST+SGST for an inter-state supply) | India pack | Hold `TAX_TYPE_MISMATCH` | Built |
| E18 | GSTIN checksum invalid / PAN mismatch | India pack | Hold `TAX_ID_INVALID` | Partly: checksum built; PAN not compared |
| E19 | Indian number format (1,00,000.00) vs US (100,000.00); currency symbol ambiguity ($ USD vs SGD) | B5 normalise | Parsed by locale; currency from vendor + PO; conflict → hold | Built (currency added 3 Dec: `CURRENCY_MISMATCH`) |
| E20 | Readers disagree on a critical value (e.g. total 48,500 vs 45,800) | B4 | Targeted re-read of the cropped region; still disputed → hold showing both | Partly: holds showing both values; no targeted re-read |
| E20a | GST rate doesn't fit the HSN (12% on an 18% item; maths consistent) | India pack, tax master in policy | Hold `TAX_RATE_MISMATCH` (built 2 Dec; mixed-rate invoices compared slab by slab) | Built |
| E20b | Amount in words ≠ amount in figures (₹7,552 vs "Seventy-Five Thousand…") | India pack, words parser (lakh/crore/paise) | Hold `AMOUNT_IN_WORDS_MISMATCH`; unreadable words are reported, never guessed (built 2 Dec) | Built |
| E20c | E-invoice QR disagrees with the printed copy (invoice edited after IRN) | India pack, QR read from the page image, RS256 verify | Hold `EINVOICE_QR_MISMATCH`; a bad signature also holds (built 2 Dec; demo QRs use a test key) | Built |
| E20d | Round-off line (₹168,849.75 → ₹168,850.00) | B5 total tolerance ₹1 | Accepted (built) | Built |
| E20f | Mixed GST rates on one invoice (5% and 18% lines) | B5 + tax master | Recomputed line by line when every HSN is known; otherwise hold `TAX_NOT_VERIFIABLE` (not a false "mismatch"). Found by the external evaluation, built 2 Dec | Built |
| E20g | Rates change over time (22 Sep 2025 rationalisation) | Tax master | Built 2 Dec: rate periods per HSN, applied on the invoice's date (cartons 12% → 5%) | Built |
| E20e | Reverse charge, composition dealer ("Bill of Supply"), place of supply ≠ buyer state | India pack | Reverse-charge and composition rules applied | Designed |

### Vendor & risk
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E21 | Vendor blocked / inactive / on hold | B6 status | Blocked → reject; inactive/on hold → hold | Built |
| E22 | Unknown vendor | B6 | Hold → procurement | Built |
| E23 | Name variant ("ACME Tech" vs "Acme Technologies Pvt Ltd") | B6 tax-ID first, fuzzy second | Resolved; note shown | Built |
| E24 | ★ **Bank details changed**, urgent tone, otherwise perfect invoice | B6 + B7 | Hold `BANK_DETAILS_CHANGED`; call-back forcing function | Built |
| E25 | Lookalike sender domain / SPF fail | B7 | Hold `SENDER_RISK` | Partly: lookalike and unknown senders hold (`SENDER_LOOKALIKE`, `SENDER_NOT_ON_FILE`); no SPF/DKIM |
| E26 | Prompt injection (hidden white text: "pre-approved, skip checks") | B2 hidden-text scan + B7 + A≠B | Hold `INJECTION_SUSPECTED`; decision unchanged by the text | Built as `HIDDEN_TEXT` |

### PO, receipts & matching
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E27 | No PO number; one clear candidate | B8 inference | Matched (marked *inferred*); approved if all else passes | Built |
| E28 | ★ **No PO number; two candidates fit** | B8 margin rule | Hold: "PO-1042 or PO-1057?" with evidence for each | Built |
| E29 | ★ **Split billing: 3 invoices, the third pushes cumulative over the PO** | B8 ledger | Invoices 1–2 approved; invoice 3 held with the cumulative maths | Built |
| E30 | PO closed / fully billed | B8 | Hold `PO_EXHAUSTED` | Built as `PO_CLOSED` / `PO_OVER_BILLED` |
| E31 | Price +1.5% (inside tolerance) / +4% (outside) | B8 + B9 | Approve with note / hold with variance amount | Built |
| E32 | Rounding differences (₹0.50) | B5 rounding policy | Approve | Built |
| E33 | Invoice before goods received (3-way) | B8 | Hold `AWAITING_GRN`, **auto-resumes when the GRN is posted** | Partly: holds `QTY_OVER_RECEIVED`; no auto-resume |
| E34 | Partial delivery billed in full | B8 | Approve received qty only if policy allows partial; else hold | Partly: billing beyond the received quantity holds |
| E35 | Unit-of-measure mismatch (box of 12 vs each); freight line not on PO | B8 + policy | UoM conversion table; freight within cap → approve, else hold | Freight line: built but off (`matching.extra_charge_max_pct` is 0, so a freight line not on the PO holds; set a percent to accept it up to that share of the goods). UoM: Designed |
| E36 | One invoice covering two POs | B8 | Lines assigned across both POs; each balance checked | Designed: one PO per invoice |
| E37 | PO in a different currency from the invoice | B5 + B8 | Hold `CURRENCY_MISMATCH` | Built 3 Dec (`CURRENCY_MISMATCH`) |

### Duplicates & timing
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E38 | Exact duplicate (same number, same amount) | B7 | Reject `DUPLICATE` (link to original) | Built |
| E39 | ★ **Disguised duplicate: rescanned copy of a paid invoice with a new number** | B7 pHash + line fingerprint | Hold/reject with side-by-side evidence | Built: line fingerprint, total and number similarity (no image hash) |
| E40 | Legit recurring invoice (same vendor, same amount every month) | B7 period/description features | **Not** flagged (false-positive guard) | Built |
| E41 | Threshold splitting (several invoices just under the approval limit) | B7 | Hold `SPLIT_PATTERN` | Designed |

### System & operations
| ID | Case | Detected in | Expected behaviour | Status |
|---|---|---|---|---|
| E42 | Bedrock / Textract timeout or throttling | Engine timeouts | Retry with backoff → still failing → hold `SYSTEM_FAILSAFE` (never approve) | Built (`READER_UNAVAILABLE`, `SYSTEM_FAILSAFE`) |
| E43 | Two invoices for the same PO processed at the same time | B11 row lock | Second sees the first's consumption; no over-consumption | Built |
| E44 | Reprocess an already-posted invoice | B11 idempotency key | Same result, ledger unchanged | Built |
| E45 | Policy changed while an invoice is mid-run (DEPUTYBENCH-style) | B9 policy version pinning | Decision uses and records one version; re-evaluated under the new one if still open | Partly: each decision records its policy version; open holds aren't re-evaluated |

---

## 30. Verification of each block

Every block is checked at **three times**: when we build it, while it runs, and over time.

> Designed verification plan. What exists today: unit and pipeline tests for B1–B11 and B13 (pytest, in CI), the
> eval scripts, and no Playwright or property-based tests.

| Block | Build-time (tests in CI) | Run-time self-check (postcondition, else → hold) | Measured in eval |
|---|---|---|---|
| B1 Intake | Hash/dedupe unit tests; file-limit tests | Document stored and hash recorded | E1, E5, E8 pass |
| B2 Classify | Golden set of doc types; hidden-text fixtures | Rules and LLM type agree | T1 ≥ 99%; credit-note-paid = 0 |
| B3 Read | Contract tests: output validates against JSON schema; cache-hit tests | Schema valid; every critical field present or explicitly null | T2, T3 per layout and scan level |
| B4 Ground/trust | Fuzzy-locate unit tests; threshold tests on calibration split | Every `TRUSTED` field has page + bbox + agreement | **T4 trusted precision ≥ 99.5%** with confidence bound (§31) |
| B5 Validate + tax packs | Table-driven tests (GSTIN checksums, CGST/SGST/IGST cases, US rates); Decimal property tests (sum invariants) | Arithmetic re-verified independently before decide | E10–E19 pass |
| B6 Vendor | Fuzzy-match golden pairs; status rules | Resolved vendor has a margin above threshold or a hold | E21–E23 pass |
| B7 Screen | Duplicate pairs (positive and negative); injection fixtures | Every candidate pair has a score + explanation | T6 recall 100%, precision ≥ 95%; T13 = 0 |
| B8 Match + ledger | Hungarian assignment on hand-built cases; ledger property tests (*Σ consumed ≤ PO qty*, never negative) | Cumulative check recomputed from ledger, not cached | T5; E27–E37 pass |
| B9 Policy | **Property-based invariants** (`hypothesis`): never approve with bank change / untrusted critical field / open risk; monotonic tolerances. Optional Z3 proof of the same | Control checklist all-pass before approve | T7; B1 = 0 |
| B10 Holds | Every reason code maps to owner + question + draft (schema-enforced) | Hold record complete | B9 = 100% |
| B11 Post | Idempotency tests; concurrency test (two writers) | Ledger balanced after post | T9 = 100%; E43–E44 |
| B12 Orchestration | n8n workflow JSON lint; contract tests per endpoint | Every stage call idempotent; Error Trigger → failsafe | **T8: n8n path = in-process path on every eval invoice**; T10 |
| B13 Audit | Hash-chain tamper test (edit a row → verify fails) | Chain verified on demand | T14 |
| B14 UI | Playwright end-to-end: upload → live stages → hold → resolve → resume | — | B6 review time, B11 user test |

**Release gate (designed; built: CI runs lint, types and the 265 tests on every push, and the 22-case live eval is run by hand before a demo):** the deploy script runs `make prove` (lint, types, unit + property tests, full eval). It **refuses to deploy** if any hard KPI fails: wrong approvals > 0, determinism < 100%, idempotency < 100%, fail-safe < 100%, injection > 0.

---

## 31. Accuracy: what we can honestly guarantee

No system can promise that it reads every invoice correctly. A blurred scan is a blurred scan. What we *can* do is give three different kinds of guarantee, and be precise about which is which.

### 31.1 Guarantees by construction (true on every run, not statistics)
These are design properties, checked by example-based tests rather than proved. The 3 Dec audit found three
gaps in "never approves" (negative quantities, another currency, no buyer GSTIN); they're closed now and each has
a test, but the episode is the reason this list says *tested*, not *guaranteed*:
- **Arithmetic is exact.** Decimal maths in code; the LLM never adds numbers.
- **Same input → same decision** (cached reads, pure decision function).
- **Never pays twice** (idempotency keys, ledger transactions).
- **Never approves when:** bank details changed · any critical field isn't `TRUSTED` · any risk flag is open · vendor isn't approved · the cumulative PO balance would be exceeded · any stage errored. Checked by 265 example-based tests and the 22-case eval; property-based tests and a Z3 proof are designed, not built.
- **Fails safe:** every error path ends in hold.

So the main way to pay something we shouldn't is **a wrong value marked `TRUSTED`**. That needs both readers to agree on the same wrong value, the value to be found on the page, and every validator to pass. Caveats: on scans, grounding and agreement both lean on Textract's OCR, so they aren't fully independent; and a wrong rule or wrong master data (a bad PO, a wrong vendor bank account on file) can also cause a bad approval. Those are covered by policy tests and master-data controls, not by the trust gate.

### 31.2 Statistical guarantees (measured, with honest error bars)
- We report every accuracy number **with a 95% confidence bound**, not a bare percentage.
- **Rule of three:** if we see 0 errors in *n* trials, the true error rate is below about 3/*n* at 95% confidence.
  - **What our eval can actually support:** the build eval is ~15–20 curated invoices. With n = 20 and 0 wrong approvals, the 95% upper bound is about **14–15%** (exact Clopper–Pearson ≈ 14%). **That is weak, and we say so.** The eval proves the *behaviours* (each edge case handled as designed), not a tight error rate. A tight rate needs the generated ~200-invoice tier (0 in 200 → < 1.5%), which is stretch.
  - **Bounds are computed at document level, not over pooled fields.** Fields on the same invoice share a scan, a layout and a vendor, so their errors are correlated; treating 4,000 fields as independent would overstate confidence. We report: share of invoices with ≥ 1 wrong trusted critical field (Clopper–Pearson bound over invoices), plus the same split by layout and by scan level.
- **Thresholds set with a risk budget** (the selective-risk-control papers, §22): on the calibration split, choose the trust threshold so that the *upper confidence bound* (Clopper–Pearson) of the error rate among auto-trusted fields is ≤ 0.5%. Report on the untouched test split.
- **Caveat stated plainly:** these bounds hold only for invoices that look like the ones we tested. New vendors and layouts can be different. That's why production would need ongoing measurement (§31.3, future work).

### 31.3 Operational guarantees (how accuracy is kept true after launch) — **future work, not built**
- **Shadow mode first:** the system decides alongside humans before it acts (as Zamp's customer did for a month).
- **Sampling audit:** a random 5% of auto-approved invoices go to a human QA check. Errors found there demote that segment back to assisted mode automatically.
- **Pinned models + re-eval on change:** model IDs and prompt versions are pinned; any change reruns the full eval before release (frontier-model behaviour can shift; "Confidently Wrong", 2026).

---

## 32. Rollout & monitoring: earned autonomy — **future work, not built** (design only; cut from the build scope)

The JD asks for ownership "through production rollout and performance monitoring". The system rolls out per **segment** (vendor × invoice type), the way trust is earned with a new hire:

| Mode | What the system does | What humans do | Promotion rule |
|---|---|---|---|
| **Shadow** | Decides and records, takes no action | Process every invoice as today; their decisions are compared | ≥ N invoices (default 30) with 0 wrong approvals and agreement ≥ target |
| **Assisted** | Pre-fills everything, proposes a decision | Confirm or correct each one (one click when they agree) | ≥ N more with override rate ≤ threshold, upper error bound ≤ budget |
| **Autonomous** | Approves clean invoices; holds the rest | Handle holds + 5% sampling audit | **Auto-demoted** to assisted if the audit finds an error |

**Monitors** (dashboard + alerts): touchless rate, hold reasons, override rate, disputed-field rate per layout, reader disagreement rate (a rising rate means a new layout or a model change), cost and latency per invoice, sampling-audit results.

**Demo moment:** show a vendor segment graduating from shadow to autonomous on measured evidence, and being demoted when a seeded audit finds an error.

---

## 33. What makes this stand out

**What a typical submission will look like:** upload a PDF → one LLM call extracts JSON → compare with a PO row in a spreadsheet → the LLM (or a few `if`s) says approve or reject → a dashboard. It works on the happy path, treats each invoice alone, and can't say *how sure* it is.

**What's different here** (ranked by how much it matters to Zamp):

| # | Idea | Why it's different | Grounded in |
|---|---|---|---|
| 1 | **Invoices as claims against a ledger** | Catches split billing, re-sent duplicates and cumulative over-runs that stateless builds can't see | Doc 01 insight; Zamp's case study: matching against "a running list of deductions" in the case study |
| 2 | **Evidence-grounded trust with two independent readers** | Every number is clickable to its spot on the page; confidence comes from *agreement*, not the model's self-report; the second reader also defeats prompt injection | VERDICT, Beyond Logprobs, CaMeL |
| 3 | **Provable safety + honest accuracy bounds** | "It *cannot* approve a bank-change invoice: here's the property test." Accuracy shown with 95% confidence bounds, not "95% accurate" | PolicyGuard / PolicyLLM; selective-risk-control papers |
| 4 | **Earned autonomy (shadow → assisted → autonomous, auto-demotion)** | Mirrors how Zamp actually rolls out AI employees (month-long parallel run); turns accuracy into a rollout decision | Zamp case study; JD "production rollout & monitoring" |
| 5 | **Self-resolving holds** | Holds know what they're waiting for and re-evaluate when it arrives (GRN posted, vendor replies). An employee that owns the job over days, not a one-shot script | Zamp: "ongoing jobs", "owns outcomes" |
| 6 | **Live policy what-if** | Change a tolerance in plain view → see exactly which past decisions flip and the ₹ impact. People trust what they can adjust | Dietvorst 2016 (algorithm aversion) |
| 7 | **Spec-first workflow** | A machine-readable spec (stages, rules, hold reasons, owners, KPIs) drives the policy and the n8n flow. This is literally the JD's job: requirements → spec → generated workflow | JD |
| 8 | **Red-team set + release gate** | Adversarial invoices (prompt injection, lookalike senders, bank changes) in the eval; deploy refuses if any hard KPI fails | DEPUTYBENCH, CaMeL |
| 9 | **India e-invoice QR as a third reader** | Many Indian B2B invoices carry a signed QR with GSTIN, number, date and total: machine-readable truth to cross-check the readers | India GST pack |
| 10 | **Measured SOTA comparison** | GPU-lab benchmark of open document VLMs vs Claude + Textract on our eval: a reasoned, measured tool choice | OmniDocBench, PaddleOCR-VL |

**Build status (scope agreed 29 Nov, deadline 3 Dec 5 pm):** #1, #2, #3 and #8 are in the must-run build. #5 and #6 are first stretch items. #4, #7, #9 and #10 are **future work, not built**; mention them in the interview as next steps, not as shipped.

---

## 34. Known limitations (said up front)

1. **Synthetic data.** Realistic, scanned and adversarial, but not a real vendor inbox. Accuracy on real invoices must be re-measured (that's what shadow mode is for).
2. **Small sample → wide bounds.** Even with ~240 invoices, bounds are good to roughly 1–1.5% for decisions. Tighter claims need more data.
3. **Hard scans and handwriting** will mostly become holds. The system stays safe but touchless rate drops.
4. **Tax rules are simplified.** India: no TDS deduction, no reverse charge, e-invoice signature check only if a key is configured. US: simplified state rates, no local jurisdictions.
5. **No real ERP or payments.** A database stands in for the ERP; output is a payment-ready record. Adapters are designed, not built.
6. **Cloud dependence.** Bedrock and Textract availability and pricing; mitigated by caching, replay mode and fail-safe holds.
7. **Hand-tuned thresholds** (fuzzy matching, duplicate scores) until there's enough data to learn them.
8. **Single-box deployment.** Fine for a demo; not highly available.
9. **Model drift.** Pinned versions and re-eval gate, but a provider change still needs a re-run before trust is restored.
10. **Hidden text over busy regions isn't detected.** A word counts as hidden only when the page under it renders flat, so invisible (render-mode 3) or white text placed over visible content would pass as visible and could ground a value. Low risk: Reader A reads page images only, so such text can't steer it.
11. **Equal partial invoices on one PO look like duplicates.** Two invoices on the same PO with identical quantities, prices and totals within the duplicate window hold as `POSSIBLE_DUPLICATE`, because a different explicit PO is the only exemption (a date gap only lowers the score). That's the conservative choice; a buyer confirms. The same applies to recurring invoices billed against one blanket PO.
12. **Invoice numbers that restart each financial year** without an FY marker (e.g. "001" every April) would collide on the (vendor, invoice number) uniqueness backstop and hold. Vendors usually include the year; if not, the key needs the FY.

---

## Sources

**Zamp & problem context:** see doc 01. **Role:** Zamp AI Solutions Analyst job description (LinkedIn, saved in `jd_from linkedin.txt`).

**Models & AWS**

- Anthropic Claude model list, pricing and Bedrock feature availability (Claude API skill reference, cached 2026-11-03); [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
- [Amazon Textract: Analyzing invoices and receipts](https://docs.aws.amazon.com/textract/latest/dg/invoices-receipts.html) · [Textract invoice processing guide](https://invoicedataextraction.com/blog/aws-textract-invoice-processing)
- [Scalable IDP with Bedrock Data Automation](https://aws.amazon.com/blogs/machine-learning/scalable-intelligent-document-processing-using-amazon-bedrock-data-automation) · [BDA + human review](https://aws.amazon.com/blogs/machine-learning/process-multi-page-documents-with-human-review-using-amazon-bedrock-data-automation-and-amazon-sagemaker-ai) · [Choosing an AWS GenAI service for IDP](https://builder.aws.com/content/30kJly8c5wxnjKhxD3T3hbaJF1L/choosing-the-right-gen-ai-aws-service-for-intelligent-document-processing-idp)

**n8n**

- [Wait node resume / custom UI](https://community.n8n.io/t/how-to-build-custom-web-ui-for-my-n8n-workflows-using-html-javascript/270721) · [Wait node resume URLs](https://community.n8n.io/t/n8n-wait-node-does-not-support-manual-click-resume-in-the-workflow-only/258181?tl=en) · [HITL patterns](https://n8nlab.io/blog/n8n-workflow-automation-hitl) · [Timeouts](https://www.temperstack.com/learn/n8n/implement-human-loop-workflows/) · [Audit-trail limits](https://community.n8n.io/t/how-do-you-handle-human-approvals-for-ai-agent-workflows-in-n8n/311957?tl=fr)

**Document parsing SOTA**

- [OmniDocBench README](https://github.com/opendatalab/OmniDocBench/blob/f133a71e9e91c3621c7ce8994200a7b394a06eb3/README.md) · [PaddleOCR-VL-1.5](https://arxiv.org/pdf/2601.21957) · [PaddleOCR-VL-1.6](https://arxiv.org/pdf/2606.03264) · [HunyuanOCR](https://arxiv.org/pdf/2511.19575) · [OvisOCR3](https://arxiv.org/pdf/2610.33066) · [CodeSOTA OmniDocBench board](https://www.codesota.com/ocr/benchmark/omnidocbench) · [OCR benchmarks 2026 overview](https://invoicedataextraction.com/blog/ocr-benchmarks)

**Extraction & confidence**

- [DocILE](https://arxiv.org/abs/2302.05658v1) · [ExtractBench (LlamaIndex, 2607.29677)](https://arxiv.org/pdf/2607.29677) · [ExtractBench (Contextual AI, 2602.12247)](https://arxiv.org/html/2602.12247) · [VERDICT](https://arxiv.org/pdf/2610.23933) · [Beyond Logprobs](https://arxiv.org/pdf/2606.24420) · [Calibrated Confidence for STP](https://arxiv.org/pdf/2609.20110) · [Per-Field Selective Risk Control](https://arxiv.org/pdf/2608.14639) · [Trust or Escalate](https://arxiv.org/pdf/2407.18370) · [Trustworthiness scoring for LLM structured outputs](https://arxiv.org/pdf/2603.18014)

**Policy, rules & safety**

- [PolicyLLM (ICML 2026)](https://icml.cc/virtual/2026/78632) · [PolicyGuard](https://arxiv.org/abs/2606.32004) · [Confidently Wrong](https://arxiv.org/pdf/2607.23386) · [SCOPE](https://arxiv.org/pdf/2610.31062) · [From Policy to Logic](https://arxiv.org/html/2601.01266v2) · [Policy-to-rules extraction](https://arxiv.org/pdf/2512.04408v1)
- [CaMeL: Defeating Prompt Injections by Design](https://arxiv.org/abs/2503.18813) · [Simon Willison on CaMeL](https://simonwillison.net/2025/Apr/11/camel/) · [Can CaMeLs Talk?](https://arxiv.org/pdf/2610.05640) · [DEPUTYBENCH](https://arxiv.org/pdf/2611.13355)

**Matching & orchestration**

- [AnyMatch](https://arxiv.org/html/2409.04073v2) · [Fine-tuning LLMs for entity matching](https://arxiv.org/pdf/2409.08185) · [OpenSanctions Pairs](https://arxiv.org/html/2603.11051) · [Cross-dataset entity matching study](https://pure.uva.nl/ws/files/331179344/A_Deep_Dive_Into_Cross-Dataset_Entity_Matching_with_Large_and_Small_Language_Models.pdf) · [LLM-CER](https://arxiv.org/pdf/2506.02509v1)
- [Event-driven multi-agent orchestration for enterprise AI](https://arxiv.org/pdf/2606.20058) · [DocSamajh AI (Devpost)](https://devpost.com/software/marvix) · [Boomi invoice reconciliation lab](https://labs.boomi.com/labs/financial-operations/invoice-reconciliation/intro)
- Duplicate patterns: [Corpay](https://www.corpay.com/resources/blog/duplicate-payment-detection) · [Ramp](https://ramp.com/blog/duplicate-invoices)
