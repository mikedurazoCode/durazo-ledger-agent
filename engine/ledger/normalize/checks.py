"""Check register: payee and memo for checks the bank shows with no payee (ARCHITECTURE §7.2).

A bank line such as ``Draft Withdrawal DRAFT 25`` carries a check number and an amount but no
payee, so it cannot be classified by name. The payee and memo come from the check image (or
the client's check register) and are kept in ``<client>/.ledger/check_register.jsonl``, one
record per check:

    {"account": "S0099", "check_no": "12", "amount": "150.00", "payee": "EXAMPLE PAYEE",
     "memo": "Example memo", "date_written": "2026-01-15", "source": "check_image",
     "image": "<file name>", "note": ""}

A record applies to a bank line only when all three agree: the line's account reference ends
with ``account``, the check numbers are equal (leading zeros ignored), and the amounts are
equal to the cent. The amount read from the image is used only to verify the match; the
posted amount is always the bank's. A number match with a different amount is reported and
never applied. The raw bank text is untouched: the payee goes into ``vendor_norm`` and the
details (``payee``, ``check_memo``, ``check_source``).
"""
from __future__ import annotations

import datetime as dt
import json
import unicodedata
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

from .vendor import Normalized, clean_vendor

__all__ = ["CheckRecord", "CheckRegisterReport", "apply_check_register", "fold",
           "load_check_register"]

_SOURCES = ("check_image", "client_register", "firm_answer")


def fold(text: str) -> str:
    """Uppercase and strip accents ("Nómina" -> "NOMINA"), collapse spaces."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.upper().split())


def _check_no(x) -> str:
    s = str(x).strip().lstrip("#")
    if not s.isdigit():
        raise ValueError(f"check number must be digits, got {x!r}")
    return str(int(s))


@dataclass(frozen=True)
class CheckRecord:
    account: str
    check_no: str
    amount: Decimal
    payee: str
    memo: str = ""
    date_written: dt.date | None = None
    source: str = "check_image"
    image: str = ""
    note: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "CheckRecord":
        missing = {"account", "check_no", "amount", "payee"} - d.keys()
        if missing:
            raise ValueError(f"check record missing {sorted(missing)}")
        if isinstance(d["amount"], float):
            raise TypeError("floats are not allowed; write amounts as strings")
        try:
            amt = Decimal(str(d["amount"]))
        except InvalidOperation:
            raise ValueError(f"bad amount {d['amount']!r}") from None
        if amt <= 0 or amt != amt.quantize(Decimal("0.01")):
            raise ValueError(f"amount must be positive with at most 2 decimals, got {amt}")
        if not str(d["payee"]).strip():
            raise ValueError("payee is empty")
        if not str(d["account"]).strip():
            raise ValueError("account is empty")
        src = d.get("source", "check_image")
        if src not in _SOURCES:
            raise ValueError(f"bad source {src!r}")
        dw = d.get("date_written")
        return cls(account=str(d["account"]).strip(), check_no=_check_no(d["check_no"]),
                   amount=amt, payee=str(d["payee"]).strip(), memo=str(d.get("memo") or "").strip(),
                   date_written=dt.date.fromisoformat(dw) if dw else None, source=src,
                   image=str(d.get("image") or ""), note=str(d.get("note") or ""))


@dataclass
class CheckRegisterReport:
    applied: list[tuple[str, CheckRecord]] = field(default_factory=list)   # (txn_id, record)
    amount_mismatch: list[tuple[str, CheckRecord]] = field(default_factory=list)
    no_record: list[str] = field(default_factory=list)                     # check lines, txn_id
    unused: list[CheckRecord] = field(default_factory=list)                # no line had its number
    repeated: list[CheckRecord] = field(default_factory=list)              # applied to 2+ lines


def load_check_register(path: str | Path) -> list[CheckRecord]:
    p = Path(path)
    if not p.exists():
        return []
    out, keys = [], set()
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = CheckRecord.from_dict(json.loads(line, parse_float=Decimal))
        except (ValueError, TypeError) as e:
            raise ValueError(f"{p.name} line {i}: {e}") from None
        k = (r.account, r.check_no)
        if k in keys:
            raise ValueError(f"{p.name} line {i}: duplicate record for check {r.check_no}")
        keys.add(k)
        out.append(r)
    return out


def apply_check_register(lines: Iterable[Normalized], records: Iterable[CheckRecord]
                         ) -> tuple[list[Normalized], CheckRegisterReport]:
    records = list(records)
    by_no: dict[str, list[CheckRecord]] = {}
    for r in records:
        by_no.setdefault(r.check_no, []).append(r)
    rep = CheckRegisterReport()
    used: dict[tuple[str, str], int] = {}
    out = []
    for n in lines:
        if n.rail != "check":
            out.append(n)
            continue
        no = n.detail("check_no")
        cands = [r for r in by_no.get(_check_no(no), []) if n.txn.account_ref.endswith(r.account)] \
            if no else []
        if not cands:
            rep.no_record.append(n.txn.txn_id)
            out.append(n)
            continue
        if len(cands) > 1:               # two registers' suffixes both match this account
            raise ValueError(f"check {no}: more than one register record matches "
                             f"{n.txn.account_ref}")
        r = cands[0]
        if abs(n.txn.amount) != r.amount:
            rep.amount_mismatch.append((n.txn.txn_id, r))
            out.append(n)
            continue
        det = dict(n.details)
        det.update(payee=r.payee, check_source=r.source)
        if r.memo:
            det["check_memo"] = fold(r.memo)
        out.append(replace(n, vendor_norm=clean_vendor(fold(r.payee)),
                           details=tuple(sorted(det.items()))))
        rep.applied.append((n.txn.txn_id, r))
        used[(r.account, r.check_no)] = used.get((r.account, r.check_no), 0) + 1
    mismatched = {(r.account, r.check_no) for _, r in rep.amount_mismatch}
    rep.unused = [r for r in records if (r.account, r.check_no) not in used
                  and (r.account, r.check_no) not in mismatched]
    rep.repeated = [r for r in records if used.get((r.account, r.check_no), 0) > 1]
    return out, rep
