"""Deterministic keyword/phrase procurement classifier driven by config/classification_rules.yaml."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from backend.config import CONFIG_DIR

RULES_PATH = CONFIG_DIR / "classification_rules.yaml"


def _term_re(term: str) -> re.Pattern:
    if term.startswith("\\b") or any(ch in term for ch in "[]()?|"):
        return re.compile(term, re.I)
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.I)


@dataclass
class CategoryRule:
    name: str
    strong: list[tuple[str, re.Pattern]]
    keywords: list[tuple[str, re.Pattern]]
    platform_types: set[str]
    subcategories: list[tuple[str, list[list[re.Pattern]]]]


@dataclass
class Rules:
    taxonomy_version: str
    min_score: float
    secondary_min_score: float
    unclassified: str
    categories: list[CategoryRule]
    tags: list[tuple[str, list[re.Pattern]]]


@dataclass
class Classification:
    category: str
    subcategory: str | None
    confidence: float
    method: str
    taxonomy_version: str
    secondary_categories: list[str] = field(default_factory=list)
    tags: list[tuple[str, str]] = field(default_factory=list)  # (tag, evidence term)
    evidence: str = ""
    scores: dict[str, float] = field(default_factory=dict)


@lru_cache
def load_rules(path: str | None = None) -> Rules:
    data = yaml.safe_load(Path(path or RULES_PATH).read_text(encoding="utf-8"))
    cats = []
    for c in data["categories"]:
        subs = []
        for s in c.get("subcategories", []) or []:
            subs.append((s["name"], [[_term_re(t) for t in grp] for grp in s["all_of"]]))
        cats.append(CategoryRule(
            c["name"],
            [(t, _term_re(t)) for t in c.get("strong", [])],
            [(t, _term_re(t)) for t in c.get("keywords", [])],
            set(c.get("platform_types", [])),
            subs,
        ))
    tags = [(t["name"], [_term_re(x) for x in t["terms"]]) for t in data.get("technology_tags", [])]
    return Rules(str(data["taxonomy_version"]), float(data["min_score"]), float(data["secondary_min_score"]),
                 data["unclassified"], cats, tags)


def classify(description: str | None, program: str | None = None, platform_type: str | None = None,
             context: str | None = None, rules: Rules | None = None) -> Classification:
    rules = rules or load_rules()
    text = " ".join(x for x in (description, program, context) if x)
    scores: dict[str, float] = {}
    hits: dict[str, list[str]] = {}
    for c in rules.categories:
        score = 0.0
        found: list[str] = []
        for term, rx in c.strong:
            if rx.search(text):
                score += 2.0
                found.append(term)
        for term, rx in c.keywords:
            if rx.search(text):
                score += 1.0
                found.append(term)
        if platform_type and platform_type in c.platform_types:
            score += 2.0
            found.append(f"platform:{platform_type}")
        if score:
            scores[c.name] = score
            hits[c.name] = found

    tags: list[tuple[str, str]] = []
    for name, pats in rules.tags:
        for p in pats:
            m = p.search(text)
            if m:
                tags.append((name, m.group(0)))
                break

    if not scores or max(scores.values()) < rules.min_score:
        return Classification(rules.unclassified, None, 0.0 if not scores else 0.2, "rules",
                              rules.taxonomy_version, [], tags, "", scores)

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    primary, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    # Confidence: absolute evidence and margin over the runner-up.
    margin = (top - second) / top
    confidence = round(min(0.95, 0.4 + 0.08 * top + 0.35 * margin), 3)
    secondaries = [n for n, s in ranked[1:] if s >= rules.secondary_min_score]

    sub = None
    rule = next(c for c in rules.categories if c.name == primary)
    for sub_name, groups in rule.subcategories:
        if all(any(rx.search(text) for rx in grp) for grp in groups):
            sub = sub_name
            break
    return Classification(primary, sub, confidence, "rules", rules.taxonomy_version, secondaries, tags,
                          ", ".join(hits[primary]), scores)
