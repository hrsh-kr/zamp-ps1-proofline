# Demo day: what to do, in order

The full talk track is in [03-demo-script.md](03-demo-script.md). This page is the checklist.

## The night before

1. **Network:** plan to use a phone hotspot. Office and campus firewalls that inspect TLS break both the
   CloudFront URL and the Bedrock calls.
2. **Dry run once, with a stopwatch**, on that hotspot, following the demo script. Note anything confusing.
3. **Local fallback ready:** Docker Desktop running, `make up` works, `aws sts get-caller-identity`
   succeeds (the Mac's AWS credentials haven't expired).

## 15 minutes before

1. Open https://d3ny6p7ry6rxiu.cloudfront.net on the hotspot and log in (user and password in
   `infra/deploy/.secrets`).
2. Run the reset sequence from the demo script, "Before you start" step 1: full reset, the 22 invoices once
   (cached, about a minute), then the ledger reset. Check: Scorecard 22/22, Dashboard 22 invoices, PO
   ledger shows only the seeded history.
3. Make fresh copies for the two live reads: `python3 eval/fresh_copy.py inv_clean_intra.pdf sig3_bank_change.pdf`.
   Upload these from `eval/data/fresh/`. Everything else can come from **Try a sample** on the Invoices
   page (cached replays, under a second).

## The order

1. Happy path: fresh `inv_clean_intra.pdf`. Talk over the live stage list, hover a field to show the
   evidence on the page.
2. Bank change: fresh `sig3_bank_change.pdf`. Treasury call-back question.
3. Split billing: `sig1_split_a`, `_b`, `_c` in order, then the PO ledger (75 of 100 billed).
4. Rescanned duplicate: `sig4_rescan_duplicate`.
5. Two candidate POs: `sig2_two_pos`, then **choose PO-1090** with a name and reason (a new run re-checks
   everything and posts).
6. Review → Scorecard → Dashboard.
7. Interview only, if asked: the **Mailbox** (its own segment: full reset before and after; see the
   demo script), outside files, policy.

## If something goes wrong

| What happens | What to do |
|---|---|
| A fresh read takes more than 30 s (normal is 8–20 s; the reader's own limit is 150 s) | Say "it fails closed, so a slow reader means a hold", then use the cached copy from Try a sample. |
| Reader error (READER_UNAVAILABLE) | Show that it held with a clear reason; continue with cached copies. |
| The URL won't load | Hotspot. Still down: local stack, `make up` → http://localhost:8090, then `python3 eval/live_run.py`. |
| Numbers look odd, or invoices hold as duplicates | Earlier runs are in the ledger: rerun the reset sequence (2 minutes). |
| After rehearsing the PO choice or the mailbox | Rerun the reset sequence before recording. |

## After the interview

- Rotate the shared login: `infra/deploy/rotate-password.sh` (the new password lands in `infra/deploy/.secrets`; it also replaces the session secret, so everyone signed in is signed out).
- Optional, to stop AWS costs: stop the EC2 instance; the budgets alert at $15 (Bedrock + Textract) and $25.

## Where things live

| What | Where |
|---|---|
| Engine (Python, FastAPI) | `engine/` (tests in `engine/tests/`, `make check`) |
| Web app (React) | `glass/` (built-in samples in `glass/public/samples/`, made by `eval/world/samples.py`) |
| Demo data and evals | `eval/` (invoices, outside files, mailbox, scripts); results in `eval/out/`, the final prod run in `eval/out/final-2026-11-30/` (cached reads: it checks decisions, not speed or cost) |
| Numbers to quote for speed and cost | Only the official all-fresh run, `eval/out/live_run_prod_fresh_2026-12-02.txt` (22 invoices): median read 13.0 s, max 31.3 s, about 1.3 cents per invoice |
| Design docs | `docs/01-problem-definition.md`, `docs/02-architecture.md`, `docs/03-demo-script.md`, this file |
| Deploy scripts | `infra/deploy/` (ship, CloudFront, password rotation), budgets in `infra/budget/` |
| **Secrets (never share)** | `infra/deploy/.secrets` (login), `.env.prod` (admin token, origin secret), `.Caddyfile.server`, `.instance`, `.cloudfront`; SSH key `~/.ssh/proofline-key.pem`; AWS credentials in `~/.aws` |
| Submission links | `SUBMISSION.md` (add the video link) |
| Backup | `backup/proofline-2026-11-30.zip` (no secrets, no personal files) |
