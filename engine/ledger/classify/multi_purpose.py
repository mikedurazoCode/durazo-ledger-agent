"""Multi-purpose vendors (ARCHITECTURE §7.3): never classified by name alone."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"

__all__ = ["MultiPurpose", "load_multi_purpose"]


def _compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


@dataclass(frozen=True)
class MultiPurpose:
    names: dict[str, str]          # compact alias -> canonical name
    rails_without_payee: frozenset[str]

    def match(self, vendor_norm: str) -> str | None:
        """Canonical multi-purpose name when a run of whole words in vendor_norm equals one."""
        tokens = [_compact(t) for t in vendor_norm.split()]
        tokens = [t for t in tokens if t]
        for i in range(len(tokens)):
            run = ""
            for j in range(i, len(tokens)):
                run += tokens[j]
                if run in self.names:
                    return self.names[run]
        return None


def load_multi_purpose(knowledge_dir: str | Path = KNOWLEDGE) -> MultiPurpose:
    d = yaml.safe_load((Path(knowledge_dir) / "vendors" / "multi_purpose.yml").read_text(encoding="utf-8"))
    names: dict[str, str] = {}
    for v in d["vendors"]:
        v = {"name": v} if isinstance(v, str) else v
        for a in [v["name"], *v.get("aliases", [])]:
            names[_compact(a)] = v["name"]
    return MultiPurpose(names, frozenset(d.get("rails_without_payee", [])))
