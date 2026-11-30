# Proofline

Evidence-first invoice decisions for accounts payable. An AI clerk reads any vendor invoice
(digital or scanned), checks it against the PO ledger, goods receipts, vendor master and payment
history, and decides **approve / hold / reject**. Every number can be traced to the page, and
every hold comes with one specific question for the right person.

Built for the Zamp AI Solutions Analyst case study (PS-1). Design docs:
- [docs/01-problem-definition.md](docs/01-problem-definition.md): research, process map, KPIs
- [docs/02-architecture.md](docs/02-architecture.md): architecture, edge cases, verification, limits

## How a decision is made

```
upload → intake → read (Qwen3-VL ‖ Textract) → classify → ground → agree → validate
       → vendor → screen (duplicates, bank) → match (PO ledger) → decide → post
```

- **Two independent readers.** Qwen3-VL on Bedrock reads page images. Amazon Textract reads the
  same pages a different way, and its OCR words also locate values on scans.
- **Code decides; models only read.** A critical value is trusted when it's found on the page and the
  arithmetic closes, and Reader B agrees with it. On a **digital PDF**, a value Textract didn't
  report is still accepted, because the PDF's own text layer is an exact, independent source. On a
  **scan**, both readers must agree. Any disagreement holds. All maths uses `Decimal`.
- **Invoices are claims against a ledger.** Lines are matched to PO lines (optimal assignment),
  then checked against what's already been billed and received. That's how split billing gets caught.
- **Fails safe.** Any error, timeout or missing check means hold, never approve. Posting re-reads
  the PO balance under a lock, so two invoices racing for the same balance can't both pass.
- **A person answers the question.** Holds land on the Review page, grouped by who must answer. A "which PO?"
  hold is answered on the run page: the reviewer picks one of the listed POs with a name and reason, every check
  runs again, and the answer is recorded in the audit chain. Bank changes and duplicates can't be overridden in
  the app.
- **Invoices by email (simulated mailbox).** A CSV stands in for the company's mail connector, the way the
  seeded tables stand in for an ERP: we assume the mail client captures sender, display name, received time,
  subject and body. Each attachment is checked as an invoice, in received order. The sender is a **risk-only**
  signal: it must belong to the vendor the *document* resolves to (several senders per vendor allowed), a
  lookalike domain holds for Treasury, any other sender holds, and "new bank account" in the email body holds.
  It can never approve or help resolve a vendor, and the email never reaches a model. The Mailbox page shows
  each email with what became of its attachments (`eval/data/mailbox/`, `eval/mailbox_run.py`).
- **Every finding listed**, the most serious first, with a contrastive explanation ("held, not
  approved, because…") and the policy version used.

## The demo set

`eval/world/render.py` renders 18 realistic Indian GST invoices plus the master data they
belong to (vendors, POs, receipts, payment history). It includes four signature cases:

| Case | What happens |
|---|---|
| Split billing (`sig1_*`) | 40 + 35 fans approved; the third invoice (30) is held: 105 of 100 ordered |
| Two candidate POs (`sig2`) | No PO printed and two open POs fit: held, asking which one |
| Bank-detail change (`sig3`) | A perfect invoice paying into a new account: held for call-back |
| Rescanned duplicate (`sig4`) | A scan of a paid invoice with a new number: held as a possible duplicate |

It also has a hidden-text injection, a legitimate white-on-dark header, a wrong GST type, a
total that doesn't add up, a legitimate repeat purchase, a late resubmission, and three degraded
scans (heavy blur, 4° skew, 72 dpi).

**Live demo:** https://d3ny6p7ry6rxiu.cloudfront.net (shared demo login; ask for the password).

Screens ([docs/screens/](docs/screens)): [mailbox](docs/screens/11-mailbox.png) ·
[lookalike email](docs/screens/12-email-lookalike-hold.png) · [invoices](docs/screens/01-invoices.png) · [live run](docs/screens/02-run-live.png) · [approved, with evidence](docs/screens/03-approve-evidence.png) · [bank-change hold](docs/screens/04-sig3-bank-hold.png) · [PO ledger](docs/screens/05-po-ledger-split.png) · [scorecard](docs/screens/06-scorecard.png) · [dashboard](docs/screens/07-dashboard.png) · [review queue](docs/screens/08-review.png)

## Assumptions

Defaults are in the versioned policy (`engine/app/policy/default.yaml`, shown on the Policy page):

- The buyer is a fictional Indian company (Northline Components, Haryana). Invoices are in INR with
  GST: CGST + SGST within a state, IGST across states. The US tax pack is designed, not built.
- Price tolerance per line: the **lower of 2% or ₹500**. Quantity billed may not exceed quantity
  ordered (minus already billed) or received (**three-way match on**).
- **Second approver above ₹5,00,000.**
- **Duplicate window 90 days.** A possible duplicate scores ≥ 0.7 on total, lines, number similarity
  and date. A different explicit PO is the only exemption.
- **Inferred POs allowed** when no PO is printed and exactly one open PO fits; with two or more, it
  asks which.
- Bank details must match a verified account in the vendor master. Any "new bank details" notice
  holds for a call-back.
- Systems of record (vendor master, POs, receipts, payment history) are seeded tables standing in
  for an ERP. Nothing is ever paid; approval posts to the internal ledger only.

## Run locally

Needs Docker Desktop. AWS credentials come from your `~/.aws` profile, never from `.env`.

```bash
cp .env.example .env
make up                                   # → http://localhost:8090 (seeds demo data)
engine/.venv/bin/python eval/world/render.py   # (re)render the invoices + master data
python3 eval/live_run.py                  # all 18 invoices through the live stack vs ground truth
python3 eval/mailbox_run.py --reset       # the simulated mailbox: 11 emails, 13 attachments vs expected
make check                                # lint + types + 113 tests (offline, no AWS cost)
```

`POST /api/admin/reset-demo` (the "Reset demo data" button on the PO ledger page) restores the
seeded state. It answers only when `PROOFLINE_ENV=local`, or when the admin token is sent.

## Deploy

```bash
infra/deploy/provision.sh   # once: security group, key pair, Arm EC2 with the instance role, Elastic IP
infra/deploy/ship.sh        # build arm64 images locally → load on the server → compose up
infra/deploy/cloudfront.sh  # once: CloudFront in front, origin locked to it
```

Viewers reach it through CloudFront (HTTPS, no caching). The origin only accepts CloudFront: port 443
is open to CloudFront's address list alone, and Caddy also checks a secret header CloudFront adds.
The origin certificate comes from Let's Encrypt. A shared demo login covers every route, including
the API and the live stream (verified through CloudFront: a 16 s live read streams to the end). Uploads are capped at 10 MB. There are no AWS keys on the server;
it runs as the `proofline-ec2` instance role.

## Cost controls

1. **In-app daily cap** (`PROOFLINE_DAILY_SPEND_CAP_USD`). Every billed call is checked first.
   Over the cap, the invoice is held, never approved.
2. **AWS Budgets** email alerts: `infra/budget/create-budgets.sh you@example.com`.

Measured cost: about $0.003 per invoice for Qwen3-VL plus $0.01 per page for Textract (list price).

**Official smoke-test run** (on the server, all 18 reads fresh): 18/18 decisions with the
expected reasons, 0 errors, 240/240 fields, median read 8.6 s, max 21.8 s, ≈ $0.013 per invoice.
Output: `eval/out/live_run_ec2_official.txt`.

## Honest limits

See doc 02 §34. In short:
- **Synthetic data.** The demo invoices and their labels are self-made: a smoke test, not an accuracy
  claim. With 18 cases, zero wrong approvals only bounds the true rate at about 15% (95%).
- **Scans: two signals, one source.** On a scan, values are located using Textract's OCR words, and
  agreement compares against Textract's fields, so "found on the page" and "readers agree" aren't
  independent there. Digital PDFs use the PDF's own text layer, which is independent.
- **Textract down:** digital PDFs fall back to the text layer alone (shown on the run); scans hold.
- **Equal partial invoices on one PO** hold conservatively as possible duplicates; a buyer confirms.
- **Simplified tax rules, no real ERP or payments.** Costs use list prices, not AWS billing.
- **Reviewer identity isn't authenticated.** Everyone shares one demo login, so the name on a chosen PO is
  self-declared. A real deployment ties it to SSO roles and segregation of duties.
- **Designed, not built:** n8n orchestration (the engine's in-process orchestrator runs the same stage list)
  and real email intake (IMAP/SES). Both are in doc 02.
- **The mailbox is simulated** (a CSV, not IMAP; doc 02 §B1). The From address is unauthenticated: SPF/DKIM
  aren't checked, so the sender check catches sloppy impersonation, not a spoofed exact domain. A billing
  platform or accountant sending for a vendor holds as "sender not on file": deliberately conservative.
- **Bundles aren't split.** A PDF whose pages carry two different invoice numbers (from the page text, or
  Textract's per-page invoice id) holds; detection is best-effort, and a bundle with no readable numbers would
  go through the normal checks.
