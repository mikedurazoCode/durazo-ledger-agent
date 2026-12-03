# Handoff: continue the build on the firm's Windows computer

Last updated 2026-12-03 (cloud session). Read this first, then `ARCHITECTURE.md` and `DESIGN_DECISIONS.md`.

## Done (Phase 0)
- Architecture spec **approved** by the firm (`docs/ARCHITECTURE.md`); 26 design decisions confirmed (`docs/DESIGN_DECISIONS.md`).
- Master chart of accounts v0.2 (`knowledge/coa/master_coa.yml`): 96 accounts, English/Spanish names, cash-flow sections.
  - Tax-line maps checked against official IRS PDFs on 2026-12-03: Schedule C **2026**; 1120-S, 1065, 1120 **2025** (re-verify when 2026 forms are published); Form 1125-A Rev. 11-2024.
  - The 2026 Schedule C added line **16b "Vehicle loan"** (16c is now "Other" interest). Account 6405 was added for it. Still to confirm from the 2026 instructions: which truck loans belong on 16b.
- Trucking add-on (`knowledge/coa/overlays/484.yml`): 15 sub-accounts. This is a draft until onboarding confirms the business.
- Firm decision: the chart-of-accounts review happens **after the Atlas pilot**, using real data.

## Next (Phase 1): Atlas Heavy Hauling pilot
- **Phase 1 runs in a local Claude Code session on the firm computer (Ai-Agent).** Firm decision, 2026-12-03. A cloud session could not open the folder: Ai-Agent lists "Atlas Heavy Hauling" (also Mi Ranchito, La Condesa) under Remote Control but does not make it available to cloud sessions, and gives no reason. Running locally also keeps client files on the firm computer (Decision 22).
- Client folder: `%USERPROFILE%\Desktop\Atlas Heavy Hauling`. The Letterhead 2026 PDF is in that folder.
- Never modify the source files. Copy them into `_source\` inside the client folder, per ARCHITECTURE §5.
- Steps:
  1. Inventory the folder: which accounts, statements, periods, sales reports, payroll and loan documents are there.
  2. Onboarding (S0): entity type, revenue method (deposits vs. sales reports), industry research. Ask the firm.
  3. Build the `engine/` intake parsers needed for the formats found. Tie every statement to its opening and closing balance (Gate G1).
  4. Ask the firm for its hand-prepared Atlas financials. They are the answer key for measuring accuracy (ARCHITECTURE §14).

## Rules that carry over
- Ask the firm each question through the question tool, with a recommended option. The firm prefers one question at a time, each with a suggested answer.
- Python does all math, using Decimal. The AI never produces numbers that appear on a statement.
- No client data in this repo. `.gitignore` already blocks statements, spreadsheets and ledgers.
- Web research uses vendor names only, never client names.
