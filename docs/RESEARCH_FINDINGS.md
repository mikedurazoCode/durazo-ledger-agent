# Research: existing AI bookkeeping agents & tools (2026-12-03)

Verification note: vendor sites and GitHub could not be fetched directly from this environment. Product claims come from search extracts of the vendors' own pages. Accuracy percentages are vendor marketing, not independently verified. Licenses confirmed via PyPI/project docs except where marked "unverified".

## What the market does (and what we adopt)
| Source | Practice | Adopt |
|---|---|---|
| Digits | Confidence score per transaction; AI drafts client questions, accountant edits before sending; answers + Q&A trail written back and used for learning | Yes. Matches decisions 12 & 20 |
| Docyt | Shared vendor network + per-client coding; nightly POS revenue reconciliation per processor | Yes. Firm knowledge base + client overrides; deposits-to-sales reconciliation |
| Puzzle | Reasoning trail on every entry; some vendors never auto-categorized; flags one descriptor mapped to two vendors | Yes |
| Botkeeper | Confidence bands; hold low-confidence items before posting | Yes (our 90/70) |
| Xero JAX | Rule -> Match -> Memory order; "what the AI did" audit page; per-account automation on/off | Yes |
| Dext | Documented rule precedence; rules apply going forward only | Yes |
| QuickBooks bank rules | "Auto-add" with no review causes wrong posts (forum complaints) | Avoid |
| Firefly III | Rule actions that fail are not reported | Avoid: log every rule firing and failure |
| ledger-autosync / beancount-import | Deduplicate on bank ID; banks can change IDs later; a cleared entry may match only an uncleared one | Bank ID + fallback key (date +/- days, amount, vendor) |

## Pitfalls to hard-route (never auto-classify by vendor alone)
Transfers between the client's own accounts; credit card payments; owner contributions booked as revenue; owner draws on cards; whole loan payments expensed (no principal/interest split); MCA proceeds booked as income; ACH deposits matched to the wrong customer.

## Vendor normalization
- Keep three fields: the raw descriptor, the normalized vendor name, and the payment rail.
- Strip processor prefixes: SQ * (Square), TST* (Toast), PP*/PAYPAL * (PayPal), SP * (Shopify), AMZN Mktp, GOOGLE *. Also strip store numbers, reference IDs, city/state.
- Descriptors are often truncated, so match fuzzily against known vendors.
- A bare processor name ("SQ *" with no merchant) goes to a person.

## Sales deposits (Toast guidance)
Run through a clearing account: gross payments - fees - refunds/chargebacks - holdbacks = deposit. Match within a settlement window of several days and across batched payouts. The clearing account should net to about zero.

## Review cadence
Practitioner advice: review 100% of transactions in month 1, then step down to sampling as measured accuracy per client proves out.

## Reusable components
- RapidFuzz (MIT): fuzzy vendor matching. Embed.
- smart_importer (MIT): reference design for learning from the existing ledger.
- hledger CSV rules (GPL-3.0+): copy the readable `if pattern -> account` concept only, not the code.
- Firefly III (AGPL-3.0), beancount-import (GPL-2.0), ledger-autosync (GPL-3.0): ideas only. Do not embed code (copyleft).
- Unverified licenses: Actual Budget, cleanco, davidfowl/tally.
