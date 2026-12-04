"""Company cohorts and corporate groups, with historically correct ownership.

classify(name, on=date, view="original"|"owner") -> Org(group, cohort)

  view="original"  the organization as printed on the patent or award (an acquired firm stays itself forever)
  view="owner"     the owner on `on`: from an acquisition's effective date the acquired firm rolls up to its acquirer;
                   before that date it is still itself, so a 2018 filing by a firm bought in 2022 is never the
                   acquirer's 2018 filing.

Cohorts (config/company_cohorts.yaml): scaled_entrant, neo_prime, traditional, university, government, other.
Groups: the configured parent name for known firms; otherwise the normalized legal name (suffixes removed), so
"Acme Inc." and "ACME INC" are one organization.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from backend.normalization.companies import normalize_company_name

CONFIG = Path(__file__).resolve().parents[2] / "config"
COHORTS = ("traditional", "scaled_entrant", "neo_prime", "university", "government", "other")
COHORT_LABEL = {"traditional": "Traditional primes", "scaled_entrant": "Scaled new entrants",
                "neo_prime": "Neo-primes (listed startups)", "university": "Universities & labs",
                "government": "US government", "other": "Other organizations"}


@dataclass(frozen=True)
class Org:
    group: str
    cohort: str


@dataclass(frozen=True)
class _Rule:
    group: str
    cohort: str
    rx: re.Pattern


@dataclass(frozen=True)
class Acquisition:
    acquirer: str
    acquired: str
    rx: re.Pattern
    effective: date
    acquired_cohort: str
    technology: str
    sources: tuple[str, ...]


def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


@lru_cache(maxsize=1)
def rules() -> tuple[tuple[_Rule, ...], re.Pattern, re.Pattern]:
    cfg = yaml.safe_load((CONFIG / "company_cohorts.yaml").read_text(encoding="utf-8"))
    neo = yaml.safe_load((CONFIG / "neo_primes.yaml").read_text(encoding="utf-8"))
    out: list[_Rule] = []
    for c in neo.get("companies", []):                      # newer firms first: 'scaled' before neo
        out.append(_Rule(c["name"], "scaled_entrant" if c.get("scaled") else "neo_prime", _rx(c["names"])))
    for t in cfg["traditional"]:
        out.append(_Rule(t["name"], "traditional", _rx(t["pattern"])))
    return tuple(out), _rx(cfg["university"]), _rx(cfg["government"])


@lru_cache(maxsize=1)
def acquisitions() -> tuple[Acquisition, ...]:
    cfg = yaml.safe_load((CONFIG / "corporate_events.yaml").read_text(encoding="utf-8"))
    return tuple(Acquisition(a["acquirer"], a["acquired"], _rx(a["pattern"]),
                             a["effective"] if isinstance(a["effective"], date) else date.fromisoformat(a["effective"]),
                             a["acquired_cohort"], a.get("technology", ""), tuple(a.get("sources", [])))
                 for a in cfg.get("acquisitions", []))


@lru_cache(maxsize=1)
def _consortium_rx() -> re.Pattern:
    cfg = yaml.safe_load((CONFIG / "company_cohorts.yaml").read_text(encoding="utf-8"))
    return _rx(cfg.get("consortium_managers") or r"(?!x)x")


@lru_cache(maxsize=1)
def _pandemic_rx() -> re.Pattern:
    cfg = yaml.safe_load((CONFIG / "company_cohorts.yaml").read_text(encoding="utf-8"))
    return _rx(cfg.get("pandemic_response") or r"(?!x)x")


def is_pandemic_response(name: str | None) -> bool:
    return bool(name and _pandemic_rx().search(name))


def is_consortium_manager(name: str | None) -> bool:
    return bool(name and _consortium_rx().search(name))


def _base(name: str) -> Org:
    known, uni, gov = rules()
    for r in known:
        if r.rx.search(name):
            return Org(r.group, r.cohort)
    if gov.search(name):
        return Org("US government", "government")
    if uni.search(name):
        return Org(_norm(name), "university")
    return Org(_norm(name), "other")


@lru_cache(maxsize=200_000)
def _norm(name: str) -> str:
    n = normalize_company_name(name)
    return n.match_key or n.normalized or name.upper()


@lru_cache(maxsize=400_000)
def _classify(name: str, on: date | None, view: str) -> Org:
    for a in acquisitions():
        if a.rx.search(name):
            if view == "owner" and on is not None and on >= a.effective:
                return _base(a.acquirer)
            return Org(a.acquired, a.acquired_cohort)
    return _base(name)


def classify(name: str | None, on: date | None = None, view: str = "original") -> Org:
    if not name or not name.strip():
        return Org("(unknown)", "other")
    return _classify(name.strip(), on, view)
