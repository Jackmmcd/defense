"""Research question 2: who receives DoD research and procurement money?

Source: USAspending.gov (FPDS), DoD as awarding agency, contract award types A-D, net obligations by recipient and
federal fiscal year. Obligations, not announced ceilings; one row per recipient per year, so modifications add to the
recipient's obligations instead of counting as new awards. Scopes split by Product and Service Code:
  rd       PSC 'Research and Development' (A codes)
  product  PSC 'Product' (numeric codes): the production / hardware proxy
  service  PSC 'Service'
  all      every contract obligation
Other Transaction obligations come from the FPDS OT harvest (fpds_ot_transactions), prototype and production
separately; consortium agreements stay with the consortium manager and are flagged as unresolved performers.

Market shares use the full DoD obligation total of each scope as the denominator. Concentration uses the top
TOP_N recipients per year and scope (the remainder is a long tail of small recipients whose contribution to HHI is
negligible; the share they hold is reported).
"""
from __future__ import annotations

import logging
import time
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.db import get_engine
from backend.enrichment.usaspending import CONTRACT_TYPE_CODES, DOD_TOPTIER, UsaspendingClient
from backend.industrial_base.cohorts import COHORTS, classify, is_consortium_manager, is_pandemic_response
from backend.industrial_base.invention import hhi, top_share

log = logging.getLogger("industrial_base.procurement")
FIRST_FY, LAST_FY = 2016, 2026
TOP_N = 1000
SCOPES = {"all": None, "rd": "Research and Development", "product": "Product", "service": "Service"}


def _filters(fy0: int, fy1: int, scope: str) -> dict:
    f = {"time_period": [{"start_date": f"{fy0 - 1}-10-01", "end_date": f"{fy1}-09-30"}],
         "agencies": [{"type": "awarding", "tier": "toptier", "name": DOD_TOPTIER}],
         "award_type_codes": CONTRACT_TYPE_CODES}
    if SCOPES[scope]:
        f["psc_codes"] = {"require": [[SCOPES[scope]]]}
    return f


def _call(client: UsaspendingClient, path: str, payload: dict, tries: int = 5) -> dict:
    """USAspending drops connections under load; retry with growing waits (30s, 60s, 120s, 240s)."""
    for attempt in range(tries):
        try:
            return client.request_json("POST", path, payload)
        except Exception as e:
            if attempt == tries - 1:
                raise
            wait = 30 * 2 ** attempt
            log.warning("ib-fetch %s failed (%s); retry in %ds", path, e, wait)
            time.sleep(wait)
    return {}


def fetch(first: int = FIRST_FY, last: int = LAST_FY, scopes: list[str] | None = None, top_n: int = TOP_N) -> dict:
    """Download DoD obligation totals and top recipients per fiscal year and scope into research.*"""
    client, eng = UsaspendingClient(), get_engine()
    stats = Counter()
    try:
        for scope in scopes or list(SCOPES):
            tot = _call(client, "search/spending_over_time/", {"group": "fiscal_year", "filters": _filters(first, last, scope)})
            with eng.begin() as conn:
                for r in tot.get("results", []):
                    conn.execute(text("""INSERT INTO research.scope_totals (fiscal_year, scope, amount) VALUES (:fy, :s, :a)
                                         ON CONFLICT (fiscal_year, scope) DO UPDATE SET amount = EXCLUDED.amount, fetched_at = now()"""),
                                 {"fy": int(r["time_period"]["fiscal_year"]), "s": scope, "a": r.get("aggregated_amount") or 0})
            for fy in range(first, last + 1):
                rows, page = [], 1
                while len(rows) < top_n:
                    d = _call(client, "search/spending_by_category/recipient/",
                              {"filters": _filters(fy, fy, scope), "limit": 100, "page": page})
                    rows.extend(d.get("results") or [])
                    if not (d.get("page_metadata") or {}).get("hasNext"):
                        break
                    page += 1
                with eng.begin() as conn:
                    conn.execute(text("DELETE FROM research.recipient_obligations WHERE fiscal_year = :fy AND scope = :s"),
                                 {"fy": fy, "s": scope})
                    for i, r in enumerate(rows[:top_n], 1):
                        conn.execute(text("""INSERT INTO research.recipient_obligations
                                             (fiscal_year, scope, rank, recipient_name, uei, amount)
                                             VALUES (:fy, :s, :k, :n, :u, :a)"""),
                                     {"fy": fy, "s": scope, "k": i, "n": r.get("name"), "u": r.get("uei"), "a": r.get("amount") or 0})
                stats[scope] += len(rows[:top_n])
                log.info("ib-fetch %s FY%d: %d recipients", scope, fy, len(rows[:top_n]))
    finally:
        client.close()
    return dict(stats)


# ---------------------------------------------------------------------------------------------------- metrics ---
def _fy_mid(fy: int) -> date:
    return date(fy, 3, 31)


def procurement_metrics(session: Session, view: str = "original") -> dict:
    totals = {(fy, s): float(a) for fy, s, a in session.execute(text("SELECT fiscal_year, scope, amount FROM research.scope_totals"))}
    rows = session.execute(text("SELECT fiscal_year, scope, recipient_name, amount FROM research.recipient_obligations")).all()
    by: dict[tuple[int, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    cohort_by: dict[tuple[int, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    pandemic: dict[tuple[int, str], float] = defaultdict(float)
    for fy, scope, name, amount in rows:
        o = classify(name, on=_fy_mid(fy), view=view)
        v = float(amount or 0)
        if v <= 0:
            continue
        by[(fy, scope)][o.group] += v
        cohort_by[(fy, scope)][o.cohort] += v
        if is_pandemic_response(name):
            pandemic[(fy, scope)] += v
    out = {"source": "USAspending.gov (FPDS), DoD contracts A-D, net obligations", "top_n": TOP_N, "view": view,
           "scopes": {}}
    for scope in SCOPES:
        years = []
        for fy in range(FIRST_FY, LAST_FY + 1):
            g = by.get((fy, scope))
            total = totals.get((fy, scope))
            if not g or not total:
                continue
            covered = sum(g.values())
            years.append({
                "fiscal_year": fy, "total": round(total), "top_n_share": round(100 * covered / total, 1),
                "hhi": round(sum((v / total * 100) ** 2 for v in g.values()), 1),
                "top5": round(100 * sum(sorted(g.values(), reverse=True)[:5]) / total, 1),
                "top10": round(100 * sum(sorted(g.values(), reverse=True)[:10]) / total, 1),
                "top20": round(100 * sum(sorted(g.values(), reverse=True)[:20]) / total, 1),
                "groups_in_top_n": len(g),
                "cohort_share": {c: round(100 * cohort_by[(fy, scope)].get(c, 0) / total, 2) for c in COHORTS},
                "pandemic_response_share": round(100 * pandemic[(fy, scope)] / total, 2),
                # same shares with COVID-19 vaccine/therapeutic makers removed from numerator and denominator
                "cohort_share_ex_pandemic": {c: round(100 * (cohort_by[(fy, scope)].get(c, 0) - (pandemic[(fy, scope)] if c == "other" else 0))
                                                      / ((total - pandemic[(fy, scope)]) or 1), 2) for c in COHORTS},
                "cohort_dollars": {c: round(cohort_by[(fy, scope)].get(c, 0)) for c in COHORTS},
                "leaders": _leaders(g, total, fy),
            })
        out["scopes"][scope] = years
    out["ot"] = ot_metrics(session, view)
    return out


def _leaders(groups: dict[str, float], total: float, fy: int, n: int = 10) -> list[dict]:
    """The largest recipient groups of a fiscal year with their share of the full total (named drill-down)."""
    top = sorted(groups.items(), key=lambda kv: -kv[1])[:n]
    return [{"group": g, "cohort": classify(g, on=_fy_mid(fy)).cohort, "dollars": round(v),
             "share": round(100 * v / total, 2) if total else 0.0} for g, v in top]


def ot_metrics(session: Session, view: str = "original") -> dict:
    """Other Transaction obligations by fiscal year, prototype vs production, by cohort. Consortium agreements are
    kept apart: the vendor is the consortium manager, the performing company is unresolved."""
    rows = session.execute(text("""
        SELECT t.fiscal_year, coalesce(a.type_of_agreement, 'UNKNOWN') AS kind, t.vendor_name, t.parent_uei_name,
               coalesce(a.is_consortium, false) AS consortium, sum(t.obligated_amount) AS amount
        FROM fpds_ot_transactions t LEFT JOIN fpds_ot_agreements a ON a.piid = t.piid
        WHERE t.fiscal_year BETWEEN :s AND :e GROUP BY 1, 2, 3, 4, 5"""), {"s": FIRST_FY, "e": LAST_FY}).all()
    acc: dict[tuple[int, str], dict] = defaultdict(lambda: {"total": 0.0, "consortium": 0.0, "groups": defaultdict(float),
                                                          "cohorts": defaultdict(float)})
    for fy, kind, vendor, parent, consortium, amount in rows:
        v = float(amount or 0)
        k = "prototype" if "PROTOTYPE" in kind else "production" if "PRODUCTION" in kind else "other"
        a = acc[(fy, k)]
        a["total"] += v
        if is_consortium_manager(vendor) or is_consortium_manager(parent):
            a["consortium"] += v                       # performer unresolved
            continue
        o = classify(parent or vendor, on=_fy_mid(fy), view=view)
        a["groups"][o.group] += v
        a["cohorts"][o.cohort] += v
    out = {}
    for (fy, k), a in sorted(acc.items()):
        tot = a["total"] or 1
        out.setdefault(k, []).append({
            "fiscal_year": fy, "total": round(a["total"]), "consortium_unresolved_share": round(100 * a["consortium"] / tot, 1),
            "hhi_resolved": hhi(a["groups"]), "top10_resolved": top_share(a["groups"], 10),
            "leaders": _leaders(a["groups"], tot, fy),
            "cohort_share": {c: round(100 * a["cohorts"].get(c, 0) / tot, 2) for c in COHORTS}})
    return out
