# Durazo Ledger Agent

A Claude plugin with a Python engine that turns a client's bank, credit card, loan, payroll and sales records into review-ready financial statements. It learns vendor classifications over time.

Prepared statements carry the legend: *"Prepared from client records; not audited, reviewed or compiled."*

## Documents
- [Architecture specification](docs/ARCHITECTURE.md): approved 2026-12-03
- [Design decisions](docs/DESIGN_DECISIONS.md): 26 confirmed decisions
- [Research findings](docs/RESEARCH_FINDINGS.md): what we adopted from existing tools

## Layout
| Path | Contents |
|---|---|
| `.claude-plugin/` | Plugin manifest |
| `skills/`, `commands/` | Agent instructions (Phase 1+) |
| `engine/ledger/` | Python package. All math is done here, in Decimal |
| `knowledge/coa/` | Master chart of accounts, tax-line maps, industry overlays |
| `knowledge/vendors/` | Firm-wide vendor rulings (**no client data**) |
| `knowledge/rules/` | Processor-prefix rules |
| `tests/` | Unit tests and anonymized test cases |

## Confidentiality
Client files never enter this repository. They live in the client's folder on the firm computer. `.gitignore` blocks statements, spreadsheets and ledgers by default.

## Status
Phase 0 in progress. Chart of accounts draft awaiting firm review. Tax-line maps for 1120-S, 1065 and 1120 are pending verification against the official IRS forms.
