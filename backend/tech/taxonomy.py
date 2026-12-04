"""The shared technology lens (config/tech_areas.yaml): NSSTS critical and emerging technologies, NSS missions
and platform domains.

The same text rules apply to patents (title + abstract) and contracts (announcement + USAspending description), so
the two datasets are measured against one definition. Patents additionally match on CPC codes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import yaml

from backend.config import CONFIG_DIR

PATH = CONFIG_DIR / "tech_areas.yaml"
_MAIN_GROUP = re.compile(r"^[A-HY]\d\d[A-Z]\d+$")      # e.g. G06N3 -> must be followed by "/" (not G06N30)


@dataclass(frozen=True)
class Area:
    key: str
    name: str
    group: str
    cpc: tuple[str, ...]
    text: re.Pattern | None
    exclude: re.Pattern | None


@dataclass(frozen=True)
class Mission:
    key: str
    name: str
    group: str
    cpc: tuple[str, ...]
    text: re.Pattern | None
    exclude: re.Pattern | None
    area: str | None              # mission defined as an existing area (same documents)


@dataclass(frozen=True)
class Domain:
    key: str
    name: str
    cpc: tuple[str, ...]
    contract_categories: tuple[str, ...]


@lru_cache
def config() -> dict:
    return yaml.safe_load(PATH.read_text(encoding="utf-8"))


def _norm_prefix(p: str) -> str:
    return p + "/" if _MAIN_GROUP.match(p) else p


@lru_cache
def areas() -> tuple[Area, ...]:
    out = []
    for a in config()["areas"]:
        out.append(Area(a["key"], a["name"], a["group"], tuple(_norm_prefix(p) for p in a.get("cpc", [])),
                        re.compile(a["text"], re.I) if a.get("text") else None,
                        re.compile(a["exclude"], re.I) if a.get("exclude") else None))
    return tuple(out)


@lru_cache
def missions() -> tuple[Mission, ...]:
    out = []
    for m in config().get("missions", []):
        out.append(Mission(m["key"], m["name"], m["group"], tuple(_norm_prefix(p) for p in m.get("cpc", [])),
                           re.compile(m["text"], re.I) if m.get("text") else None,
                           re.compile(m["exclude"], re.I) if m.get("exclude") else None, m.get("area")))
    return tuple(out)


def mission_names() -> dict[str, str]:
    return {m.key: m.name for m in missions()}


@lru_cache
def domains() -> tuple[Domain, ...]:
    return tuple(Domain(d["key"], d["name"], tuple(_norm_prefix(p) for p in d.get("cpc", [])),
                        tuple(d.get("contract_categories", []))) for d in config()["domains"])


@lru_cache
def rd_stages() -> tuple[tuple[str, re.Pattern], ...]:
    return tuple((r["stage"], re.compile(r["pattern"], re.I)) for r in config()["rd_stages"])


def area_names() -> dict[str, str]:
    return {a.key: a.name for a in areas()}


def domain_names() -> dict[str, str]:
    return {d.key: d.name for d in domains()}


def cpc_hit(prefixes: tuple[str, ...], groups) -> str | None:
    """First CPC group (e.g. 'G06N3/08') that starts with any prefix, else None."""
    for g in groups:
        if g and g.startswith(prefixes):
            return g
    return None


def text_hit(area: Area | Mission, text: str) -> str | None:
    """Matched phrase for the area's text rule, after removing excluded phrases; None if no match."""
    if area.text is None or not text:
        return None
    if area.exclude is not None:
        text = area.exclude.sub(" ", text)
    m = area.text.search(text)
    return m.group(0) if m else None


def rd_stage(psc_code: str | None, psc_description: str | None) -> str | None:
    """R&D stage for research PSCs (codes starting with 'A'), read from the description wording."""
    if not psc_code or not psc_code.upper().startswith("A") or not psc_description:
        return None
    for stage, rx in rd_stages():
        if rx.search(psc_description):
            return stage
    return "R&D (stage not stated)"
