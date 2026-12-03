# Submission: Proofline (Zamp case study, PS-1)

- **Live, runnable process:** https://d3ny6p7ry6rxiu.cloudfront.net
  (sign in on the site's own page with the login sent separately; every invoice, decision, upload and the
  live run stream need it. The page code and the downloadable demo sample invoices are public.)
- **5-minute demo video:** [Google Drive](https://drive.google.com/drive/folders/1OTW4jKsbpqwvduF2UIUAem8V6z9nxfTF?usp=sharing)
- **Other material:** [Google Drive](https://drive.google.com/drive/folders/1fL9n6LFL510PLIYo8-WgQHSLScUm-uqU?usp=drive_link)
- **Code and design:** https://github.com/hrsh-kr/zamp-ps1-proofline (public). Start with
  [README.md](README.md), which links the problem definition and the architecture docs

## Before you start

- **To watch every stage run live, upload a file of your own** (or any invoice PDF or photo). A fresh read
  takes about 8–20 seconds and the run page shows each stage as it finishes. The built-in samples were read
  before, so they replay from the saved read in under a second (labelled "Replay").
- **An invoice from outside the demo will hold, and that's correct.** The demo company is fictional
  (Northline Components); a real invoice comes from a vendor that isn't in its vendor master and is billed
  to someone else, so it holds with "vendor not in the vendor master" and a question for procurement.
  Approvals need the demo vendors and POs: use **Try a sample**.
- **The split-billing case depends on order.** Run `sig1_split_a`, then `sig1_split_b`, then `sig1_split_c`.
  The site keeps state between visitors, so a sample that someone already approved holds as a duplicate the
  second time.

## What to try

1. **Upload any invoice** (PDF, JPG or PNG, up to 10 MB) on the Invoices page and watch the run page:
   every stage, both readers, and the decision with its reasons and one question for the right person.
   No invoice to hand? Use **Try a sample** on the Invoices page: the demo files are built into the site
   (and downloadable as a zip from the same menu).
2. **Try the four signature cases** from **Try a sample**:
   - `sig1_split_a`, `sig1_split_b`, `sig1_split_c` in that order (split billing: the third tips the PO over 100%)
   - `sig2_two_pos` (asks which PO)
   - `sig3_bank_change` (call-back hold)
   - `sig4_rescan_duplicate` (a paid invoice re-sent as a scan)
3. **Then open** Review (held invoices by owner), the PO ledger, the Scorecard (22 labelled demo cases)
   and the Dashboard.
4. **Mailbox** (simulated email intake): click **Import the demo mailbox** on the Mailbox page.
   11 emails, 13 attachments: several senders per vendor, a lookalike
   domain, a vendor's mailbox sending another vendor's invoice, two invoices in one PDF.


## Known limits

- Prices that include tax, and lump-sum lines with one amount for several items, are held for a person,
  not processed: recomputing inclusive tax and matching bundled lines are designed, not built.
- The demo invoices and their labels are self-made: 22/22 is a smoke test, not an accuracy claim
  (zero wrong approvals in 22 still allows up to about 13%). An external set of 56 invoices from another
  project's public Indian GST dataset is in `eval/out/external_indian_gst.txt`.
- The tax rules are simplified to India GST, and there's no real ERP or payment. Approval posts to an
  internal ledger standing in for one. On scans, both trust signals lean on Textract.
  More in the README, "Honest limits".
- The mailbox is a CSV standing in for a mail connector; SPF/DKIM aren't checked, so the sender check is
  risk-only. n8n and real IMAP intake are designed, not built.
