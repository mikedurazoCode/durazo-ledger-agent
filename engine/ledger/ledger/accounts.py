"""Chart of accounts for one client (ARCHITECTURE §9).

Built from the firm master chart plus the industry add-on whose NAICS list matches the
client, filtered to the client's entity type. Add-on sub-accounts inherit type, normal
side, cash-flow class, tax lines and deductible % from their parent master account.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"

__all__ = ["Account", "Chart", "ENTITY_KEYS", "load_chart"]

# client.yml entity_type -> tax-map key in master_coa.yml
ENTITY_KEYS = {
    "schedule_c": "sch_c", "sch_c": "sch_c",
    "s_corp": "f1120s", "f1120s": "f1120s",
    "partnership": "f1065", "f1065": "f1065",
    "c_corp": "f1120", "f1120": "f1120",
}
_INHERIT = ("type", "normal", "cf", "tax", "deductible_pct", "must_zero")


@dataclass(frozen=True)
class Account:
    num: int
    en: str
    es: str
    type: str
    normal: str
    cf: str
    tax: dict = field(default_factory=dict, hash=False, compare=False)
    parent: int | None = None
    must_zero: str | None = None
    deductible_pct: int | None = None
    source: str = "master"            # master | overlay:<file>

    def tax_line(self, entity_key: str) -> str | None:
        v = self.tax.get(entity_key)
        return None if v is None else str(v)


@dataclass
class Chart:
    entity_key: str
    naics: str | None
    accounts: dict[int, Account]
    overlays: tuple[str, ...] = ()
    hard_routes: tuple[str, ...] = ()

    def __contains__(self, num: int) -> bool:
        return num in self.accounts

    def get(self, num: int) -> Account:
        try:
            return self.accounts[num]
        except KeyError:
            raise KeyError(f"account {num} is not in this client's chart "
                           f"(entity {self.entity_key}, NAICS {self.naics})") from None

    def label(self, num: int) -> str:
        return f"{num} {self.get(num).en}"


def _naics_match(client: str | None, codes: list) -> bool:
    if not client:
        return False
    c = str(client)
    return any(c.startswith(str(x)) or str(x).startswith(c) for x in codes)


def load_chart(entity_type: str, naics: str | None = None,
               knowledge_dir: str | Path = KNOWLEDGE) -> Chart:
    """entity_type as in client.yml (e.g. 'schedule_c'); naics may be a family ('484')."""
    try:
        ek = ENTITY_KEYS[entity_type]
    except KeyError:
        raise ValueError(f"unknown entity type {entity_type!r}") from None
    kd = Path(knowledge_dir)
    master = yaml.safe_load((kd / "coa" / "master_coa.yml").read_text(encoding="utf-8"))
    accounts: dict[int, Account] = {}
    raw_master: dict[int, dict] = {}
    for a in master["accounts"]:
        num = int(a["num"])
        if num in raw_master:
            raise ValueError(f"duplicate account {num} in master chart")
        raw_master[num] = a
        if "entity" in a and ek not in a["entity"]:
            continue
        if "industry" in a and not _naics_match(naics, a["industry"]):
            continue
        accounts[num] = Account(num=num, en=a["en"], es=a["es"], type=a["type"], normal=a["normal"],
                                cf=a["cf"], tax=dict(a.get("tax") or {}), must_zero=a.get("must_zero"),
                                deductible_pct=a.get("deductible_pct"))
    used, routes = [], []
    for f in sorted((kd / "coa" / "overlays").glob("*.yml")):
        ov = yaml.safe_load(f.read_text(encoding="utf-8"))
        if not _naics_match(naics, ov.get("naics", [])):
            continue
        used.append(f.name)
        routes.extend(ov.get("hard_routes") or [])
        for a in ov["accounts"]:
            num, parent = int(a["num"]), int(a["parent"])
            if num in raw_master or num in accounts:
                raise ValueError(f"{f.name}: account {num} already exists")
            if parent not in accounts:
                raise ValueError(f"{f.name}: parent {parent} of {num} is not in the chart")
            p = accounts[parent]
            accounts[num] = Account(num=num, en=a["en"], es=a["es"], type=p.type, normal=p.normal,
                                    cf=p.cf, tax=dict(p.tax), parent=parent, must_zero=p.must_zero,
                                    deductible_pct=p.deductible_pct, source=f"overlay:{f.name}")
    return Chart(ek, naics, dict(sorted(accounts.items())), tuple(used), tuple(routes))
