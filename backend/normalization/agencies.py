"""Agency heading normalization (config/agencies.yaml)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import yaml

from backend.config import CONFIG_DIR


@dataclass
class AgencyMatch:
    canonical_name: str
    abbreviation: str | None
    agency_type: str
    parent: str | None
    recognized: bool


def _key(h: str) -> str:
    h = h.upper().replace("&", "AND")
    h = re.sub(r"[^A-Z0-9 ]", "", h)
    return re.sub(r"\s+", " ", h).strip()


@lru_cache
def _index() -> dict[str, dict]:
    data = yaml.safe_load((CONFIG_DIR / "agencies.yaml").read_text(encoding="utf-8"))
    idx: dict[str, dict] = {}
    for a in data["agencies"]:
        for h in a["headings"] + [a["name"]]:
            idx[_key(h)] = a
    return idx


def all_agencies() -> list[dict]:
    data = yaml.safe_load((CONFIG_DIR / "agencies.yaml").read_text(encoding="utf-8"))
    return data["agencies"]


def normalize_agency(heading: str | None) -> AgencyMatch | None:
    if not heading:
        return None
    a = _index().get(_key(heading))
    if a:
        return AgencyMatch(a["name"], a.get("abbreviation"), a["type"], a.get("parent"), True)
    # Unknown heading: keep it as its own agency, title-cased for display.
    name = " ".join(w if w in ("U.S.", "OF", "AND") else w.capitalize() for w in heading.split())
    name = name.replace(" Of ", " of ").replace(" And ", " and ").replace(" OF ", " of ").replace(" AND ", " and ")
    return AgencyMatch(name, None, "unrecognized", None, False)
