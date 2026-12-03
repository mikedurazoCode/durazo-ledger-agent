"""Duplicate removal across overlapping downloads (pipeline stage S2).

Lines inside one file are never treated as duplicates of each other: the bank
listed each one, and two identical purchases on the same day are both real.
Duplicates only arise when files overlap (re-downloads, overlapping date ranges).

Match order between two files of the same account:
1. the bank's transaction ID (FITID), when both lines have one;
2. fallback key: same amount, same cleaned vendor, posting dates within
   ``window_days`` (default 3), matched one-to-one. Fallback matches are listed
   for review because banks sometimes re-issue IDs (RESEARCH_FINDINGS).

Lines that disappear from a newer file that covers their dates are reported:
the bank may have reversed or re-keyed them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .vendor import Normalized

__all__ = ["DedupeReport", "merge_downloads"]


@dataclass
class DedupeReport:
    kept: list[Normalized] = field(default_factory=list)
    dropped_exact: list[tuple[Normalized, Normalized]] = field(default_factory=list)     # (dropped, kept)
    dropped_fallback: list[tuple[Normalized, Normalized]] = field(default_factory=list)  # review these
    missing_from_newer: list[Normalized] = field(default_factory=list)                   # review these
    fitid_conflicts: list[tuple[Normalized, Normalized]] = field(default_factory=list)   # same ID, different amount

    @property
    def needs_review(self) -> bool:
        return bool(self.dropped_fallback or self.missing_from_newer or self.fitid_conflicts)


def _fallback_key(n: Normalized):
    return (n.txn.amount, n.vendor_norm)


def merge_downloads(files: list[list[Normalized]], window_days: int = 3) -> DedupeReport:
    """Merge downloads of ONE account, newest last. The newest file's lines are kept as-is;
    older lines are kept only when the newer files do not already contain them."""
    if not files:
        return DedupeReport()
    accounts = {n.txn.account_ref for f in files for n in f}
    if len(accounts) > 1:
        raise ValueError(f"merge_downloads takes one account at a time, got {sorted(accounts)}")

    report = DedupeReport()
    kept: list[Normalized] = list(files[-1])
    for older in reversed(files[:-1]):
        newer_dates = [n.txn.date_posted for n in kept]
        lo, hi = (min(newer_dates), max(newer_dates)) if newer_dates else (None, None)
        by_fitid = {n.txn.fitid: n for n in kept if n.txn.fitid}
        matched: set[int] = set()                            # ids of newer lines already claimed
        remaining = []
        # Pass 1: bank transaction ID.
        for o in older:
            match = by_fitid.get(o.txn.fitid) if o.txn.fitid else None
            if match is not None and id(match) not in matched:
                if match.txn.amount == o.txn.amount:
                    report.dropped_exact.append((o, match))
                    matched.add(id(match))
                    continue
                report.fitid_conflicts.append((o, match))    # same ID, different amount
            remaining.append(o)
        # Pass 2: fallback key, one-to-one, against newer lines not yet claimed
        # (covers re-issued IDs and lines without IDs).
        additions = []
        for o in remaining:
            cands = [k for k in kept if id(k) not in matched
                     and _fallback_key(k) == _fallback_key(o)
                     and abs((k.txn.date_posted - o.txn.date_posted).days) <= window_days]
            if cands:
                best = min(cands, key=lambda k: abs((k.txn.date_posted - o.txn.date_posted).days))
                matched.add(id(best))
                report.dropped_fallback.append((o, best))
                continue
            if lo is not None and lo <= o.txn.date_posted <= hi:
                report.missing_from_newer.append(o)          # inside the newer file's range
            additions.append(o)                              # kept: no evidence it is a duplicate
        kept = additions + kept
    report.kept = sorted(kept, key=lambda n: (n.txn.date_posted, n.txn.source_sha256,
                                              n.txn.source_index))
    return report
