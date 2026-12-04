"""Patent holders counted by holder, not by spelling.

Assignee names on patents vary ("The United States of America, as represented by the Secretary of the Navy" /
"The Government of the United States of America, as represented by the Secretary of the Navy"; "Raytheon Company" /
"Raytheon Technologies Corporation"). Rankings group rows under one holder key:

  government      the department or service named after "Secretary of (the)": one row per service
  DoD contractor  the company's group in the contracts dataset (companies.parent_company_id, as on the
                  Contractors page), so a corporate family is one holder
  everyone else   the normalized company name (case, punctuation and legal suffix removed)

`HOLDER_JOIN` / `HOLDER_COLS` add what the key needs to a query over patents.doc_flags `f`.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from backend.normalization.companies import normalize_company_name

HOLDER_JOIN = """
    left join patents.assignee_company_match hm on hm.assignee_id = f.first_assignee_id
        and hm.match_method not like 'ot\\_%'
    left join companies hc on hc.id = hm.company_id
    left join companies hr on hr.id = coalesce(hc.parent_company_id, hc.id)"""
HOLDER_COLS = "hr.id as group_company_id, hr.canonical_name as group_company_name"

_SECRETARY = re.compile(r"secretary\s+of\s+(?:the\s+)?(?P<dept>[a-z ]+?)\s*(?:$|[,.(;]|\band\b)", re.I)
_US_GOV = re.compile(r"\bunited\s+states\b|\bu\.?\s?s\.?\s+(?:government|army|navy|air force)\b", re.I)


def government_name(name: str) -> str:
    """'The United States of America, as represented by the Secretary of the Navy' -> 'US Navy'."""
    m = _SECRETARY.search(name)
    if m and _US_GOV.search(name):
        return "US " + " ".join(w.capitalize() for w in m.group("dept").split())
    return name


def holder_key(row: dict) -> tuple[str, str]:
    """(key, display name) for one row with name, owner_type and optional group_company_id/name."""
    name = row.get("name") or ""
    if row.get("owner_type") == "government":
        short = government_name(name)
        return "gov:" + short.upper(), short
    if row.get("group_company_id"):
        return f"co:{row['group_company_id']}", row["group_company_name"]
    key = normalize_company_name(name).match_key if name and not name.startswith("(") else name
    return "name:" + key, name


def merge_holders(rows: list[dict], fields: tuple[str, ...], limit: int | None = None) -> list[dict]:
    """Sum `fields` per holder. The display name is the group's name or the most common spelling (preferring
    one that is not all capitals); owner_type is the one carrying the most patents."""
    acc: dict[str, dict] = {}
    spellings: dict[str, Counter] = defaultdict(Counter)
    types: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        key, display = holder_key(r)
        weight = int(r.get(fields[0]) or 0)
        spellings[key][display] += weight
        types[key][r.get("owner_type")] += weight
        a = acc.setdefault(key, {f: 0 for f in fields})
        for f in fields:
            a[f] += int(r.get(f) or 0)
    out = []
    for key, sums in acc.items():
        names = spellings[key].most_common()
        name = next((n for n, _ in names if not n.isupper()), names[0][0])
        out.append({"name": name, "owner_type": types[key].most_common(1)[0][0], **sums})
    out.sort(key=lambda r: -r[fields[0]])
    return out[:limit] if limit else out
