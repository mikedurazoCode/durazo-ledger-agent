# Durazo Ledger Agent — Architecture Specification

| | |
|---|---|
| Version | 0.1 (draft for sign-off) |
| Date | 2026-12-03 |
| Owner | Durazo & Associates, Inc. |
| Inputs | `DESIGN_DECISIONS.md` (26 decisions, confirmed), `RESEARCH_FINDINGS.md` |
| Pilot client | Atlas Heavy Hauling (files on the firm's computer) |
| Status | **Awaiting sign-off.** Nothing is built yet. |

---

## 1. Purpose and scope

**Goal.** Turn a small-business client's raw bank, credit card, loan, payroll and sales records into a complete set of financial statements, ready for firm review, with the least human effort the evidence allows. The agent gets measurably better with every engagement.

**In scope**
- Intake, validation and normalization of bank, card, loan, payroll and sales/POS data.
- Classification of every transaction to a firm chart of accounts that maps to tax-return lines.
- Researching each unique vendor once, saved permanently and reused.
- Reconciliations: bank, card, loans, transfers, sales deposits, sales tax, payroll.
- A clarification list: one question per vendor or pattern, answers imported back as saved rulings.
- Deliverables: P&L, Balance Sheet, Statement of Cash Flows, Transactions to Verify, General Ledger by account, plus the supporting schedules in §12.

**Out of scope (non-goals)**
- **Audit, review or compilation engagements.** The statements carry the legend "Prepared from client records; not audited, reviewed or compiled." (Decision 1.)
- Tax return preparation and depreciation calculation. The agent hands a tax-line-mapped trial balance and a fixed-asset register to the firm's tax software. (Decision 13.)
- Filing, payments, or any message sent to a client without firm approval. (Decision 20.)

---

## 2. Design principles (non-negotiable)

1. **The AI judges; code counts.** All arithmetic, double-entry posting, balancing and report totals happen in deterministic Python using `Decimal` (never floats). The language model classifies, researches and writes questions, but it never produces a number that appears on a statement.
2. **Source files are never edited.** Everything is derived from the originals, and each file is stored with a fingerprint (SHA-256 hash) at intake. Re-running a period reproduces identical output.
3. **Every number traces to its source.** Each journal line carries: source file, page/row, raw bank text, the rule or ruling that classified it, its confidence, and who approved it. Any statement line drills down to bank lines.
4. **No silent failures.** Every rule that fires, every rule that fails, every override and every skipped item is logged. A "What the agent did" page ships with each package.
5. **Hard stops instead of guesses.** If a statement doesn't tie, the trial balance doesn't balance, or a holding account isn't zero, final reports are blocked (§11). Drafts can still be produced, watermarked **DRAFT**.
6. **Learn, but under control.** Client answers and firm corrections become saved rulings. Rulings apply going forward. Promoting a ruling from one client to firm-wide always requires firm approval.
7. **Confidentiality by construction.** Client data never enters the GitHub repo. The firm-wide knowledge base holds vendor-level facts only (for example, "PILOT FLYING J → fuel"), never client names, amounts or account numbers. Web searches contain vendor names only, never client identifiers. (IRC §7216 hygiene; Decision 22.)

---

## 3. Where things live

```
┌─────────────────────────── GitHub (private repo) ───────────────────────────┐
│  durazo-ledger-agent/                                                      │
│   ├─ plugin: skills + commands (the agent's instructions)                  │
│   ├─ engine/: Python package (ledger, parsers, reconciliations, reports)   │
│   ├─ knowledge/: FIRM-WIDE memory (vendor rulings, industry profiles,      │
│   │              master chart of accounts, tax-line maps). No client data. │
│   └─ tests/: unit tests + anonymized test cases                            │
└──────────────────────────────▲──────────────────────────────────────────────┘
                               │ git pull / push (rulings promoted by firm)
┌──────────────────────────────┴──── Firm's computer ─────────────────────────┐
│  Claude Desktop / Claude Code running the plugin locally                   │
│  ~/Desktop/<Client Name>/       ← one folder per client (Decision 22)       │
│     _source/  (raw files exactly as received; never modified)              │
│     .ledger/  (client profile, client rulings, ledger, run logs)           │
│     Reports/  (deliverables)                                               │
└─────────────────────────────────────────────────────────────────────────────┘
```

**Why it runs locally.** Client files stay on the firm's machine. Only firm-wide vendor knowledge syncs to GitHub. Web research goes out with vendor names only.

---

## 4. Repository layout

```
durazo-ledger-agent/
├─ .claude-plugin/plugin.json
├─ README.md
├─ docs/ ARCHITECTURE.md, DESIGN_DECISIONS.md, RESEARCH_FINDINGS.md, RUNBOOK.md
├─ skills/                         # what the agent does, step by step (§13)
├─ commands/                       # slash commands (§13)
├─ engine/                         # Python package `ledger`
│  ├─ intake/        parsers: csv, xlsx, pdf_statement, ofx, qbo_export, xero_export,
│  │                 pos/{square,clover,toast,shopify,amazon,etsy,stripe,paypal,venmo}
│  ├─ normalize/     vendor_normalizer.py, dedupe.py
│  ├─ classify/      cascade.py, confidence.py, hard_routes.py
│  ├─ ledger/        journal.py, accounts.py, trial_balance.py, periods.py
│  ├─ recon/         bank.py, card.py, transfers.py, loans.py, sales_clearing.py,
│  │                 sales_tax.py, payroll.py
│  ├─ qc/            gates.py (§11)
│  ├─ reports/       pnl.py, balance_sheet.py, cash_flow.py, gl.py, questions.py,
│  │                 schedules.py, kpi.py, branding/, i18n/{en,es}.yml
│  └─ export/        qbo_journal.py, xero_journal.py, tsv_gl.py
├─ knowledge/
│  ├─ coa/master_coa.yml           # firm master chart of accounts + tax-line maps
│  ├─ coa/overlays/<naics>.yml     # industry add-ons
│  ├─ industries/<naics>.yml       # industry profiles + benchmarks
│  ├─ vendors/rulings.jsonl        # firm-wide vendor rulings (no client data)
│  ├─ vendors/multi_purpose.yml    # vendors never auto-classified by name alone
│  └─ rules/processors.yml         # processor prefixes (SQ *, TST*, PP*…)
└─ tests/
```

## 5. Client folder layout (firm's computer)

```
<Client Name>/
├─ _source/YYYY/…                 # raw files exactly as received (read-only)
├─ .ledger/
│  ├─ client.yml                  # client profile (§6.3)
│  ├─ rulings.jsonl               # this client's rulings (override firm rulings)
│  ├─ ledger.sqlite               # transactions, journal, reconciliations (single file)
│  ├─ manifest.json               # each source file, its fingerprint (SHA-256), and tie-out result
│  └─ runs/<timestamp>/log.jsonl  # every action, for the "What the agent did" page
└─ Reports/<period>/              # PDF, XLSX, TSV, QBO/Xero imports, question list
```

---

## 6. Data model (core records)

### 6.1 Transaction (one bank or card line)
| Field | Notes |
|---|---|
| `txn_id` | Stable fingerprint: source file + account + row + date + amount + raw text |
| `account_ref` | Which bank or card account the line came from |
| `date_posted`, `date_txn` | |
| `amount` | Decimal; sign normalized: + money in, − money out |
| `raw_descriptor` | Exactly as on the statement; never edited |
| `vendor_norm` | Cleaned vendor name (§7.2) |
| `rail` | How the money moved: card, ACH, wire, check, Zelle, Venmo, POS deposit, ATM, fee, interest |
| `check_no` | When present |
| `bank_txn_id` | The bank's ID (OFX FITID) when available |
| `status` | new → classified / flagged / question → resolved → posted |

### 6.2 Ruling (one learned decision)
```yaml
ruling_id: R-000123
scope: firm | client | industry:484230
match:  { vendor_norm: "PILOT FLYING J", rail: card, amount_range: null, direction: out }
result: { account: 6110-Fuel, tax_line: "Sch C L9 / 1120-S L19*", split: null }
confidence_basis: researched | client_answer | firm_approved
evidence: [ {url: "...", note: "Truck stop chain; diesel/DEF retail", retrieved: 2026-12-03} ]
created_by: agent | Mike | client:<id>   # client scope only
effective_from: 2026-01-01
status: proposed | active | superseded
supersedes: R-000087
```
*Tax line is resolved per entity type from the account's tax-line map (§9); not hard-coded per ruling.*

### 6.3 Client profile (`client.yml`)
Entity type (Sch C / 1120-S / 1065 / 1120); owners and ownership %; accounting basis (default: modified cash / tax basis); fiscal year end; revenue method (**deposits** or **sales reports**, confirmed at onboarding, Decision 9); sales platforms; payroll provider; states with sales tax; language (en/es); NAICS code and industry profile; list of bank, card and loan accounts; opening-balance source; review stage (§8.5).

### 6.4 Journal entry
Double entry: debits must equal credits within each entry, or the entry is rejected. Each line links to the `txn_id`s that produced it plus the ruling behind it. Adjusting entries (loan interest split, payroll gross-up, sales gross-up, opening balances) are marked by type and listed separately in the GL.

---

## 7. Processing pipeline

Each stage has an **exit gate**. The run stops at a failed gate and explains why.

| # | Stage | What happens | Exit gate |
|---|---|---|---|
| S0 | **Onboard** | Build the client profile; industry research (website, NAICS, typical revenue and cost structure); confirm revenue method; list required documents | Profile complete; revenue method confirmed |
| S1 | **Intake and tie-out** | Fingerprint files; parse; **for every statement: opening balance + activity = closing balance, to the cent**; detect gaps between statement periods | Every statement ties; no date gaps |
| S2 | **Normalize and dedupe** | Clean vendor names, identify the payment method (§7.2); remove duplicates using the bank's ID plus a backup key (date ±3 days, amount, cleaned vendor), since banks sometimes reissue IDs | Duplicate report reviewed |
| S3 | **Pair internal movements** | Match transfers between the client's own accounts and credit card payments (amount match within ±5 days). An unmatched transfer means **an account is missing** and is requested (Decision 15) | All transfers paired, or the missing account requested |
| S4 | **Special routing** | Loans, MCAs, payroll, owner money in/out, sales deposits, sales tax, checks with no payee: handled by dedicated modules (§8), **never by vendor name alone** | All routed items handed to their module |
| S5 | **Classify** | Rule cascade (§7.1) with evidence-based confidence (§7.3) | Each item has an account or is a question |
| S6 | **Research** | Vendors with no ruling are researched once (§7.4), saved as *proposed* rulings, then re-classified | |
| S7 | **Post** | Generate journal entries; trial balance | Debits = credits |
| S8 | **Reconcile** | Bank, card, loans, sales holding account, sales tax, payroll (§8) | Each reconciliation within tolerance or listed as a question |
| S9 | **Clarify** | Build the Transactions to Verify list (§10) → firm review → client | |
| S10 | **Learn** | Import answers → client rulings → re-run S5–S8; propose firm-wide promotions | No open questions (or firm forces a release with items disclosed) |
| S11 | **Close** | Period-end entries; opening balances checked against the prior-year balance sheet, trial balance or Schedule L | |
| S12 | **QC** | Blocking gates (§11) | All pass → FINAL; otherwise DRAFT |
| S13 | **Report** | Generate the package (§12) in PDF, XLSX, TSV and QBO/Xero files | Rendered pages checked visually |

### 7.1 Classification order (first match wins; most specific scope first)
1. **Structural rules.** These come from S3/S4 matching, not vendor names: transfers, card payments, loan payments with a schedule, payroll from the register, POS payouts. Confidence 0.99.
2. **Client ruling.** Exact cleaned-vendor match, also respecting payment method, amount range and direction.
3. **Industry ruling** for the client's NAICS code.
4. **Firm-wide ruling** (status `active`, firm-approved).
5. **Learned pattern.** The same vendor already classified in this client's history, applying fuzzy name matching (RapidFuzz `token_set_ratio` ≥ 92).
6. **New research** (§7.4).
7. **Question.**

**Precedence when rulings conflict:** client beats industry, which beats firm, which beats research. Rules on payment method or account beat rules on vendor name. A newer ruling supersedes an older one only going forward, unless the firm explicitly re-runs a period.

### 7.2 Cleaning vendor names
- Keep the raw text untouched in `raw_descriptor`.
- Pull processor prefixes out into `rail`/`processor`: `SQ *`, `TST*`, `PP*`/`PAYPAL *`, `SP *`, `AMZN Mktp`, `GOOGLE *`, `PY *`, and others from `knowledge/rules/processors.yml`.
- Remove store numbers, reference IDs, phone numbers, trailing city/state/ZIP, and card-network boilerplate.
- Fuzzy-match the result against known vendors to handle names cut short by the bank.
- A bare processor with no merchant name (e.g., `SQ *` alone), an ATM withdrawal, a cash withdrawal, or a check without a payee **cannot be resolved by name**. It goes to check-image/check-register lookup or to a question.

### 7.3 Confidence: built from evidence, not the AI's own estimate
An AI model's self-reported confidence is not reliable, so the score is computed:

| Source | Base score |
|---|---|
| Structural rule (§7.1-1) | 0.99 |
| Client ruling, exact match | 0.98 · fuzzy match ≥ 92: 0.93 |
| Firm/industry ruling, firm-approved, single-purpose vendor | 0.95 |
| Learned pattern from this client's history (≥ 3 consistent prior entries) | 0.92 |
| New research | identity confidence × purpose confidence, **capped at 0.92** |
| **Multi-purpose vendors** (Amazon, Walmart, Costco, Sam's Club, Home Depot, Lowe's, Target, PayPal, Venmo, Zelle, Cash App, ATM, checks with no payee) | **capped at 0.60**, unless a client ruling covers that vendor and amount pattern |

- **Identity confidence:** is the vendor clearly identified? Reaching ≥ 0.9 takes at least two independent sources.
- **Purpose confidence:** does this vendor map to one account for this client's industry?

**Adjustments**
- Amount far outside the vendor's history (more than 3 standard deviations), or above the $2,500 capitalization threshold: −0.15 and flagged.
- First time a vendor appears for this client: −0.05.

**Bands (Decision 12)**

| Score | Action |
|---|---|
| ≥ 0.90 | Post automatically |
| 0.70–0.90 | Post, flagged for firm review |
| < 0.70 | Client question |

**Calibration.** During the pilot, scores are checked against the firm's answer key. The ≥ 0.90 band must reach **≥ 98% accuracy by dollar amount and by count**. If it doesn't, the caps are tightened before go-live.

### 7.4 Researching a new vendor (once per vendor)
1. Search the vendor name in 2–3 query forms (cleaned name; raw text; name + city if present). **Never include the client's name.**
2. Establish identity: legal name, line of business, NAICS code, website. At least two independent sources are needed for identity ≥ 0.9.
3. Determine treatment for this client's industry: account, any tax limitation (meals, entertainment, penalties, personal), whether the purchase could be an asset (§9.3).
4. Save a *proposed* ruling with evidence links. It applies to this client right away within the confidence bands. It becomes **firm-wide only when the firm approves it** in the `/kb-review` step.
5. Unclear or conflicting results become a question, not a guess.

---

## 8. Specialized modules

### 8.1 Revenue (Decision 9)
- **Deposits method.** Every deposit is classified by evidence: POS payout, customer payment, loan proceeds, owner contribution, transfer, refund, interest. Only true sales count as revenue. Deposits that are not transfers, carry no clear processor or customer, and exceed a threshold (default $1,000) become questions. Owner money and loan proceeds booked as revenue is the most common error in this field.
- **Sales-report method** (via a holding account). Sales report → *debit Sales Clearing / credit Gross Sales, Sales Tax Payable, Tips Payable*. Payouts → *debit Cash, Processor Fees, Refunds, Chargebacks, Loan Holdbacks / credit Sales Clearing*.
  - Payouts are matched over a settlement window (default 1–5 business days) and across batched payouts.
  - Sales Clearing must net to about zero (tolerance: $1 per processor per month, configurable). Any unexplained remainder becomes a reconciling item or a question.
  - Deposits are **always** reconciled to sales when reports exist.

### 8.2 Loans and financing (Decision 17)
- **Inputs requested:** opening balance, closing balance and lender statements for each loan or credit line. Rate, term and original amount if known.
- **Calculation per period:** interest = total payments − (opening balance − closing balance), adjusted for new draws, fees and escrow shown on statements.
- **Checks:** interest must be ≥ 0. The implied annual rate must fall within ±2 points of the contract rate, if known. If rate and term are known, an amortization schedule is built for a month-by-month cross-check.
- **Variations by type:**
  - **Line of credit:** draws and repayments tracked from statements.
  - **SBA/EIDL:** accrued interest during deferment.
  - **Vehicle/equipment financing:** a purchase paid directly by the lender to the dealer is a **noncash** transaction. It is recorded as an asset and loan and disclosed on the cash flow statement.
  - **Merchant cash advance:** proceeds are a liability, not revenue. The cost (factor rate) is spread as financing cost. Treatment depends on the contract, so the agent requests it.
  - **Owner/shareholder loans:** tracked separately for each owner.
  - **Freight factoring:** factoring fees are booked as an expense. Recourse vs. non-recourse terms are requested and noted.

### 8.3 Payroll (Decision 10)
- **With a payroll register:** gross wages, employee withholdings and employer taxes are booked to their accounts; net pay and tax deposits from the bank clear the payroll liabilities.
- **Without one:** net pay and tax payments are booked to holding accounts and a question is raised asking for the register.
- **S-corp check:** officer pay must run through payroll. If an S-corp shows distributions but no officer wages, the firm gets an advisory flag (reasonable compensation).

### 8.4 Owners and equity (Decisions 4, 14)

| Entity | Money in from owners | Money out to owners | Personal charges on business accounts |
|---|---|---|---|
| Schedule C | Owner contributions | Owner draws | Owner draws |
| 1120-S | Contributions / shareholder loans | Distributions (by shareholder) | Distribution or shareholder loan receivable (firm's choice per client) |
| 1065 | Capital contributions | Distributions; guaranteed payments are an expense | Partner draws |
| 1120 | Paid-in capital / shareholder loans | Dividends / shareholder loans | Shareholder receivable |

### 8.5 Review stages (stepping down human review)
- **Stage 1 (new client):** the firm reviews 100% of auto-posted items in a dedicated review view.
- **Stage 2:** after two periods with ≥ 98% accuracy, 25% sampling plus every flagged item.
- **Stage 3:** after ≥ 98% sustained, only flags, exceptions and large items.

Accuracy is measured from firm corrections. Any drop below threshold returns the client to Stage 1.

---

## 9. Chart of accounts and tax mapping (Decisions 4, 5)

### 9.1 Numbering

| Range | Section |
|---|---|
| 1000 | Assets: 1000 Cash · 1100 Receivables · 1200 Clearing (Sales, Transfers, Payroll, **Suspense**) · 1300 Inventory/Prepaids · 1500 Fixed assets · 1700 Accumulated depreciation · 1800 Other assets / shareholder receivable |
| 2000 | Liabilities: 2000 Credit cards · 2100 Payables & accruals · 2200 Payroll liabilities · 2300 Sales tax · 2400 Short-term debt / LOC / MCA · 2700 Long-term debt · 2800 Owner/shareholder loans |
| 3000 | Equity: per-entity accounts as in §8.4; retained earnings / owner's equity |
| 4000 | Revenue (gross) and contra-revenue (refunds, discounts) |
| 5000 | Cost of goods sold / direct costs |
| 6000 | Operating expenses |
| 7000 | Other income/expense (interest, gain/loss) |
| 8000 | Tax-limited accounts: 8100 Meals 50% · 8110 Meals 80% (DOT hours-of-service, IRC §274(n)(3)) · 8200 Entertainment (non-deductible) · 8300 Penalties & fines (non-deductible) · 8400 Political/lobbying |

### 9.2 Tax-line mapping
Each account carries a `tax_line` map for **Schedule C, 1120-S, 1065 and 1120**. The package includes a **Trial Balance by Tax Line** to feed tax preparation. Mappings are versioned by tax year in `knowledge/coa/master_coa.yml`, and line numbers are re-verified against current IRS forms each tax season.

### 9.3 Fixed assets (Decision 13)
Items ≥ $2,500 that are equipment, vehicles or improvements are capitalized to 1500 and added to the fixed-asset register (date, vendor, cost, description, suggested asset class, financing link). Depreciation is computed in the tax software, and its entry is imported or posted as an adjustment.

### 9.4 Industry add-ons. Pilot: trucking (Atlas Heavy Hauling)
**Hypothesis until confirmed by S0 research:** NAICS 484230 (Specialized Freight Trucking, Long-Distance) or 484220 (Local). Planned add-on accounts:
- Fuel & DEF
- Tolls & scales
- Permits & escorts (oversize/overweight)
- IFTA fuel tax
- Heavy vehicle use tax (Form 2290)
- Truck insurance (primary liability, physical damage, cargo)
- Tires
- Repairs & maintenance
- Driver per diem
- ELD/telematics
- Load boards & dispatch fees
- Factoring fees
- Owner-operator / subcontract haulers (1099)
- Equipment rental

Benchmarks (KPI page): revenue per mile and cost per mile (if mileage is provided), fuel % of revenue, repair % of revenue, operating ratio, debt service coverage.

---

## 10. Transactions to Verify (Decisions 18–20)
- **One question per group,** grouped by cleaned vendor, payment method and direction. The answer applies to every transaction in the group; the list shows the count and total.
- **Plain language** in the client's language (en/es), with the transaction details and up to 5 examples. Each question offers answer choices drawn from the chart of accounts, in client-friendly wording, plus "Personal", "Other (explain)", and "Apply to future transactions too? Y/N".
- **Order:** by dollar impact; blocking items (missing accounts, loan balances, payroll register, opening balances) first.
- **Formats:** branded PDF (to read), Excel with dropdowns (to answer), tab-delimited (TSV), and a **Gmail draft** to the client created only after firm approval.
- **Round trip:** the Excel/TSV answers are imported, each answer becomes a client ruling, the affected stages re-run, and anything still open rolls forward.

---

## 11. Quality-control gates (all must pass for FINAL)

| # | Gate | Tolerance |
|---|---|---|
| G1 | Every bank and card statement: opening + activity = closing | $0.00 |
| G2 | Trial balance: debits = credits | $0.00 |
| G3 | Assets = Liabilities + Equity | $0.00 |
| G4 | Cash flow ending cash = balance sheet cash | $0.00 |
| G5 | Net income flows to equity: opening equity + net income ± contributions/distributions = closing equity | $0.00 |
| G6 | Opening balances = prior closing / prior-year Schedule L | $0.00, or a documented adjustment |
| G7 | Suspense = 0; Transfers clearing = 0 | $0.00 (Decision 24) |
| G8 | Sales clearing within tolerance, every remainder explained | §8.1 |
| G9 | Each loan ties to the lender's closing balance; interest ≥ 0 and plausible | $0.00 / §8.2 |
| G10 | Sales tax and payroll liability rollforwards tie to filings and registers | $1.00 |
| G11 | No unresolved hard-route items; duplicate report cleared | 0 items |
| G12 | Every journal line traces to a source or a documented adjustment | 100% |

If any gate fails, the package is produced as **DRAFT**, watermarked, with the failed gates listed on page 1.

---

## 12. Deliverables (Decisions 2, 6, 19, 23)

**Core package (branded PDF)**
1. Cover page: Durazo & Associates branding (gold #5E4A25, Special Elite display font, crest), client, period, basis of accounting, preparation legend.
2. **Profit & Loss.** Period and YTD, % of revenue, prior-year comparison when available.
3. **Balance Sheet.** Classified (current vs. long-term), comparative.
4. **Statement of Cash Flows.** Indirect method; operating, investing and financing sections; noncash investing and financing disclosed.
5. **Transactions to Verify** (§10).
6. **General Ledger by account.** Opening balance, every entry with date, description, source reference and running balance, closing balance.

**Supporting schedules:** trial balance (by account and by tax line), bank and card reconciliations, loan reconciliations and amortization cross-check, sales clearing reconciliation, sales tax and payroll rollforwards, fixed-asset register, industry KPI and benchmark page, and the "What the agent did" summary (counts by source, rulings created, overrides, gate results).

**On every page:** client name, period, basis, page X of Y, and the legend *"Prepared from client records; not audited, reviewed or compiled."* Footer in the firm's branding.

**Formats**
- **PDF:** for sign-off.
- **XLSX:** statements are live `SUMIFS` formulas over the GL tab, so every number is traceable inside Excel.
- **TSV:** general ledger export.
- **QuickBooks and Xero:** journal import files.

**Periods:** monthly, quarterly, annual, YTD (Decision 6a). Language per client (en/es); the chart of accounts stores both names.

---

## 13. Agent components (plugin)

| Command / skill | Purpose | Builds on |
|---|---|---|
| `/onboard-client` | Profile, industry research, revenue-method confirmation, document request list | `profit-auditor:new-client` pattern |
| `/ingest` | S1–S3 | `xlsx`, `pdf` skills |
| `/classify` | S4–S6, research included | — |
| `/reconcile` | S8 | `finance:reconciliation` method |
| `/questions` | Build and render the clarification list (all formats) | `xlsx`, `pdf`, Gmail connector |
| `/import-answers` | S10 | — |
| `/close` | S11–S12 | `finance:journal-entry` |
| `/financials <period>` | S13 package | `finance:financial-statements` formats, `durazo-letterhead` branding |
| `/kb-review` | Firm approves, edits or rejects proposed rulings before promotion to firm-wide; commits to GitHub | — |
| `/run-all` | Runs everything start to finish, pausing only for questions and gate failures | — |

**Technology:**
- Python 3.11+
- `decimal`
- SQLite: the single-file database inside each client folder
- `pdfplumber`: PDF statements
- OFX/QFX bank files: the engine's own parser (`engine/ledger/intake/ofx.py`). `ofxparse` was dropped in Phase 1 because it converts posting dates to UTC, which can move a transaction to the next or previous day, and so into the wrong month.
- `openpyxl`: Excel
- `rapidfuzz` (MIT license): fuzzy vendor matching
- `reportlab`: PDFs (pure Python, works offline)
- `pyyaml`

No copyleft code (GPL/AGPL) is embedded, since those licenses can require releasing the agent's own code.

---

## 14. Testing and acceptance

- **Unit tests:** parsers (one test case per bank and POS format), normalizer, double-entry math, every QC gate, loan math, sales clearing.
- **Pilot (Atlas Heavy Hauling):** no hand-prepared financials exist (firm, 2026-12-03). Accuracy is measured from firm corrections in the 100% Stage 1 review: accuracy = postings left unchanged ÷ postings reviewed, by count and by dollars (Decision 25, amended). Statement-level checks rely on the QC gates (§11). Reviewing the agent's answer first tends to overstate agreement, so treat the pilot figure as an upper bound.

**Acceptance criteria for go-live**

| Measure | Target |
|---|---|
| Statement line items vs. answer key | Each within $1, or an explained difference that the firm agrees is an improvement |
| Classification accuracy, auto-post band | ≥ 98% by count and by dollars |
| Questions asked | ≤ 1 per 25 transactions after the first period (measured, not promised) |
| QC gates | All gates pass |
| Report visual review | Approved by the firm |

---

## 15. Build plan

| Phase | Deliverable | Firm involvement |
|---|---|---|
| 0 | Repo, plugin skeleton, master chart of accounts with tax-line maps (verified against current forms) | Approve chart of accounts |
| 1 | Intake + tie-out + normalize + dedupe on Atlas data | Provide files |
| 2 | Classification order + research + ruling store | Review first proposed rulings |
| 3 | Reconciliation modules (loans, sales, payroll) + QC gates | Supply loan balances |
| 4 | Clarification list round trip | Answer pilot questions |
| 5 | Reports + branding | Visual sign-off |
| 6 | Pilot comparison vs. answer key, calibration | Review variances |
| 7 | Runbook; go-live on the next client | — |

---

## 16. Open items (needed from the firm)
1. **GitHub:** create the private repo and connect GitHub to Claude (setup steps provided separately).
2. **Atlas Heavy Hauling files:** connect the Desktop folder, or upload the files to this session.
3. **Operating system** of the firm computer (Windows or macOS), for the local install of the Python engine.
4. **Letterhead 2026 PDF**, for the crest on the cover page.
5. **Firm review of the master chart of accounts** (Phase 0).
