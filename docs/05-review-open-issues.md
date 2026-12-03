# Review notes: what was fixed, and what is still open

From a review of `main` at `f15ff0e` (3 Dec 2026), worked on branch `abhishek/review-fixes`.
Engine tests went from 190 to 265; ruff, mypy strict, the UI typecheck, Vitest and the build all pass.
Not done on this branch: no AWS calls (so no live eval re-run), no deploy, and the UI changes were
checked by typecheck and build only, not looked at in a browser.

## Fixed on the branch

| What | Where |
|---|---|
| An invoice whose lines couldn't be read was **approved and posted**, using none of the PO's balance. Now holds as `NO_LINE_ITEMS`. | `validate.py`, `decide.py`, `test_guards.py` |
| 70-case "never approve" sweep: one fault at a time on an approved invoice. | `tests/test_never_approve.py` |
| Three policy settings were never read (`header_pct`, `max_gap_days`, `risk.bank_details_changed`). Removed. | `policy/`, Policy page |
| Failed sign-ins slept in a shared worker thread. Now async, at most 4 password checks at once, otherwise 429. | `api/auth.py` |
| Two quick clicks on resolve / choose-PO could start two reruns. Row is now locked. | `api/runs.py` |
| Password rotation left old sessions valid up to 12 h. It now also replaces the session secret. | `rotate-password.sh` |
| Mixed GST rates with HSNs not in the tax master always held (32 of 56 external invoices). Now passes when each rate's tax equals that rate times some set of the lines; otherwise still holds. Policy flag `tax_master.accept_consistent_unlisted`, **switched off on `main`**: a vendor that swaps the rates between two lines still fits, so it could approve an overcharge. | `validate.py` |
| Freight / packing / delivery lines not on the PO held as unmatched. Accepted up to `matching.extra_charge_max_pct` of goods, **0 (off) on `main`** until a freight invoice is tested live. | `ledger.py`, `matching.py` |
| UI: "Start here" card on Invoices; "Audit log verified" badge on the Dashboard. | `glass/src/components/` |
| `.gitignore` no longer lists personal filenames. | `.gitignore` |

Two of these (mixed-rate and freight) would **let through invoices that used to hold**, so both are
switched off on `main` (`accept_consistent_unlisted: false`, `extra_charge_max_pct: 0`): the old behaviour.

## Still open

**Before submitting**
1. **Demo video link** is missing (`SUBMISSION.md`). The case study lists it as a required deliverable.
2. **Access:** the repo is private and the site needs a login. Add the Zamp contact as a collaborator and send the login with the submission.

**Results**
3. **Re-run the external set** (`eval/external_indian_gst.py`) to see how many of the 32 mixed-rate holds now clear. It needs AWS, so it wasn't run. Treat the result as development evidence, not independent.
4. **Add a freight invoice to the demo set and Scorecard** (the unit tests don't run a full invoice through the pipeline).
5. **Scans lean on Textract for both grounding and agreement.** A non-AWS second OCR (Tesseract or PaddleOCR) for the "found on the page" check would make the two signals independent.
6. **Held-out cases:** add ~10 cases written after the rules were frozen, shown as a separate Scorecard row.
7. **Still held, not processed:** tax-inclusive prices, lump-sum lines, discount lines, unit-of-measure conversion, credit-note matching, bundle splitting.

**Security and audit**
8. **Reviewer identity is free text** (one shared login). Per-user logins, and refusing a second approval from the same person as the first action, would make the audit trail believable.
9. **The live-run stream polls Postgres every 0.3 s per viewer** (`api/runs.py`). Fine for a demo; push events in-process if it will be watched by many.
10. `resolve` and `choose-po` lock the row but have no concurrency test (the in-memory SQLite test database can't show the race).

**UI and docs**
11. Look at the new Start-here card and audit badge on the live site, and check phone width (390 px) after the earlier `OutcomeNote` change.
12. "A rerun shows which decisions changed" (doc 02, principle P8) isn't built: the Policy page is read-only. Build a compare view or drop the claim.
13. `docs/02-architecture.md` is 1,150+ lines and still opens with the n8n / GPU design. Label the diagram "designed, not built" and keep README "Honest limits" as the single list of gaps.
14. CI doesn't build the Docker images or replay the 22 invoices from stored reader output. Either would catch a rule change that silently flips a decision.
