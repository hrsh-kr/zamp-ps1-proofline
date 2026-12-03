# Demo script — 5-minute video and live interview

> Rehearse from the **same network** you'll present on. A clean connection (e.g. phone hotspot)
> is required: TLS-inspecting office/campus firewalls break the public URL and the Bedrock calls.
> Fallback: the local stack (`make up`, http://localhost:8090) with every demo invoice pre-read.

## Before you start (5 minutes)

1. **Reset so the Dashboard shows exactly the 22 demo runs and the ledger is clean.** Run from the repo
   root on a clean network (`C=https://d3ny6p7ry6rxiu.cloudfront.net`, login in `infra/deploy/.secrets`,
   admin token in `infra/deploy/.env.prod`):
   ```bash
   export PROOFLINE_ADMIN_TOKEN='…'   # stands in for sign-in for scripts
   curl -H "X-Admin-Token: $PROOFLINE_ADMIN_TOKEN" -X POST "$C/api/admin/reset-demo?keep_runs=false"
   python3 eval/live_run.py "$C"     # the 22 demo invoices once (cached reads, ~1 min)
   curl -H "X-Admin-Token: $PROOFLINE_ADMIN_TOKEN" -X POST "$C/api/admin/reset-demo?keep_runs=true"
   ```
   - The full reset (`keep_runs=false`) clears run history, so outside files and old fresh copies leave
     the Dashboard. Reader results stay cached, so the re-run costs nothing.
   - The last reset (`keep_runs=true`) clears the ledger (otherwise the demo invoices hold as duplicates
     of the eval's approvals) but keeps the 22 runs for the Scorecard and Dashboard.
   - Locally: **PO ledger → Reset demo data**, then `python3 eval/live_run.py`.
   - Outside files (`eval/data/outside/`) stay out unless an interviewer asks; then they're live demos.
   - Rehearsing the PO choice changes the Dashboard (sig2 shows as approved) while the Scorecard stays 22/22,
     because reviewer-resolved runs aren't scored. Run this reset again before recording.
2. **Make fresh copies** for the two live moments, so they are real reads and the stage timeline
   visibly runs (8–20 s):
   `python3 eval/fresh_copy.py inv_clean_intra.pdf sig3_bank_change.pdf` → upload from `eval/data/fresh/`.
   Everything else uploads from `eval/data/invoices/` as **cached replays** (under a second, labelled
   "Replay: cached read"). A fresh read normally takes 8–20 s; the reader's own limit is 150 s, so if one stalls past ~30 s on stage,
   upload the cached copy and say so rather than waiting.
3. Open https://d3ny6p7ry6rxiu.cloudfront.net from a **clean network** and log in (password in
   `infra/deploy/.secrets`).

## Mailbox segment (simulated email intake)

The mailbox reuses the demo PDFs and its approvals post to the ledger, so it is **its own segment**:

1. **Full reset before it:** `python3 eval/mailbox_run.py "$C" --reset` (or reset with `keep_runs=false` and
   import `eval/data/mailbox/inbox.csv` plus `eval/data/mailbox/attachments/*` from the **Mailbox** page).
2. Show the Mailbox page: 11 emails, 13 attachments, its own counts. Best moments:
   - `m04`: a lookalike domain (`sharma-steel.co.in`) plus "new bank account" in the email body → Treasury call-back.
   - `m02`/`m03`: two people at Kaveri send invoices; both are known senders, and the split is still caught.
   - `m07`: Sharma's real mailbox sends Deccan's invoice → held: the email didn't come from this vendor.
   - `m10`: two invoices in one PDF → held, nothing posted.
   - Say: "simulated mailbox: a CSV standing in for the mail connector; the sender can only add risk".
3. **Full reset after it**, then the "Before you start" sequence again, before the main demo or recording.

For the 5-minute video, keep the main demo as is; add ~30 s of the Mailbox page only if the total stays under
5:00. Otherwise keep the mailbox for the live interview.

## The 5-minute video

| Time | Show | Say |
|---|---|---|
| 0:00–0:25 | Invoices page | "AP teams check every invoice by hand against POs in spreadsheets. The costly failures hide across invoices: changed bank details, split billing, re-sent duplicates. Proofline treats an invoice as a **claim against the company's ledger**, not a document to read." |
| 0:25–1:15 | **fresh** `inv_clean_intra.pdf` → run page (talk over the live timeline) | "Two independent readers, Qwen3-VL on Bedrock and Amazon Textract, read it in parallel. Every value is found on the page (hover the total and it lights up), and the readers must agree. Code does the maths and the rules; the models never decide. GST, vendor master, duplicates, then the PO ledger: ordered, received, already billed. **Approved**, posted exactly once." |
| 1:15–1:55 | **fresh** `sig3_bank_change.pdf` | "A perfect invoice, matching the PO, but paying into an unverified account and announcing 'new bank details', the classic payment-fraud pattern. Held for a **call-back on the number already on file**." |
| 1:55–2:45 | `sig1_split_a`, `_b`, `_c` → PO ledger | "Split billing: each invoice looks fine on its own. 40 and 35 are approved, so 75 of 100 are billed. The third bills 30 more, **105 of 100**: held. A stateless checker can't see this." |
| 2:45–3:15 | `sig4_rescan_duplicate.pdf` | "A paid invoice re-sent as a scan with a new number: **held as a possible duplicate**, side by side with the original." |
| 3:15–3:35 | `sig2_two_pos.pdf` → choose PO-1090 | "No PO number and several open POs fit. It doesn't guess: '**Which PO is this for?**' The buyer answers right here, with a name and a reason; every check runs again and only then does it post. The answer is in the audit log and on the verdict." |
| 3:35–3:50 | PO ledger (PO-1080 at 75 of 100: the held third invoice never posted) | "Three choices on purpose: scans are approved only when both readers agree, a bank change is always a call-back, and anything uncertain holds, never approves." |
| 3:50–4:10 | **Dashboard** | "Across every run: how many were approved and held, why invoices hold, ranked so the biggest cause is the first thing to fix, and the recent runs. Each hold is one person's question, not a pile of exceptions." |
| 4:10–4:40 | Scorecard | "All 22 demo invoices on the server: 22 of 22 as expected, zero wrong approvals, 288 of 288 fields, about 1.3 cents a read; the read time is on screen (13 seconds was the median in the all-fresh run). It's a smoke test on invoices I made: zero in 22 still allows up to about 13%. On 56 invoices from someone else's Indian GST dataset, both readers got every total right on the 24 layout invoices; it also raised tax warnings on some correct ones, which the README explains." |
| 4:40–5:00 | Back to the `sig3` verdict card | "How it's built: a Python engine runs eleven stages, two AI readers only read, and plain rules in code decide, so every decision can be replayed and explained. The dangerous invoice, the perfect-looking one paying a new account, is the one it stops. Thanks." |

Keep the video to five screens: Invoices, the run page, the PO ledger, the Dashboard (the brief asks for one)
and the Scorecard. Mailbox, Review and Policy are for the live interview, when someone asks.

## Live interview order (happy path → 4 edge cases → depth)

1. **Happy path:** `inv_clean_intra.pdf`. Walk the live stage timeline, evidence highlighting,
   both readers, the verdict card and the trust basis.
2. **Bank change:** `sig3_bank_change.pdf`. Two findings, a forcing question to Treasury.
3. **Split billing:** `sig1_split_a/b/c` in order, then the PO ledger page.
4. **Rescanned duplicate:** `sig4_rescan_duplicate.pdf`. Side-by-side with the paid original.
5. **Two candidate POs:** `sig2_two_pos.pdf`. "Which PO is this for?" with the candidate POs and their open value.
   Choose one with a name and reason: a new run re-checks everything with that PO and shows "PO chosen by a reviewer".
5b. **If they upload their own invoice:** unknown vendors, other tax layouts, photos (JPG/PNG), corrupt or
   password-protected files and very long PDFs all end in a specific hold with a question, never an error
   page (tested: `eval/data/outside/`, results in `eval/out/outside_run_ec2.txt`).
5c. **Indian GST depth (strong for this audience):** `gst_rate_wrong` (12% on an 18% HSN: the maths is
   consistent, only the tax master catches it), `gst_words_mismatch` (₹7,552 in figures, ₹75,520 in words),
   `gst_einvoice_tampered` (the signed e-invoice QR says ₹11,443.20, the copy says ₹14,443.20; say aloud that
   the demo QRs are signed with a local test key, not by the IRP, and production verifies the IRP's key), then
   `gst_einvoice_ok` (all three agree: approved). All four are in **Try a sample**.
6. **If asked for more:** `inv_math_error.pdf` (the maths in the explanation), `inv_wrong_tax_type.pdf`
   (IGST vs CGST+SGST from GSTIN state codes), `scan_heavy_blur.pdf` (a scan approved only because
   both readers agree), `inv_repeat_purchase.pdf` (*not* a duplicate: a different PO).
7. **Review** (the exception queue, by owner) → **Policy page** (versioned rules) → **Scorecard** → **Dashboard**.

## Choices to say out loud (judgment, not accidents)

- **Models read, code decides.** Frontier models fail on nested exception rules; decisions must be
  repeatable and auditable. Same facts + same policy → same decision, recorded with its policy version.
- **Fail closed.** Any error, timeout, missing check or reader disagreement → hold, never approve.
  A run interrupted by a restart is held at startup. Posting re-reads the PO balance under a lock
  (tested with two invoices racing on Postgres: one posted, one held).
- **Conservative on purpose:** two equal partial invoices on one PO look like a duplicate, so they
  hold and a buyer confirms. Only a different explicit PO exempts a look-alike invoice; a time gap
  just lowers the score, because real duplicates do come back weeks later.
- **Rejects only on trusted values:** an outright reject (duplicate, blocked vendor) needs values
  found on the page; otherwise it's a hold.
- **Honest numbers:** smoke test, ≈13% bound at n=22, list prices not billing data. On scans,
  "found on the page" and "readers agree" both lean on Textract, so they aren't independent there.
- **Claude wasn't available** on Bedrock for this AWS account (Marketplace agreement), so Qwen3-VL
  is Reader A behind an adapter. Nova Pro was tested and invented three whole invoices from one image,
  which is exactly why grounding exists.

## If something goes wrong

| Problem | Do this |
|---|---|
| A fresh read is slow (> 30 s) or a reader times out | Say "the reader is slow; it fails closed, so it holds". Then upload the **cached** copy from `eval/data/invoices/` (a replay, under a second, labelled). |
| Bedrock or Textract errors (READER_UNAVAILABLE) | Same: show that it held with a clear reason, then use cached copies. Nothing approves on an error. |
| The CloudFront URL doesn't load | Switch to the phone hotspot first (office/campus firewalls break it). Still down: run locally, `make up` → http://localhost:8090, then `python3 eval/live_run.py` (cached). Check the Mac's AWS credentials haven't expired (`aws sts get-caller-identity`) if fresh reads fail locally. |
| Numbers look odd (Dashboard ≠ 18, invoices hold as duplicates) | Earlier runs are still in the ledger: rerun the "Before you start" reset sequence (2 minutes). |
| You chose a PO or ran the mailbox during rehearsal | Same reset sequence before recording. |
| The sign-in page rejects the password | It's in `infra/deploy/.secrets`; if it was rotated, the new one is there too. A wrong attempt waits a second before answering; there's no lockout. |

## Likely questions

| Question | Answer |
|---|---|
| Why not let the LLM decide? | Non-determinism and unauditable reasoning; documented failures on nested rules. The LLM's job is reading, checked twice. |
| What if Textract is down? | Digital PDFs fall back to the PDF text layer, marked on the run. Scans hold. |
| How would this go to production? | Shadow mode against the AP team for a month, a sampling audit of approvals, per-vendor autonomy earned on measured accuracy (doc 02 §32), an ERP adapter in place of the seeded tables. |
| How accurate is it really? | Unknown on real invoices; this is a smoke test. The design makes the dangerous error (paying wrongly) need both readers to agree on the same wrong value that's also printed on the page and passes every check. |
| What happens after a hold? | It lands on the **Review** page, grouped by who must answer (Treasury, Buyer, AP clerk, Vendor) with the one question. "Which PO?" is answered in the app: the reviewer picks one of the listed POs with a name and reason, every check runs again, and the answer goes into the hash-chained audit log. Bank changes, duplicates and over-billing are deliberately *not* overridable in the app yet: recording a call-back (who, when, which number on file) is the next step. A hold never posts anything. |
| What would you build next? | In order: shadow mode on real invoices (the only way to measure accuracy), a real mail connector with SPF/DKIM, an ERP adapter in place of the seeded tables, SSO roles with segregation of duties, bundle splitting, self-resolving holds (re-check when a goods receipt arrives), the policy what-if, e-invoice QR as a third reader. |
| Why Qwen3-VL and Textract, not Claude? | Claude wasn't available on this AWS account's Bedrock (Marketplace agreement), so Qwen3-VL is Reader A behind an adapter; swapping it is one module. Textract is Reader B because it reads differently (OCR + expense model), which is what makes agreement meaningful. Nova Pro was tried and invented whole invoices. |
| Why does code decide, not the model? | Same facts + same policy → same decision, recorded with the policy version, so it's auditable and testable (265 tests). Models are good readers and unreliable rule-followers on nested exceptions; here they only read, twice, and every value must be found on the page. |
| What's the worst bug you found? | On the last night a strict review found three ways a bad invoice was approved: a negative quantity (which also freed PO balance, so the same goods could be billed twice), a USD invoice against a rupee PO, and an invoice with no buyer GSTIN. All three now hold, each with a test. The root cause: my test invoices and my tests came from the same generator, so it never produced those cases. So I added a sweep that takes an approved invoice and breaks one thing at a time (70 faults); it found a fourth: an invoice whose lines couldn't be read was approved and posted without using any PO balance. It now holds. Next: property-based tests that generate the odd cases on purpose. |
| What does "up to about 13%" mean? | With 0 wrong approvals in 22 cases, the 95% upper bound on the true wrong-approval rate is 1 − 0.05^(1/22) ≈ 13%. Small samples can't prove low error rates; that's why the next step is shadow mode on real invoices. |
| How does it scale? | Stateless API on Postgres; reads are cached by file hash, prompt version and model, so re-runs cost nothing; posting re-reads the PO balance under per-PO advisory locks with a unique (vendor, invoice number) backstop (tested with two invoices racing: one posts, one holds); the event log is hash-chained with a single writer. Throughput is bound by the readers (~10 s, parallel per invoice), so more workers scale it linearly; a daily spend cap holds instead of overspending. |
| How do invoices arrive by email? | A simulated mailbox: a CSV standing in for the mail connector, with sender, time, subject, body and attachments. Each attachment is checked in received order. The sender must belong to the vendor the document resolves to; lookalike domains and unknown senders hold. It's risk-only: the email can never approve, and it never reaches a model (a prompt-injection vector). Real IMAP/SES intake is designed (doc 02 §B1). |
| What's Indian-specific here? | GSTIN checksum and state code; CGST+SGST vs IGST from the two states; the GST rate per HSN from the buyer's tax master; amount in words with lakh/crore; the e-invoice QR (the IRP's signed JWT) as a third source (demo QRs signed with a test key); ₹1 round-off; Indian digit grouping. Designed, not built: reverse charge, composition dealers' Bill of Supply, place of supply. |
| How do you know it works beyond your own invoices? | 56 invoices from another project's public Indian GST set (CC BY 4.0): 4 layouts incl. handwritten bill books, clean/scan/phone photo, Hindi and Kannada, and 24 prompt-injection attacks. Both readers read every total right on the 24 layout invoices. Honest caveats: none could be approved anyway (unknown vendors, billed to someone else), so it doesn't test approval safety; injection was scored on the 12 attacks aimed at a value we score (all 12 read correctly); and it raised tax findings on correct invoices: 24 of 56 at first, traced to reading the tax lines; after fixing the rules it amplified them through, 11 of 56, with 32 more held as 'can't verify' (mixed rates on HSNs our tax master doesn't cover). I used this set to find and fix those, so the after-number isn't independent evidence. Results in `eval/out/external_indian_gst.txt`. |
| Why did correct invoices get tax flags? | The tax lines were misread, not the totals: the reader put 18% on a CGST row instead of 9%, misaligned per-rate rows, or misread a GSTIN character (0/O). I fixed the rules that amplified this (a combined rate on a half row is read as half, mixed rows take the mixed-rate path, an unreadable buyer GSTIN no longer defaults to our state): 24 of 56 → 11 of 56. The rest are misaligned rows; they hold, never approve. Next step: read per-line rates and locate the tax rate on the page. |
| Why not n8n? | Cut for time on purpose: the hours went into correctness, the ledger and evaluation. The engine runs one function per stage, so an n8n wrapper is a thin layer (designed, doc 02 §14). |

## After the interview

Rotate the shared demo login, since it was sent to reviewers: `infra/deploy/rotate-password.sh`.
It generates a new password, stores it in `infra/deploy/.secrets` (never printed), puts its bcrypt
hash in the server Caddyfile and redeploys. The old password stops working.
