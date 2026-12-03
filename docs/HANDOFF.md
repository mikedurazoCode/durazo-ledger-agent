# Handoff: continue the build on the firm's Windows computer

Last updated 2026-12-03 (cloud session). Read this first, then `ARCHITECTURE.md` and `DESIGN_DECISIONS.md`.

## Done (Phase 0)
- Architecture spec **approved** by the firm (`docs/ARCHITECTURE.md`); 26 design decisions confirmed (`docs/DESIGN_DECISIONS.md`).
- Master chart of accounts v0.2 (`knowledge/coa/master_coa.yml`): 96 accounts, English/Spanish names, cash-flow sections.
  - Tax-line maps checked against official IRS PDFs on 2026-12-03: Schedule C **2026**; 1120-S, 1065, 1120 **2025** (re-verify when 2026 forms are published); Form 1125-A Rev. 11-2024.
  - The 2026 Schedule C added line **16b "Vehicle loan"** (16c is now "Other" interest). Account 6405 was added for it. Still to confirm from the 2026 instructions: which truck loans belong on 16b.
- Trucking add-on (`knowledge/coa/overlays/484.yml`): 15 sub-accounts. This is a draft until onboarding confirms the business.
- Firm decision: the chart-of-accounts review happens **after the Atlas pilot**, using real data.

## Phase 1 status (2026-12-03, cloud session)
- A cloud session could not open the Desktop folder (Ai-Agent lists it under Remote Control but does not make it available to cloud sessions). The firm first chose a local session, then uploaded the bank files to the cloud session instead. Working copies were kept in the session scratchpad, outside the repo.
- **Done:** step 1 inventory of the bank files (OFX, one credit union, 7 accounts, Jan 1 – Nov 30 2026). Step 3 for OFX: `engine/ledger/intake/ofx.py` with `tie_out()`, 23 tests on synthetic data. On the real files it matched two independent parses on every line.
- **G1 blocked:** OFX gives no opening balance, and each file's balance is dated the download day (Dec 2), after the last transaction date covered (Nov 30). **Firm decision:** re-download the OFX through Dec 2, including one account referenced by transfers but not provided. Opening balances will then be *derived* (closing − activity) until checked against the prior-year balance sheet or Schedule L (G6).
- **Open questions for the firm:** (a) no hand-prepared financials exist, so the pilot needs another accuracy measure (proposed: firm blind-codes a random sample + 100% review); (b) revenue arrives through a freight factoring company, so its statements are needed to gross up revenue (S0 revenue method); (c) entity type.

## Next (Phase 1): Atlas Heavy Hauling pilot
- Client folder: `%USERPROFILE%\Desktop\Atlas Heavy Hauling`. The Letterhead 2026 PDF is in that folder.
- Never modify the source files. Copy them into `_source\` inside the client folder, per ARCHITECTURE §5.
- Steps:
  1. Inventory the folder: which accounts, statements, periods, sales reports, payroll and loan documents are there.
  2. Onboarding (S0): entity type, revenue method (deposits vs. sales reports), industry research. Ask the firm.
  3. Build the `engine/` intake parsers needed for the formats found. Tie every statement to its opening and closing balance (Gate G1).
  4. Ask the firm for its hand-prepared Atlas financials. They are the answer key for measuring accuracy (ARCHITECTURE §14). **The firm reports none exist (2026-12-03); see open question (a) above.**

## Rules that carry over
- Ask the firm each question through the question tool, with a recommended option. The firm prefers one question at a time, each with a suggested answer.
- Python does all math, using Decimal. The AI never produces numbers that appear on a statement.
- No client data in this repo. `.gitignore` already blocks statements, spreadsheets and ledgers.
- Web research uses vendor names only, never client names.
