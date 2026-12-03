"""Pair movements between the client's own accounts (pipeline stage S3, ARCHITECTURE §7).

A transfer out of one account should appear as the same amount into another of
the client's accounts within ``window_days`` (default 5). Pairs post to
Transfers Clearing and net to zero; they are never income or expense.

Share hints in the memo ("To Share 50") narrow the match to that account.
Whatever does not pair is classified, never guessed:
- ``owner_account``   the counterpart is an owner's personal account named by the firm
                      (Schedule C: out = owner draw, in = owner contribution);
- ``other_member``    sent to / received from another person's account at the institution;
- ``partner_missing`` the named account is the client's, but no matching line was found;
- ``unknown_account`` the named account is not on file: request it (Decision 15);
- ``no_counterpart``  no hint and no amount match: goes to the question list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

from ledger.normalize.vendor import Normalized

__all__ = ["TransferPair", "Unpaired", "TransferReport", "pair_transfers", "share_resolver"]


@dataclass(frozen=True)
class TransferPair:
    out: Normalized
    inn: Normalized
    day_gap: int
    by_hint: bool                 # a share hint confirmed at least one side


@dataclass(frozen=True)
class Unpaired:
    line: Normalized
    reason: str                   # owner_account | other_member | partner_missing | unknown_account | no_counterpart
    counterpart: str | None       # account ref, owner account label or member name, when known


@dataclass
class TransferReport:
    pairs: list[TransferPair] = field(default_factory=list)
    unpaired: list[Unpaired] = field(default_factory=list)

    def by_reason(self) -> dict[str, list[Unpaired]]:
        out: dict[str, list[Unpaired]] = {}
        for u in self.unpaired:
            out.setdefault(u.reason, []).append(u)
        return out


def share_resolver(account_refs: Iterable[str]) -> Callable[[str], str | None]:
    """Map a share number from a memo ("50") to the one account ref ending in "-S0050"."""
    refs = list(account_refs)

    def resolve(share: str) -> str | None:
        suffix = f"-S{int(share):04d}"
        hits = [r for r in refs if r.endswith(suffix)]
        return hits[0] if len(hits) == 1 else None
    return resolve


def pair_transfers(lines: Iterable[Normalized], account_refs: Iterable[str],
                   owner_shares: dict[str, str] | None = None,
                   window_days: int = 5,
                   resolver: Callable[[str], str | None] | None = None) -> TransferReport:
    """Pair rail=='transfer' lines across the given client accounts.

    owner_shares: share number -> label for the owner's personal accounts (e.g. {"52": "Share 52"}).
    Pairs are chosen globally by smallest day gap, then hint-confirmed first, one-to-one.
    """
    accounts = set(account_refs)
    owner_shares = {str(int(k)): v for k, v in (owner_shares or {}).items()}
    resolve = resolver or share_resolver(accounts)
    xfers = [n for n in lines if n.rail == "transfer" and n.txn.account_ref in accounts]

    def share_of(n: Normalized) -> str | None:
        s = n.detail("share")
        return str(int(s)) if s is not None else None

    def pairable(n: Normalized) -> bool:
        return not n.detail("member_name") and share_of(n) not in owner_shares

    def hint_account(n: Normalized) -> str | None:
        s = share_of(n)
        return resolve(s) if s is not None and not n.detail("member_name") else None

    outs = [n for n in xfers if n.txn.amount < 0 and pairable(n)]
    ins = [n for n in xfers if n.txn.amount > 0 and pairable(n)]
    candidates = []
    for o in outs:
        ho = hint_account(o)
        for i in ins:
            if i.txn.account_ref == o.txn.account_ref or i.txn.amount != -o.txn.amount:
                continue
            gap = abs((i.txn.date_posted - o.txn.date_posted).days)
            if gap > window_days:
                continue
            hi = hint_account(i)
            if ho is not None and ho != i.txn.account_ref:
                continue          # memo says the money went elsewhere
            if hi is not None and hi != o.txn.account_ref:
                continue          # memo says the money came from elsewhere
            by_hint = (ho is not None) or (hi is not None)
            candidates.append(((gap, not by_hint, o.txn.date_posted, o.txn.txn_id, i.txn.txn_id),
                               o, i, by_hint))

    report = TransferReport()
    used: set[str] = set()
    for key, o, i, by_hint in sorted(candidates, key=lambda c: c[0]):
        if o.txn.txn_id in used or i.txn.txn_id in used:
            continue
        used.update((o.txn.txn_id, i.txn.txn_id))
        report.pairs.append(TransferPair(o, i, key[0], by_hint))

    for n in xfers:
        if n.txn.txn_id in used:
            continue
        share, member = share_of(n), n.detail("member_name")
        if member:
            report.unpaired.append(Unpaired(n, "other_member", member))
        elif share is not None and share in owner_shares:
            report.unpaired.append(Unpaired(n, "owner_account", owner_shares[share]))
        elif share is not None and resolve(share) is not None:
            report.unpaired.append(Unpaired(n, "partner_missing", resolve(share)))
        elif share is not None:
            report.unpaired.append(Unpaired(n, "unknown_account", f"Share {share}"))
        else:
            report.unpaired.append(Unpaired(n, "no_counterpart", None))
    report.pairs.sort(key=lambda p: (p.out.txn.date_posted, p.out.txn.txn_id))
    return report
