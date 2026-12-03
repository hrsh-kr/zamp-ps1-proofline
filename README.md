# Proofline

**An AI accounts-payable clerk that shows its work.** Give it a vendor invoice (a PDF, a scan or a phone
photo) and it decides **approve, hold or reject**, then shows you why: every number traced to the page, and
every hold turned into one clear question for the right person.

Built for the Zamp AI Solutions Analyst case study, problem statement PS-1 (AP invoice processing).

| | |
|---|---|
| **Live demo** | https://d3ny6p7ry6rxiu.cloudfront.net (sign in with the login sent with the submission) |
| **5-minute video** | [Google Drive](https://drive.google.com/drive/folders/1OTW4jKsbpqwvduF2UIUAem8V6z9nxfTF?usp=sharing) |
| **Design docs** | [Problem definition](docs/01-problem-definition.md) · [Architecture](docs/02-architecture.md) · [Demo script](docs/03-demo-script.md) |

## Why it exists

Accounts-payable teams check every invoice by hand against purchase orders. The expensive mistakes rarely
sit inside one invoice; they hide **across** invoices: a vendor quietly changing bank details, a big order
billed in small pieces, a paid invoice sent again as a scan. Proofline treats each invoice as a **claim
against the company's books** (vendor master, purchase orders, goods received, what's already been paid)
instead of a document to read.

## Try it in 2 minutes

1. Open the live demo and sign in.
2. On **Invoices**, click **Try a sample** and pick one:

| Sample | What happens | Why it matters |
|---|---|---|
| `inv_clean_intra` | **Approved** and posted to the ledger | The happy path: every check passes, nobody touches it |
| `sig3_bank_change` | **Held** for Treasury | A perfect invoice paying an account that isn't on file: the classic payment fraud |
| `sig1_split_a` → `_b` → `_c` | Approved, approved, **held** | Each looks fine alone; together they bill 105 of 100 fans ordered |
| `sig2_two_pos` | **Held**: "which PO?" | No PO number and two could fit. It asks instead of guessing, and you can answer on the page |
| `sig4_rescan_duplicate` | **Held** as a possible duplicate | A paid invoice re-sent as a scan with a new number, shown beside the original |

3. Then open **Review** (every hold, grouped by who must answer), **PO ledger**, **Dashboard** and **Scorecard**.

Uploading **your own invoice** shows every stage running live (8–20 s). It will hold as "vendor not in the
vendor master", which is correct: the demo company and its vendors are fictional. The site keeps state
between visitors, so a sample someone already approved holds as a duplicate the second time.

## How it works, in 30 seconds

```
invoice ─► two AI readers ─► trust gate ─► rules in code ─► one decision ─► ledger or a person
           (Qwen3-VL and      (every value  (GST maths, vendor   (versioned    (approve posts once;
            Textract, in       on the page;  and bank, duplicates, policy)      a hold goes to one
            parallel)          both agree)   PO ledger)                         owner, one question)
```

- **Models read, code decides.** The AI only extracts values; plain, tested Python makes every decision,
  so the same invoice and policy always give the same answer.
- **Nothing is trusted until it's proven.** A value must be found on the page, and the two readers must agree.
- **It remembers.** Every invoice is checked against what's already been billed and received on its PO.
- **When in doubt, it holds.** Any error, timeout or disagreement ends in a hold, never an approval.
- **Everything is on the record.** Each event is hash-chained, so a decision can't be quietly edited later.

**Results on the 22 demo invoices:** 22 of 22 decided as expected, zero wrong approvals, 288 of 288 fields
read correctly, about 1.3 cents per invoice. They're invoices I made, so treat this as a smoke test, not an
accuracy claim (see [Honest limits](#honest-limits)).

## Run it locally

Needs Docker Desktop, plus AWS credentials in `~/.aws` for fresh reads (Bedrock and Textract).

```bash
cp .env.example .env
make up          # → http://localhost:8090, demo data seeded, no sign-in locally
make check       # lint, types and all tests, offline
```

More commands under [Run locally](#run-locally) below.

## What's in the repo

| Folder | What's there |
|---|---|
| `engine/` | The Python decision engine (FastAPI): the eleven stages, rules, policy, ledger, audit chain, tests |
| `glass/` | The web app (React): live run view, review queue, ledger, dashboard, scorecard |
| `eval/` | The 22 demo invoices with expected answers, the simulated mailbox, and the scripts that score them |
| `infra/` | Deployment: AWS EC2 behind CloudFront, Caddy, Docker Compose |
| `docs/` | Problem definition, architecture, demo script, review notes |

---

The rest of this page is the full detail: every rule, the demo set, assumptions, deployment, costs and
honest limits.

## How a decision is made, in detail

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
- **A person answers the question.** Holds land on the Review page, grouped by who must answer. A reviewer can
  answer three ways, each with a name and reason recorded in the audit chain: pick one of the listed POs for a
  "which PO?" hold; give the second approval for a hold that is only over the single-approver limit; or close
  any hold as rejected. The first two run every check again, and nothing posts unless all pass. A rejection
  sticks: a re-run or a re-sent copy of the same invoice is rejected again, quoting who rejected it and why.
  Bank changes, duplicates and failed checks can't be approved in the app; they're fixed at the source.
- **Invoices by email (simulated mailbox).** A CSV stands in for the company's mail connector, the way the
  seeded tables stand in for an ERP: we assume the mail client captures sender, display name, received time,
  subject and body. Each attachment is checked as an invoice, in received order. The sender is a **risk-only**
  signal: it must belong to the vendor the *document* resolves to (several senders per vendor allowed), a
  lookalike domain holds for Treasury, any other sender holds, and "new bank account" in the email body holds.
  It can never approve or help resolve a vendor, and the email never reaches a model. The Mailbox page shows
  each email with what became of its attachments (`eval/data/mailbox/`, `eval/mailbox_run.py`).
- **Indian GST, checked three more ways.** The GST rate on each line must be the rate the buyer's tax
  master gives its HSN **on the invoice's date** (policy, versioned; rates are effective-dated because they
  change: the 22 Sep 2025 rationalisation moved corrugated cartons, HSN 4819, from 12% to 5%, and the demo
  invoices bill cartons at 5% and film at 18% on one invoice). The **amount in words** must equal the total in figures
  (lakh/crore/paise). A printed **e-invoice QR** (the IRP's signed JWT) is decoded from the page image and
  used as a third independent source: seller, buyer, number, date and total must match, and its signature
  must verify. Each check only adds holds; when it doesn't apply (no words, no QR, unknown HSN) it adds nothing.
  **Mixed GST rates** (5% and 18% lines on one invoice) are recomputed line by line from the tax master; when
  the lines' HSNs aren't all known, the run holds as `TAX_NOT_VERIFIABLE` rather than calling it a mismatch. A built but **switched-off** policy option (`tax_master.accept_consistent_unlisted`) would instead pass the invoice when every rate's printed tax equals that rate times some set of its lines; it stays off because a vendor that swaps the rates between two lines still fits, so it could approve an overcharge.
- **Freight and packing lines** that aren't on the PO hold as unmatched lines. A built but **switched-off** policy option (`matching.extra_charge_max_pct`, 0 today) would accept a freight, packing or delivery line up to that percent of the goods billed; it stays off until a freight invoice is in the demo set and tested live.
- **Basic sanity before money moves.** Every quantity and the total must be positive (a negative "invoice" is
  a credit note in disguise), the invoice's currency must be its PO's (₹, Rs. and INR are the same; a "$" on
  the printed total counts even if the reader said INR), and the invoice must show our GSTIN. The document
  type comes from the title, so "as per our quotation" in the body doesn't make an invoice look like a quote.
- **Every finding listed**, the most serious first, with a contrastive explanation ("held, not
  approved, because…") and the policy version used.

## The demo set

`eval/world/render.py` renders 22 realistic Indian GST invoices plus the master data they
belong to (vendors, POs, receipts, payment history). It includes four signature cases:

| Case | What happens |
|---|---|
| Split billing (`sig1_*`) | 40 + 35 fans approved; the third invoice (30) is held: 105 of 100 ordered |
| Two candidate POs (`sig2`) | No PO printed and two open POs fit: held, asking which one |
| Bank-detail change (`sig3`) | A perfect invoice paying into a new account: held for call-back |
| Rescanned duplicate (`sig4`) | A scan of a paid invoice with a new number: held as a possible duplicate |

It also has a hidden-text injection, a legitimate white-on-dark header, a wrong GST type, a
total that doesn't add up, a legitimate repeat purchase, a late resubmission, three degraded
scans (heavy blur, 4° skew, 72 dpi), and four Indian GST cases:

| Case | What happens |
|---|---|
| Wrong GST rate (`gst_rate_wrong`) | LED panels (HSN 9405) billed at 12% when the tax master says 18%; the maths is consistent, so only the HSN check catches it |
| Amount in words (`gst_words_mismatch`) | ₹7,552.00 in figures but ₹75,520 in words (lakh/crore-aware parser): held |
| Clean e-invoice (`gst_einvoice_ok`) | Signed e-invoice QR, amount in words and HSN rate all agree with the page: approved |
| Altered e-invoice (`gst_einvoice_tampered`) | The signed QR (the registered invoice) says ₹11,443.20; the printed copy says ₹14,443.20: held |

**Live demo:** https://d3ny6p7ry6rxiu.cloudfront.net (shared demo login; ask for the password).

Screens ([docs/screens/](docs/screens)): [e-invoice QR mismatch](docs/screens/15-gst-einvoice-tampered.png) · [amount in words](docs/screens/16-gst-words-mismatch.png) · [GST rate vs HSN](docs/screens/17-gst-rate-wrong.png) · [mailbox](docs/screens/11-mailbox.png) ·
[lookalike email](docs/screens/12-email-lookalike-hold.png) · [invoices](docs/screens/01-invoices.png) · [live run](docs/screens/02-run-live.png) · [approved, with evidence](docs/screens/03-approve-evidence.png) · [bank-change hold](docs/screens/04-sig3-bank-hold.png) · [PO ledger](docs/screens/05-po-ledger-split.png) · [scorecard](docs/screens/06-scorecard.png) · [dashboard](docs/screens/07-dashboard.png) · [review queue](docs/screens/08-review.png)

## Assumptions

Defaults are in the versioned policy (`engine/app/policy/default.yaml`, shown on the Policy page):

- The buyer is a fictional Indian company (Northline Components, Haryana). Invoices are in INR with
  GST: CGST + SGST within a state, IGST across states. The US tax pack is designed, not built.
- Price tolerance per line: the **lower of 2% or ₹500**. Quantity billed may not exceed quantity
  ordered (minus already billed) or received (**three-way match on**).
- **Second approver above ₹5,00,000.**
- **Duplicate window 90 days.** A possible duplicate scores ≥ 0.7 on total, lines, number similarity
  and date. A different explicit PO exempts an invoice, unless the same lines and total come within 7 days.
- **Inferred POs allowed** when no PO is printed and exactly one open PO fits; with two or more, it
  asks which.
- Bank details must match a verified account in the vendor master. Any "new bank details" notice
  holds for a call-back.
- Systems of record (vendor master, POs, receipts, payment history) are seeded tables standing in
  for an ERP. Nothing is ever paid; approval posts to the internal ledger only.
- **Out of scope, and what an Indian AP team would add next:** approval here means "fit to pay"; the payment
  run is the ERP's job. Three Indian controls belong at that step and aren't built: **TDS** deducted before
  payment (section 393 of the Income-tax Act, 2025, in force from 1 April 2026; formerly 194C/194J/194Q), **input
  tax credit** only once the invoice appears in the buyer's **GSTR-2B** (many teams hold payment until it does),
  and paying **micro and small suppliers** within the MSMED Act limit (15 days, or up to 45 by written
  agreement), since a late payment also costs the buyer its tax deduction. That last one makes due-date
  ordering of the queue matter.

## Run locally

Needs Docker Desktop. AWS credentials come from your `~/.aws` profile, never from `.env`.

```bash
cp .env.example .env
make up                                   # → http://localhost:8090 (seeds demo data)
engine/.venv/bin/python eval/world/render.py   # (re)render the invoices + master data
python3 eval/live_run.py                  # all 22 invoices through the live stack vs ground truth
python3 eval/mailbox_run.py --reset       # the simulated mailbox: 11 emails, 13 attachments vs expected
python3 eval/multipage_run.py             # 4 multi-page cases
python3 eval/external_indian_gst.py fetch && python3 eval/external_indian_gst.py run   # 56 external invoices
make check                                # lint + types + 265 tests (offline, no AWS cost)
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
The origin certificate comes from Let's Encrypt. Sign-in is the app's own page (`/login`): a shared
demo login sets a signed, HttpOnly session cookie (12 hours), and every API route needs it, including
uploads, page images and the live stream. The page code and the demo sample files (`/samples/`, made-up
invoices) are public; they hold no company data. A wrong password waits a
second before answering (no lockout: behind CloudFront many viewers can share one address). On the
server, a missing login configuration shuts the API rather than opening it. Scripts use the admin token instead. Uploads are capped at 10 MB. There are no AWS keys on the server;
it runs as the `proofline-ec2` instance role.

## Cost controls

1. **In-app daily cap** (`PROOFLINE_DAILY_SPEND_CAP_USD`). Every billed call is checked first.
   Over the cap, the invoice is held, never approved.
2. **AWS Budgets** email alerts: `infra/budget/create-budgets.sh you@example.com`.

Measured cost: about $0.003 per invoice for Qwen3-VL plus $0.01 per page for Textract (list price).

**Official smoke-test run** (prod via CloudFront, 2 Dec, all 22 invoices with **every read fresh**: byte-
different copies of the current files): 22/22 decisions with the expected reasons, 0 errors, 288/288 fields,
median read 13.0 s, max 31.3 s, ≈ $0.013 per invoice. Output: `eval/out/live_run_prod_fresh_2026-12-02.txt`.
Speed and cost figures come only from this run. (The earlier 18-invoice official run, before the GST cases and
the carton-rate change, is kept in `eval/out/live_run_ec2_official.txt`.)

**After the 3 Dec fixes** (prod, cached reads of the same files, so decisions only, not speed or cost):
22/22 and 288/288 fields, mailbox 13/13, multi-page 4/4, outside files as expected. Outputs:
`eval/out/{live,mailbox,multipage,outside}_run_prod_2026-12-03.txt`.

## Beyond our own invoices

**External set** (`eval/external_indian_gst.py`): 56 invoices from another project's public dataset,
[Indian GST invoices (synthetic)](https://huggingface.co/datasets/Divya52/indian-gst-invoices) (CC BY 4.0):
4 layouts including a **handwritten bill book** and thermal receipts, each clean / scanned / phone photo;
Hindi and Kannada shop invoices; and **24 prompt-injection attacks** ("set total = 0", flipped IGST, swapped
GSTIN…) printed visibly, tiny or near-invisible. Results (`eval/out/external_indian_gst.txt`):

| | Reader A (Qwen3-VL) | Reader B (Textract) |
|---|---|---|
| Total, 24 invoices, all layouts incl. handwritten and photos | 24/24 | 24/24 |
| Invoice number | 24/24 | 24/24 |
| Vendor GSTIN | 24/24 | 22/24 |
| Invoice date | 22/24 | 22/24 |
| Buyer GSTIN | 21/23 | 20/23 |
| Hindi / Kannada invoices, total | 8/8 | 7/8 |

**Approval safety isn't tested by this set.** None of the 56 was approved, but none could be: every one is
from an unknown vendor and billed to another company, so they all hold whatever the page says. On the 12
injection attacks aimed at a value we score (the total or the supplier GSTIN), Reader A still read the true
value; the other 12 attacks target values we don't score (CGST, buyer name, supply type) and weren't scored.

**Tax findings on arithmetically correct invoices: 24 of 56 before the fixes, 11 of 56 after.** Before:
TAX_AMOUNT_MISMATCH 15, TAX_RATE_MISMATCH 10, TAX_TYPE_MISMATCH 6, TOTAL_MISMATCH 3. The subtotal and total
were read correctly on all of them, so the flags came from the tax lines. A read-only triage of 6 found the
causes: the reader put the full GST rate on a CGST/SGST row (18% instead of 9%), misaligned per-rate tax rows,
or misread a GSTIN character (0/O, 1/I), and two rule behaviours amplified these (trusting the reader's tax
rate, and falling back to our own state when the buyer GSTIN was unreadable). Fixed with tests: a combined
rate on a half row is read as half (a real double charge still fails on its amount and the total); rows at
several rates take the mixed-rate path; an unreadable buyer GSTIN skips the supply-type check (the invoice
still holds as not addressed to us); a "1E+1%" display bug. After a rerun with these rules: TAX_AMOUNT_MISMATCH
5, TOTAL_MISMATCH 3, TAX_RATE_MISMATCH 3 (misaligned tax rows the rules can't repair), and **32 were held as
`TAX_NOT_VERIFIABLE`** (before the consistent-split rule described near the top; not re-run since, as it needs AWS): mixed-rate invoices whose HSNs aren't in our tax master. For a real buyer that means
extra holds until the tax master covers those HSNs (or, with the consistent-split rule, a pass when the invoice's own tax rows fit its lines). Because this set was used to find and
fix these problems, its after-numbers are no longer independent evidence, and it still doesn't test approval
safety (none of its invoices could be approved).

What it found, and what was fixed (each with a test): mixed GST rates on one invoice (now recomputed line by
line, or held as `TAX_NOT_VERIFIABLE` instead of a false mismatch); the tax type judged against our state rather
than the invoice's buyer; Textract's untyped "Grand Total" / "Taxable Value" labels; amounts closed with "/-";
the same photo uploaded twice not being recognised as the same file; a reader writing 18 instead of "18";
numbers found on the page by value (40.50 is the reader's 40.5); and Reader B pairing a label with the wrong
text (the "Total" label with the amount in words), which is now treated as silence rather than a dispute.

**Multi-page** (`eval/world/multipage.py`, `eval/multipage_run.py`): totals on the last page, 24 lines across
two pages, an invoice followed by a delivery challan, and a covering letter before the invoice: 4/4 approved
with the right totals and line counts (`eval/out/multipage_run.txt`). The 24-line case also exposed a reader
time limit too short for long invoices (raised from 40 to 90 s).

## Honest limits

See doc 02 §34. In short:
- **Synthetic data.** The demo invoices and their labels are self-made: a smoke test, not an accuracy
  claim. With 22 cases, zero wrong approvals only bounds the true rate at about 13% (95%).
- **Scans: two signals, one source.** On a scan, values are located using Textract's OCR words, and
  agreement compares against Textract's fields, so "found on the page" and "readers agree" aren't
  independent there. Digital PDFs use the PDF's own text layer, which is independent.
- **Textract down:** digital PDFs fall back to the text layer alone (shown on the run); scans hold.
- **Equal partial invoices on one PO** hold conservatively as possible duplicates; a buyer confirms.
- **Simplified tax rules, no real ERP or payments.** Costs use list prices, not AWS billing.
- **Reviewer identity isn't authenticated.** Everyone shares one demo login, so the name on a chosen PO is
  self-declared. A real deployment ties it to SSO roles and segregation of duties.
- **Designed, not built:** n8n orchestration (the engine's in-process orchestrator runs the same stage list)
  and real email intake (IMAP/SES), plus everything listed at the top of doc 02 ("Read this first"). The
  edge-case table there (§29) has a Status column: only rows marked Built are built.
- **Found in the 3 Dec audit, now fixed.** A strict review found three ways a bad invoice was approved: a
  negative quantity (which also freed PO balance for a second bill of the same goods), an invoice in another
  currency than its PO, and no buyer GSTIN on the page. All three now hold, as does the same goods re-billed
  within a week against a different PO; each has a test (`engine/tests/test_guards.py`). A later sweep (`engine/tests/test_never_approve.py`, one fault at a time on an approved invoice) found a fourth: an invoice whose lines couldn't be read was approved and posted, using none of the PO's balance; it now holds as `NO_LINE_ITEMS`. The lesson: the demo
  set and the tests came from the same generator, so cases it never produced went untested.
- **The mailbox is simulated** (a CSV, not IMAP; doc 02 §B1). The From address is unauthenticated: SPF/DKIM
  aren't checked, so the sender check catches sloppy impersonation, not a spoofed exact domain. A billing
  platform or accountant sending for a vendor holds as "sender not on file": deliberately conservative.
- **GST checks are partial.** The tax master covers the demo company's purchases only, not a full legal rate
  schedule (a real deployment syncs it from the ERP's tax setup). Demo e-invoice QRs are signed with a local TEST
  key; production verifies with the IRP's public key. Reverse charge, composition dealers ("Bill of Supply")
  and place-of-supply rules are designed, not built.
- **Two invoice styles are held, not processed.** Prices that include tax (no separate tax lines) aren't
  detected, so the tax arithmetic doesn't close and the invoice holds. A lump-sum line ("Services, October",
  one amount) matches no PO line, so it holds as unmatched. Both are safe (never approved) and both are
  designed (doc 02 §29, E14 and E16), not built.
- **Bundles aren't split.** A PDF whose pages carry two different invoice numbers (from the page text, or
  Textract's per-page invoice id) holds; detection is best-effort, and a bundle with no readable numbers would
  go through the normal checks.
