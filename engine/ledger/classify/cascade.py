"""Classification order (ARCHITECTURE §7.1, stages S4-S6). First match wins.

1. Structural: transfer pairs, the owner's personal account, bank dividends and bank fees.
   A check whose payee came from the check register (ledger.normalize.checks) is no longer
   a hard route: it goes through the vendor levels below under the payee's name.
   Hard routes (checks without payee, ATM/cash, unpaired transfers, disputes, bank
   adjustments, unidentified deposits, unrecognized lines) become questions here:
   they are never classified by research (§7.2, S4). The client's answer resolves one:
   an active client ruling written for that rail with the exact name (member transfers,
   ATM/cash, disputes, adjustments, deposits; never checks without payee or unrecognized
   lines, whose names are generic).
2. Client ruling, status active (exact vendor; then fuzzy token_set_ratio >= 92).
3. Industry ruling for the client's NAICS (active = firm-approved).
4. Firm-wide ruling (active).
5. Learned pattern: >= 3 consistent prior entries for the vendor in the client's history.
6. Research: a *proposed* ruling, any scope (applies within the confidence bands, §7.4).
7. Question.

Within one level, the most specific ruling wins (payment method / direction / amount beat
name only). Two equally specific rulings that disagree are a conflict: question, never a pick.
"""
from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable

from rapidfuzz import fuzz

from ledger.ledger.accounts import Chart
from ledger.normalize.vendor import Normalized
from ledger.recon.transfers import TransferReport

from .confidence import Score, score
from .multi_purpose import MultiPurpose
from .rulings import Ruling, RulingStore

__all__ = ["ClientContext", "Classification", "HistoryEntry", "classify_all", "FUZZY_MIN"]

FUZZY_MIN = 92
LEARNED_MIN = 3
OUTLIER_MIN_PEERS = 5

# Owner money by entity (§8.4). Entities other than Schedule C need the firm's per-client
# choice (e.g. 1120-S distribution vs. shareholder loan), so they become questions for now.
OWNER_ACCOUNTS = {"sch_c": {"out": 3020, "in": 3010}}
STRUCTURAL_RAIL = {"interest": 7000, "fee": 6050}
HARD_ROUTE_RAIL = {
    "check": "check_no_payee", "atm": "atm_withdrawal", "cash": "cash_withdrawal",
    "dispute": "card_dispute", "adjustment": "bank_adjustment",
    "deposit": "deposit_unidentified", "unknown": "unrecognized_line",
}
ANSWER_PER_ITEM = ("check", "unknown")    # hard routes a client ruling by name never resolves


@dataclass(frozen=True)
class ClientContext:
    chart: Chart
    owner_shares: dict[str, str] = field(default_factory=dict)

    @property
    def entity_key(self) -> str:
        return self.chart.entity_key

    @property
    def naics(self) -> str | None:
        return self.chart.naics


@dataclass(frozen=True)
class HistoryEntry:
    """A posting the firm approved in an earlier period (learned patterns, first-time check)."""
    vendor_norm: str
    rail: str
    direction: str
    account: int
    date: dt.date


@dataclass(frozen=True)
class Classification:
    line: Normalized
    account: int | None
    source: str                    # structural | client | industry | firm | learned | research | question
    reason: str                    # rule that fired, or why it is a question
    ruling_id: str | None = None
    score: Score | None = None
    suggested: int | None = None   # account a ruling proposed when confidence was too low to post

    @property
    def band(self) -> str:
        return "question" if self.account is None else self.score.band

    @property
    def group(self) -> tuple:
        """Question grouping (§10): one question per vendor, payment method and direction."""
        n = self.line
        return (self.reason, n.vendor_norm, n.processor, n.rail, n.direction)


def _naics_ok(scope: str, naics: str | None) -> bool:
    code = scope.split(":", 1)[1]
    return bool(naics) and (naics.startswith(code) or code.startswith(naics))


def _pick(cands: list[Ruling]) -> tuple[Ruling | None, bool]:
    """Most specific ruling; (None, True) when the most specific ones disagree."""
    if not cands:
        return None, False
    top = max(r.specificity for r in cands)
    best = [r for r in cands if r.specificity == top]
    if len({r.account for r in best}) > 1:
        return None, True
    best.sort(key=lambda r: (r.effective_from, r.ruling_id))
    return best[-1], False         # newest of the agreeing rulings, for the audit trail


def _fuzzy(vendor: str, r: Ruling) -> int:
    return max(int(fuzz.token_set_ratio(vendor, v)) for v in r.match["vendor_norm"])


def classify_all(lines: Iterable[Normalized], ctx: ClientContext, transfers: TransferReport,
                 client_store: RulingStore, firm_store: RulingStore, multi: MultiPurpose,
                 history: Iterable[HistoryEntry] = ()) -> list[Classification]:
    lines = sorted(lines, key=lambda n: (n.txn.date_posted, n.txn.txn_id))
    history = list(history)
    paired = {p.out.txn.txn_id for p in transfers.pairs} | {p.inn.txn.txn_id for p in transfers.pairs}
    unpaired = {u.line.txn.txn_id: u for u in transfers.unpaired}

    # first appearance of each vendor for this client (no earlier history, earliest line)
    seen_before = {h.vendor_norm for h in history}
    first_line: dict[str, str] = {}
    for n in lines:
        if n.vendor_norm and n.vendor_norm not in seen_before and n.vendor_norm not in first_line:
            first_line[n.vendor_norm] = n.txn.txn_id
    # peers for the 3-sigma test: same vendor and direction, this run plus history-free
    peers: dict[tuple, list[tuple[str, Decimal]]] = {}
    for n in lines:
        peers.setdefault((n.vendor_norm, n.direction), []).append((n.txn.txn_id, abs(n.txn.amount)))

    def outlier(n: Normalized) -> bool:
        others = [a for t, a in peers[(n.vendor_norm, n.direction)] if t != n.txn.txn_id]
        if len(others) < OUTLIER_MIN_PEERS:
            return False
        sd = statistics.stdev(others)
        # zero spread: any different amount is beyond 3 sigma
        return abs(abs(n.txn.amount) - statistics.mean(others)) > 3 * sd

    def finish(n, account, source, reason, rid=None, kind=None, r=None) -> Classification:
        if account is not None and account not in ctx.chart:
            return Classification(n, None, "question", f"ruling_account_not_in_chart:{account}", rid)
        sc = score(kind or source, amount=n.txn.amount,
                   identity=r.identity if r is not None else None,
                   purpose=r.purpose if r is not None else None,
                   multi_purpose=multi.match(n.vendor_norm) is not None,
                   outlier=(kind != "structural" and outlier(n)),
                   first_time=(kind != "structural" and first_line.get(n.vendor_norm) == n.txn.txn_id))
        if sc.band == "question":
            return Classification(n, None, "question", f"low_confidence:{reason}", rid, sc, account)
        return Classification(n, account, source, reason, rid, sc)

    def firm_answer(n: Normalized, reason: str) -> Classification | None:
        """Hard routes and member transfers are answered by the client, never by research:
        only an active client ruling written for the line's rail, with the exact vendor
        name, resolves one. None = no answer on file."""
        if not n.vendor_norm:
            return None
        r, conflict = _pick([r for r in client_store.in_force(n.txn.date_posted)
                             if r.scope_kind == "client" and r.status != "proposed"
                             and r.match.get("rail") == n.rail and r.matches(n)])
        if conflict:
            return Classification(n, None, "question", "ruling_conflict:client")
        if r is not None:
            return finish(n, r.account, "client", f"client_answer:{reason}", r.ruling_id,
                          "client_exact")
        return None

    out: list[Classification] = []
    for n in lines:
        tid = n.txn.txn_id
        # ---- 1. structural
        if tid in paired:
            out.append(finish(n, 1210, "structural", "transfer_pair", kind="structural"))
            continue
        if n.rail == "transfer":
            u = unpaired.get(tid)
            if u is not None and u.reason == "owner_account":
                acct = OWNER_ACCOUNTS.get(ctx.entity_key, {}).get(n.direction)
                if acct is not None:
                    out.append(finish(n, acct, "structural", f"owner_account_{n.direction}",
                                      kind="structural"))
                else:
                    out.append(Classification(n, None, "question", "owner_money_entity_choice"))
                continue
            if u is not None and u.reason == "other_member":
                c = firm_answer(n, "transfer_other_member")
                if c is not None:
                    out.append(c)
                    continue
            out.append(Classification(n, None, "question",
                                      f"transfer_{u.reason if u else 'not_in_report'}"))
            continue
        if n.rail in STRUCTURAL_RAIL:
            out.append(finish(n, STRUCTURAL_RAIL[n.rail], "structural", f"rail_{n.rail}",
                              kind="structural"))
            continue
        if n.rail in HARD_ROUTE_RAIL and not (n.rail == "check" and n.detail("payee")):
            # Checks without payee and unrecognized lines carry a generic name ("CHECK"), so a
            # name rule would sweep all of them: those always need a per-item answer.
            c = None if n.rail in ANSWER_PER_ITEM else firm_answer(n, HARD_ROUTE_RAIL[n.rail])
            out.append(c if c is not None else
                       Classification(n, None, "question", HARD_ROUTE_RAIL[n.rail]))
            continue
        if not n.vendor_norm:
            out.append(Classification(n, None, "question", "no_vendor_name"))
            continue

        d = n.txn.date_posted
        # Level 2 is the client's own decisions (active). A client-scope ruling the agent
        # proposed (status proposed) is research: it is scored at level 6, never as 0.98.
        client_rulings = [r for r in client_store.in_force(d)
                          if r.scope_kind == "client" and r.status != "proposed"]
        proposed = [r for r in client_store.in_force(d) + firm_store.in_force(d)
                    if r.status == "proposed"]
        active_fw = [r for r in firm_store.in_force(d) if r.status != "proposed"]

        # ---- 2. client ruling: exact, then fuzzy
        r, conflict = _pick([r for r in client_rulings if r.matches(n)])
        if conflict:
            out.append(Classification(n, None, "question", "ruling_conflict:client"))
            continue
        if r is not None:
            out.append(finish(n, r.account, "client", "client_ruling", r.ruling_id, "client_exact"))
            continue
        r, conflict = _pick([r for r in client_rulings
                             if r.matches_except_vendor(n) and _fuzzy(n.vendor_norm, r) >= FUZZY_MIN])
        if conflict:
            out.append(Classification(n, None, "question", "ruling_conflict:client_fuzzy"))
            continue
        if r is not None:
            out.append(finish(n, r.account, "client", "client_ruling_fuzzy", r.ruling_id, "client_fuzzy"))
            continue

        # ---- 3./4. industry, then firm (active = firm-approved)
        done = False
        for kind, pool in (("industry", [r for r in active_fw if r.scope_kind == "industry"
                                         and _naics_ok(r.scope, ctx.naics)]),
                           ("firm", [r for r in active_fw if r.scope_kind == "firm"])):
            r, conflict = _pick([r for r in pool if r.matches(n)])
            if conflict:
                out.append(Classification(n, None, "question", f"ruling_conflict:{kind}"))
                done = True
                break
            if r is not None:
                out.append(finish(n, r.account, kind, f"{kind}_ruling", r.ruling_id, kind))
                done = True
                break
        if done:
            continue

        # ---- 5. learned pattern from approved history
        hist = [h for h in history if h.rail == n.rail and h.direction == n.direction
                and h.date < d and fuzz.token_set_ratio(n.vendor_norm, h.vendor_norm) >= FUZZY_MIN]
        if len(hist) >= LEARNED_MIN and len({h.account for h in hist}) == 1:
            out.append(finish(n, hist[0].account, "learned", "learned_pattern", kind="learned"))
            continue

        # ---- 6. research (proposed rulings)
        pool = [r for r in proposed
                if r.scope_kind in ("firm", "client") or _naics_ok(r.scope, ctx.naics)]
        r, conflict = _pick([r for r in pool if r.matches(n)])
        if conflict:
            out.append(Classification(n, None, "question", "ruling_conflict:research"))
            continue
        if r is not None:
            out.append(finish(n, r.account, "research", "proposed_ruling", r.ruling_id, "research", r))
            continue

        # ---- 7. question
        out.append(Classification(n, None, "question", "no_ruling"))
    return out
