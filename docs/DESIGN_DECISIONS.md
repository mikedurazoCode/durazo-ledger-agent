# Bookkeeping & Financial Statements Agent — Design Decisions

Firm: Durazo & Associates — confirmed 2026-12-03

| # | Topic | Decision |
|---|-------|----------|
| 1 | Sign-off / legend | Professional Service Firm. Legend on every page: "Prepared from client records; not audited, reviewed or compiled." |
| 2 | Branding | Full Durazo & Associates branding: cover page plus header/footer (gold #5E4A25, Special Elite, crest) |
| 3 | Basis | Set per client; default is modified cash / tax basis. Accrual entries only when the client provides AR, AP or inventory |
| 4 | Entities | Sch C (sole prop / single-member LLC), 1120-S, 1065, 1120. Every account maps to its tax-return line |
| 5 | Chart of accounts | Firm master chart + industry add-ons, mapped to the client's own chart when one exists |
| 6a | Periods | Monthly, Quarterly, Annual, YTD |
| 6b | Comparatives / opening balances | Prior-year column when available. Opening balances from the prior-year BS/TB, else the prior-year return's Sch L |
| 7 | Inputs | All formats (CSV, Excel, PDF, QBO/Xero exports, OFX/QFX). Every statement must tie to its beginning and ending balance before processing |
| 8 | Sales sources | Square, Clover, Toast, Shopify, Amazon, Etsy, Stripe, PayPal, Venmo, Zelle. Gross-up must tie to deposits |
| 9 | Revenue method | Deposits vs. sales report confirmed and saved per client. Deposits are always reconciled to sales when reports exist |
| 10 | Payroll | Request the payroll register; if missing, flag as a clarification |
| 11 | Sales tax | Record the liability; remittances clear it |
| 12 | Confidence | 90%+ auto-post; 70–90% post and flag for review; under 70% goes to the client question list. Research once per unique vendor; save the ruling with sources |
| 13 | Fixed assets | $2,500 de minimis safe harbor; fixed-asset register kept; depreciation left to tax software |
| 14 | Tax-limited items | Separate accounts (50% meals, non-deductible entertainment, penalties). Personal charges booked by entity type |
| 15 | Account coverage | All accounts required; the agent detects unknown accounts from transfers and requests them |
| 16 | Industry | Industry profile (website, NAICS) + benchmark/KPI page |
| 17 | Loans | Term loans, LOCs, SBA/EIDL, vehicle/equipment, MCAs (factor-rate cost), owner/shareholder loans. Beginning/ending balances + statements; amortization cross-check |
| 18 | Clarification list format | Tab-delimited, Excel, branded PDF and email draft. One question per vendor/description |
| 19 | Language | Bilingual; English or Spanish set per client |
| 20 | Who answers | Mike reviews the list before it reaches the client |
| 21 | Platform | Claude plugin (skills) + Python engine. Python does all math and double-entry; the AI never does arithmetic |
| 22 | Storage | Agent + firm knowledge base in a private GitHub repo. Client files on Mike's computer. The firm-wide knowledge base holds no client-identifying data (IRC §7216) |
| 23 | Outputs | Branded PDF + Excel (formulas and drill-down) + QuickBooks import + Xero import + tab-delimited GL |
| 24 | Suspense | Never in final statements; allowed in drafts only |
| 25 | Pilot | Real client + Mike's hand-prepared financials as the answer key. **Amended 2026-12-03:** the Atlas pilot has no hand-prepared financials; accuracy is measured from firm corrections in the 100% Stage 1 review (share of postings left unchanged, by count and by dollars). Known limit: reviewing the agent's answer first tends to overstate agreement. |
| 26 | Repo | New private repo created by Mike |

## Deliverables per engagement
Profit & Loss, Balance Sheet, Statement of Cash Flows, Transactions to Verify, General Ledger by account. Also: loan reconciliations, deposits-to-sales reconciliation, industry KPI page.
