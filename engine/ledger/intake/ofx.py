"""OFX / QFX statement parser (OFX 1.x SGML and OFX 2.x XML).

Why not ``ofxparse``: it converts posting dates to UTC, so a transaction
posted at 8 pm US Eastern on 30 Nov comes back dated 1 Dec, landing in the
wrong day and, at month end, the wrong period. This parser keeps the bank's
own local posting date and every raw value exactly as the bank sent it.

Rules (ARCHITECTURE §2):
- Amounts are ``decimal.Decimal``; a value that is not a valid amount raises.
- Nothing is guessed or silently skipped: malformed input raises ``OFXError``.
- Signs are left in the bank's own convention; normalization happens later.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path

__all__ = [
    "OFXError", "OFXTransaction", "OFXStatement", "TieOutStatus", "TieOut",
    "parse_ofx_file", "parse_ofx_bytes", "tie_out", "sha256_bytes",
]


class OFXError(ValueError):
    """The file is not valid OFX, or reports an error status."""


# --------------------------------------------------------------------------- records
@dataclass(frozen=True)
class OFXTransaction:
    txn_id: str                 # stable fingerprint (§6.1)
    source_sha256: str
    source_index: int           # 0-based position of the STMTTRN in the file
    account_ref: str            # "<FI ORG>:<ACCTID>"
    trntype: str
    date_posted: dt.date        # bank-local posting date (never time-zone shifted)
    date_posted_raw: str
    date_user: dt.date | None
    amount: Decimal             # bank's sign convention, unchanged
    fitid: str | None           # bank transaction ID
    check_no: str | None
    name: str                   # raw NAME (or PAYEE/NAME), as sent
    memo: str                   # raw MEMO, as sent

    @property
    def raw_descriptor(self) -> str:
        """NAME and MEMO joined verbatim. No interpretation."""
        return " | ".join(p for p in (self.name, self.memo) if p)


@dataclass(frozen=True)
class OFXStatement:
    source_sha256: str
    source_name: str
    kind: str                   # "bank" or "creditcard"
    institution_org: str | None
    institution_fid: str | None
    bank_id: str | None
    account_id: str
    account_type: str | None    # CHECKING, SAVINGS, CREDITLINE, ... (None for cards)
    currency: str | None
    dt_start: dt.date | None
    dt_end: dt.date | None
    ledger_balance: Decimal | None
    ledger_balance_asof: dt.date | None
    ledger_balance_asof_raw: str | None
    available_balance: Decimal | None
    transactions: tuple[OFXTransaction, ...] = field(default_factory=tuple)

    @property
    def account_ref(self) -> str:
        return f"{self.institution_org or '?'}:{self.account_id}"

    @property
    def activity(self) -> Decimal:
        return sum((t.amount for t in self.transactions), Decimal("0"))


# --------------------------------------------------------------------------- SGML/XML tree
class _Node:
    __slots__ = ("tag", "text", "children")

    def __init__(self, tag: str, text: str | None = None):
        self.tag = tag
        self.text = text            # leaf value; None for aggregates
        self.children: list[_Node] = []

    def find(self, *path: str) -> "_Node | None":
        node: _Node | None = self
        for tag in path:
            node = next((c for c in node.children if c.tag == tag), None) if node else None
        return node

    def find_all(self, tag: str) -> list["_Node"]:
        out = []
        for c in self.children:
            if c.tag == tag:
                out.append(c)
            out.extend(c.find_all(tag))
        return out

    def value(self, *path: str) -> str | None:
        node = self.find(*path)
        if node is None:
            return None
        return node.text if node.text is not None else ""


_TOKEN = re.compile(r"<(/?)([A-Za-z0-9._]+)\s*>([^<]*)")

# Elements that always carry a value. In SGML an empty one (e.g. "<NAME>" with
# nothing after it) would otherwise be read as an aggregate and swallow the
# elements that follow it.
_LEAVES = frozenset("""
    CODE SEVERITY MESSAGE DTSERVER LANGUAGE DTPROFUP DTACCTUP ORG FID SESSCOOKIE
    TRNUID CLTCOOKIE CURDEF BANKID BRANCHID ACCTID ACCTTYPE ACCTKEY DTSTART DTEND
    TRNTYPE DTPOSTED DTUSER DTAVAIL TRNAMT FITID CORRECTFITID CORRECTACTION SRVRTID
    CHECKNUM REFNUM SIC PAYEEID NAME MEMO INV401KSOURCE CURRATE CURSYM
    BALAMT DTASOF MKTGINFO
""".split())


def _clean(text: str) -> str:
    # SGML: surrounding whitespace and line breaks are not part of the value.
    return html.unescape(text.replace("\r", "").replace("\n", " ")).strip()


def _build_tree(body: str) -> _Node:
    root = _Node("#root")
    stack = [root]
    tokens = list(_TOKEN.finditer(body))
    for i, m in enumerate(tokens):
        closing, tag, text = m.group(1) == "/", m.group(2).upper(), m.group(3)
        if closing:
            # Pop to the matching aggregate. A closing tag for a leaf (XML style,
            # or SGML files that close some leaves) matches nothing and is ignored.
            for depth in range(len(stack) - 1, 0, -1):
                if stack[depth].tag == tag:
                    del stack[depth:]
                    break
            continue
        value = _clean(text)
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        empty_leaf = nxt is not None and nxt.group(1) == "/" and nxt.group(2).upper() == tag
        if value or empty_leaf or tag in _LEAVES:
            stack[-1].children.append(_Node(tag, value))
        else:
            node = _Node(tag)
            stack[-1].children.append(node)
            stack.append(node)
    return root


# --------------------------------------------------------------------------- value parsing
_AMOUNT = re.compile(r"^[+-]?(\d+([.,]\d*)?|[.,]\d+)$")
_DATE = re.compile(r"^(\d{8})(\d{6}(\.\d{1,3})?)?(\[[^\]]*\])?$")


def _amount(text: str | None, what: str) -> Decimal:
    if text is None or not _AMOUNT.match(text.strip()):
        raise OFXError(f"{what}: not a valid amount: {text!r}")
    try:
        return Decimal(text.strip().replace(",", "."))
    except InvalidOperation as exc:  # pragma: no cover - regex already guards
        raise OFXError(f"{what}: not a valid amount: {text!r}") from exc


def _opt_amount(text: str | None, what: str) -> Decimal | None:
    return None if text in (None, "") else _amount(text, what)


def _date(text: str | None, what: str) -> dt.date | None:
    """Bank-local calendar date. The time and time zone are deliberately ignored."""
    if text in (None, ""):
        return None
    m = _DATE.match(text.strip())
    if not m:
        raise OFXError(f"{what}: not a valid OFX date: {text!r}")
    try:
        return dt.datetime.strptime(m.group(1), "%Y%m%d").date()
    except ValueError as exc:
        raise OFXError(f"{what}: not a valid OFX date: {text!r}") from exc


def _check_status(node: _Node | None, where: str) -> None:
    if node is None:
        return
    code = node.value("STATUS", "CODE")
    if code not in (None, "0"):
        sev = node.value("STATUS", "SEVERITY")
        msg = node.value("STATUS", "MESSAGE")
        raise OFXError(f"{where}: bank returned status {code} ({sev}) {msg or ''}".strip())


# --------------------------------------------------------------------------- public API
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decode(data: bytes) -> tuple[str, str]:
    """Return (header, body). Header charset decides the encoding for OFX 1.x."""
    head = data[:2048].decode("ascii", errors="replace")
    if head.lstrip().startswith("<?xml"):
        enc = re.search(r'encoding="([^"]+)"', head)
        text = data.decode(enc.group(1) if enc else "utf-8")
    else:
        charset = re.search(r"CHARSET:\s*(\S+)", head)
        encoding = re.search(r"ENCODING:\s*(\S+)", head)
        if encoding and encoding.group(1).upper() in ("UTF-8", "UNICODE"):
            codec = "utf-8"
        elif charset and charset.group(1).isdigit():
            codec = f"cp{charset.group(1)}"
        else:
            codec = "cp1252"  # OFX 1.x default for US institutions
        text = data.decode(codec)
    start = text.find("<OFX>")
    if start < 0:
        raise OFXError("no <OFX> element found")
    return text[:start], text[start:]


def parse_ofx_bytes(data: bytes, source_name: str = "<bytes>") -> list[OFXStatement]:
    source_sha = sha256_bytes(data)
    _, body = _decode(data)
    root = _build_tree(body)
    ofx = root.find("OFX")
    if ofx is None:
        raise OFXError("no <OFX> element found")

    sonrs = ofx.find("SIGNONMSGSRSV1", "SONRS")
    _check_status(sonrs, "sign-on")
    org = sonrs.value("FI", "ORG") if sonrs else None
    fid = sonrs.value("FI", "FID") if sonrs else None

    statements: list[OFXStatement] = []
    blocks = [("bank", rs) for rs in ofx.find_all("STMTTRNRS")]
    blocks += [("creditcard", rs) for rs in ofx.find_all("CCSTMTTRNRS")]
    if not blocks:
        raise OFXError("no bank or credit-card statement found in file")

    for kind, trnrs in blocks:
        _check_status(trnrs, f"{kind} statement")
        rs = trnrs.find("STMTRS" if kind == "bank" else "CCSTMTRS")
        if rs is None:
            raise OFXError(f"{kind} statement response has no statement")
        acct = rs.find("BANKACCTFROM" if kind == "bank" else "CCACCTFROM")
        acct_id = acct.value("ACCTID") if acct else None
        if not acct_id:
            raise OFXError(f"{kind} statement has no account ID")
        account_ref = f"{org or '?'}:{acct_id}"
        tranlist = rs.find("BANKTRANLIST")

        txns = []
        for idx, t in enumerate(tranlist.find_all("STMTTRN") if tranlist else []):
            posted_raw = t.value("DTPOSTED")
            if not posted_raw:
                raise OFXError(f"{account_ref} transaction #{idx}: missing DTPOSTED")
            amount = _amount(t.value("TRNAMT"), f"{account_ref} transaction #{idx} TRNAMT")
            name = t.value("NAME") or t.value("PAYEE", "NAME") or ""
            memo = t.value("MEMO") or ""
            fitid = t.value("FITID") or None
            fingerprint = "|".join([source_sha, account_ref, str(idx), posted_raw,
                                    str(amount), fitid or "", name, memo])
            txns.append(OFXTransaction(
                txn_id=sha256_bytes(fingerprint.encode("utf-8"))[:24],
                source_sha256=source_sha,
                source_index=idx,
                account_ref=account_ref,
                trntype=(t.value("TRNTYPE") or "").upper(),
                date_posted=_date(posted_raw, f"{account_ref} transaction #{idx} DTPOSTED"),
                date_posted_raw=posted_raw,
                date_user=_date(t.value("DTUSER"), f"{account_ref} transaction #{idx} DTUSER"),
                amount=amount,
                fitid=fitid,
                check_no=t.value("CHECKNUM") or None,
                name=name,
                memo=memo,
            ))

        asof_raw = rs.value("LEDGERBAL", "DTASOF")
        statements.append(OFXStatement(
            source_sha256=source_sha,
            source_name=source_name,
            kind=kind,
            institution_org=org,
            institution_fid=fid,
            bank_id=acct.value("BANKID") if acct else None,
            account_id=acct_id,
            account_type=acct.value("ACCTTYPE") if acct else None,
            currency=rs.value("CURDEF"),
            dt_start=_date(tranlist.value("DTSTART") if tranlist else None, f"{account_ref} DTSTART"),
            dt_end=_date(tranlist.value("DTEND") if tranlist else None, f"{account_ref} DTEND"),
            ledger_balance=_opt_amount(rs.value("LEDGERBAL", "BALAMT"), f"{account_ref} LEDGERBAL"),
            ledger_balance_asof=_date(asof_raw, f"{account_ref} LEDGERBAL DTASOF"),
            ledger_balance_asof_raw=asof_raw,
            available_balance=_opt_amount(rs.value("AVAILBAL", "BALAMT"), f"{account_ref} AVAILBAL"),
            transactions=tuple(txns),
        ))
    return statements


def parse_ofx_file(path: str | Path) -> list[OFXStatement]:
    p = Path(path)
    return parse_ofx_bytes(p.read_bytes(), source_name=p.name)


# --------------------------------------------------------------------------- tie-out (feeds Gate G1)
class TieOutStatus(str, Enum):
    TIED = "tied"                                   # opening + activity = closing, to the cent
    OUT_OF_BALANCE = "out_of_balance"
    OPENING_DERIVED = "opening_derived"             # no opening given: opening = closing - activity
    BALANCE_AFTER_PERIOD = "balance_after_period"   # closing is dated after the last day covered
    NO_CLOSING_BALANCE = "no_closing_balance"


@dataclass(frozen=True)
class TieOut:
    status: TieOutStatus
    opening: Decimal | None
    activity: Decimal
    closing: Decimal | None
    difference: Decimal | None      # (opening + activity) - closing, when opening is known
    note: str

    @property
    def passes(self) -> bool:
        return self.status is TieOutStatus.TIED


def tie_out(stmt: OFXStatement, opening_balance: Decimal | None = None) -> TieOut:
    """Check opening + activity = closing for one statement (Gate G1 input).

    Only ``TIED`` passes. An OFX download usually carries no opening balance,
    and its balance is often dated the day of download, after ``DTEND``; both
    are reported instead of being assumed away.
    """
    if opening_balance is not None and not isinstance(opening_balance, Decimal):
        raise TypeError("opening_balance must be a Decimal")
    activity = stmt.activity
    closing = stmt.ledger_balance
    if closing is None:
        return TieOut(TieOutStatus.NO_CLOSING_BALANCE, opening_balance, activity, None, None,
                      "file has no ledger balance")
    if stmt.ledger_balance_asof and stmt.dt_end and stmt.ledger_balance_asof > stmt.dt_end:
        return TieOut(TieOutStatus.BALANCE_AFTER_PERIOD, opening_balance, activity, closing, None,
                      f"balance is as of {stmt.ledger_balance_asof}, but transactions end "
                      f"{stmt.dt_end}; activity after {stmt.dt_end} may be in the balance "
                      f"but not in the file")
    if opening_balance is None:
        return TieOut(TieOutStatus.OPENING_DERIVED, closing - activity, activity, closing, None,
                      "no opening balance supplied; opening derived as closing - activity")
    diff = opening_balance + activity - closing
    if diff == 0:
        return TieOut(TieOutStatus.TIED, opening_balance, activity, closing, diff, "ties to the cent")
    return TieOut(TieOutStatus.OUT_OF_BALANCE, opening_balance, activity, closing, diff,
                  f"opening + activity - closing = {diff}")
