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
- **Re-download received (2026-12-03), and firm decisions since:** engagement = calendar 2026; revenue method = deposits; entity = Schedule C; one transferee account is the owner's personal account (out = draw, in = contribution); "work with the info we have" (no more document requests for now). Opening balances: six accounts confirmed because two downloads agree; one account's opening is derived and firm-accepted despite a known discrepancy (to be disclosed under G6). Year-end balances must come from the December statements.
- **S2/S3 built:** `ledger.normalize` (descriptor rules in `knowledge/rules/descriptors.yml`, processor prefixes, cross-download dedupe) and `ledger.recon.transfers` (pairing with share hints; unpaired lines classified as owner account / other member / missing / unknown / no counterpart). 62 tests. On the pilot data every line is recognized by a rule, dedupe needed no review, and every transfer line is either paired or classified.
- **Pilot accuracy (2026-12-03):** firm chose "review corrections only": accuracy = postings left unchanged in the 100% review (Decision 25 amended).
- **Open questions for the firm (status as of the first upload; all three are now answered above):** (a) no hand-prepared financials exist, so the pilot needs another accuracy measure (proposed: firm blind-codes a random sample + 100% review); (b) revenue arrives through a freight factoring company, so its statements are needed to gross up revenue (S0 revenue method); (c) entity type.

## Phase 2 status (2026-12-03, cloud session)
- **Normalization fixes found on pilot data:**
  - **MCC validation:** an MCC is accepted only if it is on the ISO 18245 list (`iso18245`, MIT), is outside the reserved 3000–3999 range, and is followed by a plausible city. A plausible city has no digits and is at most 13 characters (the city width seen in this bank's format), or is a lone number, kept as `ref`. Web checks confirmed that lone number is the merchant's phone fragment.
  - **Card merchants:** the name is cut at the store number. `refine_batch()` then strips a trailing city that was seen on a line with a validated MCC, and expands a name cut short by the 32-character OFX NAME field to the one vendor it is a prefix of.
  - **Result:** 150 vendor keys became 118.
- **Built:**
  - `ledger.ledger.accounts`: the chart, from the master plus the industry add-on, filtered by entity.
  - `ledger.classify.rulings`: the §6.2 store. The firm-wide store refuses client scope. Supersession applies going forward only.
  - `ledger.classify.confidence`: §7.3 scoring, in Decimal.
  - `ledger.classify.multi_purpose`: alias-aware matching.
  - `ledger.classify.cascade`: the §7.1 order. Hard routes become questions. Equal rulings that disagree become a question.
  - 97 tests, all synthetic.
- **Firm decision 2026-12-03:** the pilot client is trucking (NAICS 484), so the 484 add-on applies. The 6-digit code is still open.
- **Interpretations to confirm with the firm:**
  - "First time a vendor appears" (−0.05) applies to the vendor's earliest line only, keyed on the exact cleaned name.
  - The −0.15 for money out over $2,500 applies to every vendor, insurance included, as the spec reads.
  - Unidentified deposits under $1,000 also become questions; the spec is silent on them.
- **Where rulings live:**
  - Proposed rulings from research sit in the client folder (`.ledger/rulings.jsonl`, status `proposed`).
  - They move to `knowledge/vendors/rulings.jsonl` only after firm approval.
  - Fuel rulings are tiered by amount.
  - Restaurants, groceries, retail and multi-purpose stores get no ruling and become questions (§7.4).
- **Waiting on the firm:** review of the first proposed rulings (review workbook in the client folder's `Reports/`). After approval: promote the approved rulings, then Phase 3.

## Phase 2 update (2026-12-04, cloud session)
- **Check images received.** The firm sent the client's check images. Each check was transcribed into the client's `.ledger/check_register.jsonl` (account, check number, amount, payee, memo, date written, image file, note).
- **Built:**
  - `ledger.normalize.checks`: the §7.2 check-register lookup. A record applies only when the account, the check number and the amount all agree with the bank line. The amount read from the image only verifies the match; the bank's amount is posted. The report lists mismatches, checks with no record, unused records, and records applied to more than one line (bank double postings).
  - Rulings gain the `check_memo` match key: phrases matched against the memo on the check, accents ignored. A payee can then have different accounts by purpose (payroll vs. a fuel reimbursement). It counts toward specificity.
  - Cascade: a check with a payee from the register leaves the hard route and goes through the vendor levels.
  - Cascade: a client-scope ruling the agent proposed (status `proposed`) is scored as research (identity × purpose), never as a 0.98 client ruling.
  - Cascade fix: superseded firm/industry rulings now apply to dates before their successor takes effect, as the forward-only rule requires. They used to be dropped.
  - 105 tests, all synthetic.
- **Firm instructions 2026-12-04, recorded as client rulings:**
  - Insurance-related vendors → insurance.
  - Restaurants → 8100 Meals 50%. The 80% DOT rate (8110) was not applied: it needs proof the meal was during a DOT hours-of-service trip.
- **Agent categorization, all as proposed rulings scored by evidence:**
  - Personal-looking retail → owner draws (Schedule C, §8.4).
  - Auto parts and service → repairs.
  - IRS payments that equal the Form 2290 amounts → 6160. Checked against the IRS instructions for Form 2290, revision 07/2026.
  - Fuel-station purchases under $50 stay questions.
- **Firm decisions 2026-12-04, second round** (client rulings; the earlier rulings are superseded from 2026-01-01):
  - Workers paid by check are 1099 contractors → 6070 Contract Labor.
  - Gas-station purchases under $50 → 6105 Gasoline – Autos (new 484 sub-account). Purchases of $50 and over → 5310 Fuel – Trucks (COGS) (new 484 sub-account under 5300).
  - Lease-to-own payments → 6600 lease expense.
- **Open:**
  - 5310 inherits Schedule C line 39 (Part III). IRS guidance ties Part III to goods sold, so the firm should confirm the tax line; line 9 is the alternative.
  - Capitalizing a truck bought by check.
  - Checks with no image.
- **Firm decisions 2026-12-04, fourth round:**
  - Transfers to a sister company → owner draws. Cascade change: an active client ruling written for the transfer rail, with the exact counterparty name, can now resolve an unpaired other-member transfer. A proposed ruling or a name-only ruling never does.
  - Warehouse and supercenter stores → 6500 Office Expense.
  - Home-improvement stores → 6710 Repairs – Building (new 484 sub-account).
  - All vehicle repairs, parts and mechanic labor → 6720 Repairs – Vehicles (new 484 sub-account). The industry repair rulings proposed for the knowledge base now point to 6720.
  - 106 tests.
- **Firm decisions 2026-12-04, fifth round:** card disputes → Other Income; cash withdrawals → owner draws; check deposits → revenue; grocery stores → owner draws. A bank correction of a duplicate check posting takes the check's account, so the check counts once.
- **Cascade (generalized):** the client's answer (an active client ruling written for the line's rail, with the exact name) resolves hard routes: member transfers, ATM/cash, disputes, adjustments, deposits. Checks without a payee and unrecognized lines still need a per-item answer, because their names are generic. 107 tests.
- **Chart review note:** 6710 is not trucking-specific; at the post-pilot chart review it likely belongs in the master chart.
- **Design note:** a firm-approved client ruling (level 2) beats every proposed ruling, even a more specific one. When the firm approves a payee-wide rule, keep it narrow (e.g. a `check_memo` condition), so proposed memo-specific rulings for the same payee still apply.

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
