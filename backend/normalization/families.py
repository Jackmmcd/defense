"""Automatic name-family grouping for readable, rolled-up contractor views.

"Palantir USG Inc." and "Palantir Technologies" are grouped under "Palantir" because a company whose
whole name (match key) is "PALANTIR" exists and that name is distinctive. Each entity keeps its own
record; only `parent_company_id` changes, so the grouping is a view, never a merge.

Rules for a family head with key K, grouping company C:
  * K is a whole-token prefix of C's match key, and another company owns K as its match key or as
    the key of one of its aliases (so a merged "Palantir" alias still heads the Palantir family);
  * K is distinctive: not a place name, not a short token, not a listed generic word, and K starts
    company names at least as often as it appears inside them;
  * neither side is a joint venture (a JV is a separate entity of several parents);
  * the shortest qualifying K wins, so families are one level deep;
  * entities with exactly the same key (other legal form: "Boeing Corp." / "The Boeing Co.") are
    grouped under the busiest of them.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config" / "company_families.yaml"
_CONNECTORS = {"AND", "OF", "THE"}


@dataclass(frozen=True)
class CompanyKey:
    id: int
    match_key: str
    is_joint_venture: bool
    award_count: int = 0


@lru_cache(maxsize=1)
def load_config() -> tuple[frozenset[str], frozenset[str]]:
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    generic = frozenset(w.upper() for w in (data.get("generic_words") or []))
    always = frozenset(w.upper() for w in (data.get("always_group") or []))
    return generic, always


def family_links(companies: list[CompanyKey], alias_keys: dict[int, set[str]], places: set[str],
                 generic: frozenset[str] = frozenset(), always: frozenset[str] = frozenset()) -> dict[int, tuple[int, str]]:
    """Return {child_id: (head_id, shared_key)}."""
    by_id = {c.id: c for c in companies}
    owners: dict[str, set[int]] = defaultdict(set)
    for c in companies:
        if not c.is_joint_venture:
            owners[c.match_key].add(c.id)
    for cid, keys in alias_keys.items():
        if cid in by_id and not by_id[cid].is_joint_venture:
            for k in keys:
                owners[k].add(cid)

    # How often a phrase starts a company name vs. appears later in one.
    starts: Counter[str] = Counter()
    inside: Counter[str] = Counter()
    for c in companies:
        toks = c.match_key.split()
        for n in range(1, len(toks)):
            starts[" ".join(toks[:n])] += 1
        seen = set()
        for i in range(1, len(toks)):
            for n in range(1, min(4, len(toks) - i) + 1):
                seen.add(" ".join(toks[i:i + n]))
        inside.update(seen)

    @lru_cache(maxsize=None)
    def distinctive(key: str, whole: bool = False) -> bool:
        if key in always:
            return True
        toks = key.split()
        content = [t for t in toks if t not in _CONNECTORS]
        if not content or all(len(t) < 3 for t in content):
            return False
        if key in places or key in generic or all(t in places or t in generic for t in content):
            return False
        if len(toks) == 1 and len(key) < 3:
            return False
        # a whole-name match ("X Inc." vs "X Corp.") needs no other company to start with it
        return starts[key] >= inside[key] if whole else starts[key] > inside[key]

    links: dict[int, tuple[int, str]] = {}
    for c in companies:
        if c.is_joint_venture:
            continue
        toks = c.match_key.split()
        busiest = lambda ids: max(ids, key=lambda h: (by_id[h].award_count, -h))  # noqa: E731
        for n in range(1, len(toks) + 1):
            key = " ".join(toks[:n])
            heads = owners.get(key, set()) - {c.id}
            if not heads:
                continue
            if n < len(toks):
                if distinctive(key):
                    # same-key heads with different legal forms: the busiest one leads the family
                    links[c.id] = (busiest(heads), key)
                    break
            elif distinctive(key, whole=True):
                # same name, different legal form ("Boeing Corp." / "The Boeing Co."): grouped
                # under the busiest of them
                head = busiest(heads | {c.id})
                if head != c.id:
                    links[c.id] = (head, key)
    # One level deep: a head never has a family parent itself.
    for child, (head, key) in list(links.items()):
        seen = {child}
        while head in links and head not in seen:
            seen.add(head)
            head = links[head][0]
        links[child] = (head, key)
    return {k: v for k, v in links.items() if v[0] != k}
