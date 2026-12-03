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
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml

from ledger.intake.ofx import OFXTransaction

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"

__all__ = ["DescriptorRule", "Normalized", "Normalizer", "clean_vendor", "load_normalizer"]

_FIELDS = ("merchant", "company", "entry", "member_name", "member_ref", "share", "check_no",
           "last4", "mcc", "city", "state", "ref", "kind")


@dataclass(frozen=True)
class DescriptorRule:
    id: str
    match: re.Pattern
    rail: str
    rest: tuple[re.Pattern, ...] = ()
    vendor_from: str | None = None
    vendor: str | None = None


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
                    rm = rp.match(rest)
                    if rm:
                        groups.update({k: v.strip() for k, v in rm.groupdict().items()
                                       if v is not None and v.strip()})
                        break
            if rule.vendor_from == "memo":
                raw_vendor = txn.memo
            elif rule.vendor_from:
                raw_vendor = groups.get(rule.vendor_from, "")
            else:
                raw_vendor = rule.vendor or ""
            raw_vendor, processor = self._strip_processor(raw_vendor)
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
            vendor_from=r.get("vendor_from"), vendor=r.get("vendor")))
    procs = [Processor(re.compile(p["pattern"], re.IGNORECASE), p["processor"])
             for p in yaml.safe_load((kd / "rules" / "processors.yml").read_text(encoding="utf-8"))]
    return Normalizer(rules, procs)
