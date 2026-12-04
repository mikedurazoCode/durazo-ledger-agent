"""Ruling store (ARCHITECTURE §6.2, §7.1).

A ruling is one saved decision: which lines it matches and which account they post to.

Where rulings live:
- ``knowledge/vendors/rulings.jsonl``: firm-wide and industry rulings only (vendor-level
  facts, no client data). The store refuses client-scope rulings.
- ``<client>/.ledger/rulings.jsonl``: client rulings, plus the firm/industry rulings the
  agent *proposed* while working on that client. They move to the knowledge store only
  after the firm approves them (/kb-review).

Time: a ruling applies to lines dated on or after ``effective_from``. A ruling another one
supersedes keeps applying to dates before the successor's ``effective_from`` (rulings
apply going forward; ARCHITECTURE §7.1).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Iterable

from ledger.normalize.checks import fold
from ledger.normalize.vendor import Normalized

__all__ = ["Ruling", "RulingStore", "SCOPES_FIRMWIDE", "load_store"]

_SCOPE = re.compile(r"^(firm|client|industry:\d{2,6})$")
_STATUS = ("proposed", "active", "superseded")
_BASIS = ("researched", "client_answer", "firm_approved")
_MATCH_KEYS = ("vendor_norm", "rail", "direction", "amount_range", "processor", "check_memo")
SCOPES_FIRMWIDE = ("firm", "industry")


def _dec(x) -> Decimal | None:
    if x is None:
        return None
    if isinstance(x, float):
        raise TypeError("floats are not allowed in rulings; write amounts and scores as strings")
    return Decimal(str(x))


@dataclass(frozen=True)
class Ruling:
    ruling_id: str
    scope: str
    match: dict
    account: int
    confidence_basis: str
    created_by: str
    effective_from: dt.date
    status: str
    evidence: tuple = ()
    supersedes: str | None = None
    identity: Decimal | None = None      # research only: identity confidence (§7.3)
    purpose: Decimal | None = None       # research only: purpose confidence (§7.3)
    note: str = ""
    split: object = None

    # ---------------------------------------------------------------- construction
    @classmethod
    def from_dict(cls, d: dict) -> "Ruling":
        missing = {"ruling_id", "scope", "match", "result", "confidence_basis", "created_by",
                   "effective_from", "status"} - d.keys()
        if missing:
            raise ValueError(f"ruling {d.get('ruling_id')}: missing {sorted(missing)}")
        rid = d["ruling_id"]
        if not _SCOPE.match(d["scope"]):
            raise ValueError(f"ruling {rid}: bad scope {d['scope']!r}")
        if d["status"] not in _STATUS:
            raise ValueError(f"ruling {rid}: bad status {d['status']!r}")
        if d["confidence_basis"] not in _BASIS:
            raise ValueError(f"ruling {rid}: bad confidence_basis {d['confidence_basis']!r}")
        m = dict(d["match"])
        bad = set(m) - set(_MATCH_KEYS)
        if bad:
            raise ValueError(f"ruling {rid}: unknown match keys {sorted(bad)}")
        if not m.get("vendor_norm"):
            raise ValueError(f"ruling {rid}: match.vendor_norm is required")
        if isinstance(m["vendor_norm"], str):
            m["vendor_norm"] = [m["vendor_norm"]]
        m["vendor_norm"] = tuple(v.upper() for v in m["vendor_norm"])
        if m.get("direction") not in (None, "in", "out"):
            raise ValueError(f"ruling {rid}: direction must be in/out")
        if m.get("check_memo") is not None:
            cm = m["check_memo"]
            cm = [cm] if isinstance(cm, str) else list(cm)
            if not cm or not all(isinstance(x, str) and x.strip() for x in cm):
                raise ValueError(f"ruling {rid}: check_memo must be non-empty text")
            m["check_memo"] = tuple(fold(x) for x in cm)
        if m.get("amount_range") is not None:
            lo, hi = (_dec(x) for x in m["amount_range"])
            if lo is not None and hi is not None and lo > hi:
                raise ValueError(f"ruling {rid}: amount_range low > high")
            m["amount_range"] = (lo, hi)
        acct = d["result"].get("account")
        acct = int(str(acct).split("-")[0]) if acct is not None else None
        if acct is None:
            raise ValueError(f"ruling {rid}: result.account is required")
        r = cls(ruling_id=rid, scope=d["scope"], match=m, account=acct,
                confidence_basis=d["confidence_basis"], created_by=d["created_by"],
                effective_from=dt.date.fromisoformat(str(d["effective_from"])), status=d["status"],
                evidence=tuple(d.get("evidence") or ()), supersedes=d.get("supersedes"),
                identity=_dec(d.get("identity")), purpose=_dec(d.get("purpose")),
                note=d.get("note", ""), split=d["result"].get("split"))
        if r.confidence_basis == "researched":
            for k in ("identity", "purpose"):
                v = getattr(r, k)
                if v is None or not (Decimal(0) <= v <= Decimal(1)):
                    raise ValueError(f"ruling {rid}: researched ruling needs {k} in [0, 1]")
        return r

    def to_dict(self) -> dict:
        m = dict(self.match)
        m["vendor_norm"] = list(m["vendor_norm"]) if len(m["vendor_norm"]) > 1 else m["vendor_norm"][0]
        if m.get("amount_range") is not None:
            m["amount_range"] = [None if x is None else str(x) for x in m["amount_range"]]
        if m.get("check_memo") is not None:
            m["check_memo"] = list(m["check_memo"])
        d = {"ruling_id": self.ruling_id, "scope": self.scope, "match": m,
             "result": {"account": self.account, "split": self.split},
             "confidence_basis": self.confidence_basis, "evidence": list(self.evidence),
             "created_by": self.created_by, "effective_from": self.effective_from.isoformat(),
             "status": self.status, "supersedes": self.supersedes}
        if self.identity is not None:
            d["identity"] = str(self.identity)
        if self.purpose is not None:
            d["purpose"] = str(self.purpose)
        if self.note:
            d["note"] = self.note
        return d

    # ---------------------------------------------------------------- matching
    @property
    def scope_kind(self) -> str:
        return self.scope.split(":")[0]

    @property
    def specificity(self) -> int:
        """More constraints = more specific. Payment-method / amount / check-memo rules beat
        name-only."""
        return sum(1 for k in ("rail", "direction", "amount_range", "processor", "check_memo")
                   if self.match.get(k))

    def matches_except_vendor(self, n: Normalized) -> bool:
        m = self.match
        if m.get("rail") and m["rail"] != n.rail:
            return False
        if m.get("direction") and m["direction"] != n.direction:
            return False
        if m.get("processor") and m["processor"] != n.processor:
            return False
        if m.get("check_memo"):
            # memo written on the check (check register); any listed phrase, accents ignored
            memo = n.detail("check_memo") or ""
            if not any(x in memo for x in m["check_memo"]):
                return False
        if m.get("amount_range"):
            lo, hi = m["amount_range"]
            a = abs(n.txn.amount)
            if (lo is not None and a < lo) or (hi is not None and a > hi):
                return False
        return n.txn.date_posted >= self.effective_from

    def matches(self, n: Normalized) -> bool:
        return n.vendor_norm in self.match["vendor_norm"] and self.matches_except_vendor(n)


@dataclass
class RulingStore:
    path: Path | None
    rulings: list[Ruling] = field(default_factory=list)
    firmwide_only: bool = False
    prefix: str = "R"

    def __post_init__(self):
        seen = set()
        for r in self.rulings:
            self._check(r, seen)

    def _check(self, r: Ruling, seen: set) -> None:
        if r.ruling_id in seen:
            raise ValueError(f"duplicate ruling id {r.ruling_id}")
        seen.add(r.ruling_id)
        if self.firmwide_only and r.scope_kind not in SCOPES_FIRMWIDE:
            raise ValueError(f"{r.ruling_id}: the firm-wide store holds firm/industry rulings only")

    def next_id(self) -> str:
        nums = [int(r.ruling_id.split("-")[-1]) for r in self.rulings
                if r.ruling_id.startswith(self.prefix + "-")]
        return f"{self.prefix}-{(max(nums) + 1 if nums else 1):06d}"

    def add(self, r: Ruling) -> Ruling:
        self._check(r, {x.ruling_id for x in self.rulings})
        if r.supersedes and r.supersedes not in {x.ruling_id for x in self.rulings}:
            raise ValueError(f"{r.ruling_id}: supersedes unknown ruling {r.supersedes}")
        self.rulings.append(r)
        return r

    def save(self) -> None:
        if self.path is None:
            raise ValueError("store has no path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r.to_dict(), ensure_ascii=False, sort_keys=True) + "\n"
                               for r in self.rulings), encoding="utf-8")
        tmp.replace(self.path)

    def in_force(self, on: dt.date) -> list[Ruling]:
        """Rulings that apply to a line dated `on` (status proposed or active, or superseded
        only by a successor that is not yet effective on that date)."""
        successors: dict[str, list[Ruling]] = {}
        for r in self.rulings:
            if r.supersedes and r.status != "superseded":
                successors.setdefault(r.supersedes, []).append(r)
        out = []
        for r in self.rulings:
            if r.effective_from > on:
                continue
            succ = successors.get(r.ruling_id, [])
            if any(s.effective_from <= on for s in succ):
                continue
            if r.status == "superseded" and not succ:
                continue                  # superseded with no successor on file: never guess
            out.append(r)
        return out


def load_store(path: str | Path, firmwide_only: bool = False, prefix: str = "R") -> RulingStore:
    p = Path(path)
    rulings: list[Ruling] = []
    if p.exists():
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                try:
                    rulings.append(Ruling.from_dict(json.loads(line, parse_float=Decimal)))
                except (ValueError, TypeError) as e:
                    raise ValueError(f"{p.name} line {i}: {e}") from None
    return RulingStore(p, rulings, firmwide_only, prefix)
