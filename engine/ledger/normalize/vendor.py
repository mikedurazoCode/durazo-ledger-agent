"""Vendor normalization (pipeline stage S2, ARCHITECTURE §7.2).

Turns a raw bank line into: rail (how the money moved), a cleaned vendor name,
and the structured details the descriptor carries (MCC, card last 4, city/state,
ACH company, transfer counterparty, check number). The raw text is never edited.

Rules come from ``knowledge/rules/descriptors.yml`` (bank formats) and
``knowledge/rules/processors.yml`` (processor prefixes such as ``SQ *``).
A line no rule recognizes gets rail ``unknown`` and ``rule_id=None``; callers
report those lines. Nothing is dropped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

import iso18245
import yaml

from ledger.intake.ofx import OFXTransaction

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"

__all__ = ["DescriptorRule", "Normalized", "Normalizer", "clean_vendor", "cut_at_store_number",
           "load_normalizer", "refine_batch"]

OFX_NAME_WIDTH = 32       # OFX <NAME> is A-32: a 32-character NAME may have been cut short

_FIELDS = ("merchant", "company", "entry", "member_name", "member_ref", "share", "check_no",
           "last4", "mcc", "city", "state", "ref", "kind", "truncated_name")


@dataclass(frozen=True)
class DescriptorRule:
    id: str
    match: re.Pattern
    rail: str
    rest: tuple[re.Pattern, ...] = ()
    vendor_from: str | None = None
    vendor: str | None = None
    mcc_max_city_len: int | None = None   # set = validate captured MCCs (see _mcc_ok)
    cut_store_number: bool = False        # merchant ends where the store number / address starts


@dataclass(frozen=True)
class Processor:
    pattern: re.Pattern
    name: str


@dataclass(frozen=True)
class Normalized:
    txn: OFXTransaction
    text: str                     # the text the rules were applied to
    rule_id: str | None           # None = no rule recognized the line
    rail: str
    vendor_norm: str
    processor: str | None = None
    details: tuple[tuple[str, str], ...] = ()   # captured groups, e.g. (("mcc","5541"),)

    def detail(self, key: str) -> str | None:
        return dict(self.details).get(key)

    @property
    def direction(self) -> str:
        return "in" if self.txn.amount > 0 else "out"


_STORE_TOKEN = re.compile(r"^(#?\d+[A-Z]?|#\S+|\d+-\d+)$")
_SPACES = re.compile(r"\s+")
_PUNCT_EDGE = re.compile(r"^[\W_]+|[\W_]+$")


def clean_vendor(raw: str) -> str:
    """Uppercase, drop store numbers / reference tokens and edge punctuation, collapse spaces.

    Words are never dropped: city words left in a merchant name are handled later
    by fuzzy matching, which is safer than guessing where the city starts.
    """
    tokens = [t for t in _SPACES.split(raw.upper().strip()) if t]
    kept = [t for t in tokens if not _STORE_TOKEN.match(t)]
    out = " ".join(_PUNCT_EDGE.sub("", t) for t in kept)
    return _SPACES.sub(" ", out).strip()


_DIGIT = re.compile(r"\d")
_NUM_TOKEN = re.compile(r"^\d+$")


def cut_at_store_number(merchant: str) -> str:
    """Card merchant text is often NAME + store number + street address. Cut at the first
    number token of 3+ digits, or a 1-2 digit token that another number token follows
    ("ROUND UP 1  1531 NW STATE" -> "ROUND UP"; "RANCHO 1 ICE CREAM" is kept whole).
    The first token is never cut, so a name is never emptied."""
    tokens = merchant.split()
    for i in range(1, len(tokens)):
        t = tokens[i]
        if not _NUM_TOKEN.match(t):
            continue
        if len(t) >= 3 or any(_NUM_TOKEN.match(x) for x in tokens[i + 1:]):
            return " ".join(tokens[:i])
    return merchant


def _mcc_ok(mcc: str, city: str | None, max_city_len: int) -> bool:
    """A four-digit token is accepted as an MCC only when all of these hold:
    - it is on the ISO 18245 list, outside 3000-3999 (reserved range: airline, car-rental
      and hotel brand codes; there it is far more likely a street number);
    - the city between it and the state has no digits and fits the institution's city
      width (an address before the city makes it longer or puts digits in it), or is one
      run of digits (card-not-present merchants put a number there; it is kept as `ref`).
    A rejected token stays part of the merchant text; it is never guessed at."""
    try:
        code = iso18245.get_mcc(mcc)
    except iso18245.MCCNotFound:
        return False
    if code.range.reserved:
        return False
    if not city:
        return False
    return city.isdigit() or (len(city) <= max_city_len and not _DIGIT.search(city))


def _match_rest(rp: re.Pattern, rest: str, max_city_len: int | None) -> dict[str, str] | None:
    """Match a rest pattern. When it captures an MCC that fails _mcc_ok, mask that token
    and match again, so a later four-digit token can be the MCC (store numbers come first)."""
    text = rest
    while True:
        m = rp.match(text)
        if not m:
            return None
        # Groups are sliced from the original text: masking keeps every offset.
        g = {k: rest[m.start(k):m.end(k)].strip() for k, v in m.groupdict().items() if v is not None}
        g = {k: v for k, v in g.items() if v}
        if max_city_len is None or "mcc" not in g:
            return g
        if _mcc_ok(g["mcc"], g.get("city"), max_city_len):
            if g["city"].isdigit():
                g["ref"] = g.pop("city")       # a number, not a city
            return g
        a, b = m.span("mcc")
        text = text[:a] + "x" * (b - a) + text[b:]


def _text_for(txn: OFXTransaction) -> str:
    name, memo = txn.name.strip(), txn.memo.strip()
    if memo and name and memo.upper().startswith(name.upper()[: max(1, min(len(name), 20))]) \
            and len(memo) >= len(name):
        return memo            # MEMO is the full form of a truncated NAME
    return " ".join(p for p in (name, memo) if p)


class Normalizer:
    def __init__(self, rules: Iterable[DescriptorRule], processors: Iterable[Processor] = ()):
        self.rules = tuple(rules)
        self.processors = tuple(processors)

    def _strip_processor(self, vendor: str) -> tuple[str, str | None]:
        for p in self.processors:
            m = p.pattern.match(vendor)
            if m:
                return vendor[m.end():].strip(), p.name
        return vendor, None

    def normalize(self, txn: OFXTransaction) -> Normalized:
        text = _text_for(txn)
        for rule in self.rules:
            m = rule.match.search(text)
            if not m:
                continue
            groups = {k: v.strip() for k, v in m.groupdict().items() if v is not None and v.strip()}
            rest = groups.pop("rest", None)
            if rest is not None:
                for rp in rule.rest:
                    rg = _match_rest(rp, rest, rule.mcc_max_city_len)
                    if rg is not None:
                        groups.update(rg)
                        break
            if rule.vendor_from == "memo":
                raw_vendor = txn.memo
            elif rule.vendor_from:
                raw_vendor = groups.get(rule.vendor_from, "")
            else:
                raw_vendor = rule.vendor or ""
            raw_vendor, processor = self._strip_processor(raw_vendor)
            if rule.cut_store_number:
                raw_vendor = cut_at_store_number(raw_vendor)
            vendor = clean_vendor(raw_vendor) if rule.vendor_from else (rule.vendor or "")
            details = tuple(sorted((k, v) for k, v in groups.items() if k in _FIELDS))
            # A bare processor with no merchant leaves vendor "" : resolved by question, not by name.
            return Normalized(txn, text, rule.id, rule.rail, vendor, processor, details)
        vendor, processor = self._strip_processor(txn.name or txn.memo)
        return Normalized(txn, text, None, "unknown", clean_vendor(vendor), processor, ())

    def normalize_all(self, txns: Iterable[OFXTransaction]) -> list[Normalized]:
        return [self.normalize(t) for t in txns]


def load_normalizer(knowledge_dir: str | Path = KNOWLEDGE) -> Normalizer:
    kd = Path(knowledge_dir)
    fmt = yaml.safe_load((kd / "rules" / "descriptors.yml").read_text(encoding="utf-8"))
    rules = []
    seen = set()
    for r in fmt["formats"]:
        if r["id"] in seen:
            raise ValueError(f"duplicate descriptor rule id {r['id']}")
        seen.add(r["id"])
        if bool(r.get("vendor_from")) == bool(r.get("vendor")):
            raise ValueError(f"rule {r['id']}: give exactly one of vendor_from / vendor")
        rules.append(DescriptorRule(
            id=r["id"], match=re.compile(r["match"], re.IGNORECASE), rail=r["rail"],
            # Case-sensitive on purpose: a state code is two CAPITAL letters.
            rest=tuple(re.compile(x) for x in r.get("rest", [])),
            vendor_from=r.get("vendor_from"), vendor=r.get("vendor"),
            mcc_max_city_len=(r.get("mcc_check") or {}).get("max_city_len"),
            cut_store_number=bool(r.get("cut_store_number", False))))
    procs = [Processor(re.compile(p["pattern"], re.IGNORECASE), p["processor"])
             for p in yaml.safe_load((kd / "rules" / "processors.yml").read_text(encoding="utf-8"))]
    return Normalizer(rules, procs)


def _compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def refine_batch(lines: Iterable[Normalized]) -> list[Normalized]:
    """Second pass over a batch of card lines (all downloads of a client, before dedupe).

    1. Cities: the set of `city` values captured on lines whose MCC passed validation.
       A card vendor ending in one of them has it stripped ("MAVERIK SALT LAKE CIT" ->
       "MAVERIK"); the city moves to details. Never strips a vendor to nothing.
    2. Truncated names: a vendor taken from a NAME that may have been cut at the OFX width
       (32 characters, or 31 if the cut fell on a space) is expanded to the one other vendor
       in the batch it is a strict prefix of ("WM SUPE" -> "WM SUPERCENTER"). Left as is when
       the same name appears in full on a line that was not cut, or no unique candidate.
    Deterministic for a given batch; the raw text is untouched.
    """
    lines = list(lines)
    cities = sorted({n.detail("city").upper() for n in lines
                     if n.rail == "card" and n.detail("mcc") and n.detail("city")},
                    key=lambda c: (-len(c.split()), c))
    out = []
    for n in lines:
        if n.rail == "card" and n.vendor_norm:
            v = n.vendor_norm
            for c in cities:
                if v.endswith(" " + c):
                    v = v[: -len(c) - 1].strip()
                    det = dict(n.details)
                    det.setdefault("city", c)
                    n = replace(n, vendor_norm=v, details=tuple(sorted(det.items())))
                    break
        out.append(n)
    def cut_short(n: Normalized) -> bool:
        # The vendor came from NAME (not from a full MEMO), and NAME is 32 characters, or 31
        # when the cut fell on a space the parser then stripped.
        from_name = n.text != n.txn.memo.strip()
        return from_name and len(n.txn.name.strip()) >= OFX_NAME_WIDTH - 1

    known = {n.vendor_norm for n in out if n.rail == "card" and n.vendor_norm}
    full = {n.vendor_norm for n in out if n.rail == "card" and n.vendor_norm and not cut_short(n)}
    final = []
    for n in out:
        if n.rail == "card" and n.vendor_norm and cut_short(n) and n.vendor_norm not in full:
            c = _compact(n.vendor_norm)
            longer = sorted({k for k in known if k != n.vendor_norm and _compact(k).startswith(c)})
            if len(longer) == 1:
                det = dict(n.details)
                det["truncated_name"] = n.vendor_norm
                n = replace(n, vendor_norm=longer[0], details=tuple(sorted(det.items())))
        final.append(n)
    return final
