"""Research question 1: who controls defense-related intellectual property?

Unit: a distinct INVENTION = one US application (application_id). A published application and the patent granted
on it count once. Continuations/divisionals are separate applications (PatentsView has no family ID; documented).
Year: filing year, restricted to cohorts complete after publication lag (applications publish ~18 months after
filing; see patents.analytics.coverage). Owner: the first-listed assignee as printed, preferring the grant
(applications often name no owner). Ownership is historical by construction: the name printed when the document
was published, never a later acquirer, unless view="owner" is requested.

Every defense definition is kept separate (dod_funded, dod_owned, defense_cpc_core, defense_cpc_dual,
contractor_defense) plus the headline union defense_core = dod_funded OR dod_owned OR defense_cpc_core.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import COHORTS, classify
from backend.patents import analytics as pa

DEFINITIONS = {
    "defense_core": lambda r: r["dod_funded"] or r["dod_owned"] or r["defense_cpc_core"],
    "dod_funded": lambda r: r["dod_funded"],
    "dod_owned": lambda r: r["dod_owned"],
    "defense_cpc_core": lambda r: r["defense_cpc_core"],
    "defense_cpc_dual": lambda r: r["defense_cpc_dual"],
    "contractor_defense": lambda r: r["contractor_owned"] and (r["defense_cpc_core"] or r["defense_cpc_dual"]),
}
FIRST_YEAR = 2016


@dataclass
class Invention:
    application_id: str
    year: int
    owner: str | None
    flags: dict
    areas: frozenset


def complete_through(session: Session) -> int:
    return pa.coverage(session)["complete_through"][("p", "filing")]


def inventions(session: Session, first: int = FIRST_YEAR, last: int | None = None) -> list[Invention]:
    last = last or complete_through(session)
    rows = session.execute(text("""
        SELECT d.application_id, min(f.filing_year) AS year,
               coalesce(max(f.first_assignee_name) FILTER (WHERE f.kind = 'g'), max(f.first_assignee_name)) AS owner,
               bool_or(f.dod_funded) dod_funded, bool_or(f.dod_owned) dod_owned, bool_or(f.defense_cpc_core) defense_cpc_core,
               bool_or(f.defense_cpc_dual) defense_cpc_dual, bool_or(f.contractor_owned) contractor_owned,
               array_remove(array_agg(DISTINCT a.area), NULL) AS areas
        FROM patents.doc_flags f
        JOIN patents.documents d ON d.kind = f.kind AND d.doc_id = f.doc_id
        LEFT JOIN tech.patent_areas a ON a.kind = f.kind AND a.doc_id = f.doc_id
        WHERE f.filing_year BETWEEN :s AND :e AND d.application_id IS NOT NULL
          AND (f.dod_funded OR f.dod_owned OR f.defense_cpc_core OR f.defense_cpc_dual OR f.contractor_owned)
        GROUP BY 1"""), {"s": first, "e": last}).mappings()
    return [Invention(r["application_id"], r["year"], r["owner"],
                      {k: bool(r[k]) for k in ("dod_funded", "dod_owned", "defense_cpc_core", "defense_cpc_dual", "contractor_owned")},
                      frozenset(r["areas"] or ())) for r in rows]


def hhi(counts: dict[str, float]) -> float:
    tot = sum(counts.values())
    return round(sum((v / tot * 100) ** 2 for v in counts.values()), 1) if tot else 0.0


def top_share(counts: dict[str, float], n: int) -> float:
    tot = sum(counts.values())
    return round(100 * sum(sorted(counts.values(), reverse=True)[:n]) / tot, 1) if tot else 0.0


def concentration(owners: list[tuple[str, str]], companies_only: bool = False) -> dict:
    """owners: (group, cohort) per invention with a known owner."""
    if companies_only:
        owners = [o for o in owners if o[1] not in ("government", "university")]
    by_group = Counter(g for g, _ in owners)
    cohorts = Counter(c for _, c in owners)
    cohort_of = dict(owners)
    n = len(owners)
    out = {"inventions": n, "organizations": len(by_group), "hhi": hhi(by_group),
           "top5": top_share(by_group, 5), "top10": top_share(by_group, 10), "top20": top_share(by_group, 20),
           "cohort_share": {c: round(100 * cohorts[c] / n, 1) if n else 0.0 for c in COHORTS}}
    if companies_only:
        # the organizations behind the top-10 share, so the statistic can be traced to names
        out["leaders"] = [{"group": g, "cohort": cohort_of[g], "inventions": v, "share": round(100 * v / n, 2)}
                          for g, v in by_group.most_common(10)]
    return out


def _owner(inv: Invention, view: str) -> tuple[str, str] | None:
    if not inv.owner:
        return None
    o = classify(inv.owner, on=date.today() if view == "owner" else date(inv.year, 7, 1), view=view)
    return o.group, o.cohort


def invention_metrics(session: Session, view: str = "original") -> dict:
    invs = inventions(session)
    last = max((i.year for i in invs), default=None)
    out: dict = {"unit": "distinct application (published application and grant counted once)",
                 "years": [FIRST_YEAR, last], "view": view, "definitions": {}}
    for name, pred in DEFINITIONS.items():
        sel = [i for i in invs if pred(i.flags)]
        by_year: dict[int, list] = defaultdict(list)
        unowned = Counter()
        for i in sel:
            o = _owner(i, view)
            if o is None:
                unowned[i.year] += 1
            else:
                by_year[i.year].append(o)
        years = []
        for y in range(FIRST_YEAR, (last or FIRST_YEAR) + 1):
            owners = by_year.get(y, [])
            all_c = concentration(owners)
            years.append({"year": y, "inventions_total": len(owners) + unowned[y], "owner_unknown": unowned[y],
                          **all_c, "companies": concentration(owners, companies_only=True)})
        out["definitions"][name] = {"years": years, "total": len(sel)}
    return out


def window_owners(invs: list[Invention], pred, years: tuple[int, int], view: str = "original",
                  area: str | None = None) -> list[tuple[str, str]]:
    out = []
    for i in invs:
        if years[0] <= i.year <= years[1] and pred(i.flags) and (area is None or area in i.areas):
            o = _owner(i, view)
            if o:
                out.append(o)
    return out
