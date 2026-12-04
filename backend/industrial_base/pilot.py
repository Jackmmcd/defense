"""Focused empirical test: one technology market, all three stages, and the relationships between them.

The market is defined once and applied to both sides:
  patents   tech.patent_areas (shared lens, config/tech_areas.yaml), restricted to defense-relevant inventions
  awards    USAspending DoD awards whose description matches the same market terms (contracts by PSC scope, and
            grants), plus FPDS Other Transaction agreements and daily announcements matching the terms
Stage of an award:
  research    R&D PSC with stage digit 1-3 (basic, applied, advanced technology development) and grants
  prototype   R&D PSC stage 4-5 (advanced component development & prototypes, system development & demonstration),
              prototype OTs
  production  Product PSC, production OTs
  services    non-R&D service PSC (sustainment, support); not counted as production
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import COHORTS, classify
from backend.industrial_base.invention import DEFINITIONS, hhi, inventions, top_share

log = logging.getLogger("industrial_base.pilot")

MARKETS = {
    "directed_energy": {
        "name": "Directed energy (high-energy lasers and high-power microwave)",
        "area": "directed_energy",
        "keywords": ["directed energy", "high energy laser", "high power microwave", "laser weapon",
                     "high-energy laser", "high-power microwave"],
        "text": r"directed[- ]energy|high[- ]energy laser|high[- ]power(ed)? microwave|laser weapon|\bHEL\b|\bHPM\b",
        # Patents (validated in the pilot: the broader shared 'directed_energy' area also caught stun guns
        # F41H13/0012-0037 and commercial lidar/data-centre lasers H01S3, so the pilot uses this narrower rule):
        #   directed-energy weapon classes F41H13/0043-0093 (laser, microwave, RF, acoustic, bright light, EMP);
        #   lasers H01S3 only when DoD-funded or DoD-owned; or HEL/HPM terms in the title or abstract.
        "patent_cpc_regex": r"^F41H13/00(4[3-9]|[5-9])",
        "patent_dod_cpc_regex": r"^H01S3/",
        "patent_text": r"directed[- ]energy weapon|high[- ]energy laser|high[- ]power(ed)? microwave|laser weapon|counter[- ]?(uas|drone).{0,40}laser",
    },
}
PATENT_DEFS = ("defense_core", "defense_cpc_dual", "contractor_defense")
WINDOWS = ((2016, 2019), (2020, 2023))


def _defense_any(flags: dict) -> bool:
    return any(DEFINITIONS[d](flags) for d in PATENT_DEFS)


def patent_side(session: Session, market: str = "directed_energy", invs=None) -> dict:
    m = MARKETS[market]
    invs = invs if invs is not None else inventions(session)
    apps = market_applications(session, market)
    sel = [i for i in invs if i.application_id in apps and _defense_any(i.flags)]
    by_def = {d: sum(1 for i in sel if DEFINITIONS[d](i.flags)) for d in PATENT_DEFS}
    windows = []
    holders: dict[str, Counter] = defaultdict(Counter)
    cohort_of: dict[str, str] = {}
    for w in WINDOWS:
        owners = []
        unknown = 0
        for i in sel:
            if not (w[0] <= i.year <= w[1]):
                continue
            if not i.owner:
                unknown += 1
                continue
            o = classify(i.owner, on=date(i.year, 7, 1))
            owners.append(o)
            holders[o.group][f"{w[0]}-{w[1]}"] += 1
            cohort_of[o.group] = o.cohort
        groups = Counter(o.group for o in owners)
        cos = Counter(o.cohort for o in owners)
        companies = Counter(o.group for o in owners if o.cohort not in ("government", "university"))
        n = len(owners)
        windows.append({"window": f"{w[0]}-{w[1]}", "inventions": n + unknown, "owner_unknown": unknown,
                        "organizations": len(groups), "hhi": hhi(groups), "top5": top_share(groups, 5),
                        "companies_hhi": hhi(companies), "companies_top5": top_share(companies, 5),
                        "cohort_share": {c: round(100 * cos[c] / n, 1) if n else 0 for c in COHORTS}})
    top = sorted(holders.items(), key=lambda kv: -sum(kv[1].values()))[:25]
    small = [g for g, c in holders.items() if cohort_of[g] in ("other", "neo_prime") and sum(c.values()) >= 3]
    return {"market": market, "name": m["name"], "inventions": len(sel), "by_definition": by_def, "windows": windows,
            "top_holders": [{"group": g, "cohort": cohort_of[g], **dict(c), "total": sum(c.values())} for g, c in top],
            "smaller_inventors": sorted(small, key=lambda g: -sum(holders[g].values())),
            "definition": "directed-energy weapon classes (F41H13/0043-0093), DoD-funded or DoD-owned lasers (H01S3), or "
                          "HEL/HPM terms in title/abstract; defense-relevant inventions only"}


def market_applications(session: Session, market: str = "directed_energy") -> set[str]:
    """Application ids of inventions in the market (any document of the application qualifies)."""
    m = MARKETS[market]
    rows = session.execute(text("""
        WITH docs AS (
            SELECT c.kind, c.doc_id FROM tech.patent_cpc c WHERE c.cpc_group ~ :cpc
            UNION
            SELECT c.kind, c.doc_id FROM tech.patent_cpc c JOIN patents.doc_flags f USING (kind, doc_id)
            WHERE c.cpc_group ~ :dodcpc AND (f.dod_funded OR f.dod_owned)
            UNION
            SELECT d.kind, d.doc_id FROM patents.documents d JOIN patents.doc_flags f USING (kind, doc_id)
            LEFT JOIN patents.abstracts a USING (kind, doc_id)
            WHERE f.filing_year >= 2010 AND (d.title ~* :txt OR a.abstract ~* :txt))
        SELECT DISTINCT d.application_id FROM docs JOIN patents.documents d USING (kind, doc_id)
        WHERE d.application_id IS NOT NULL"""),
        {"cpc": m["patent_cpc_regex"], "dodcpc": m["patent_dod_cpc_regex"], "txt": m["patent_text"]}).scalars()
    return set(rows)


def pilot_patent_docs(session: Session, market: str = "directed_energy") -> list[dict]:
    """Granted patents in the market (for citation analysis), with owner and year."""
    m = MARKETS[market]
    return [dict(r._mapping) for r in session.execute(text("""
        SELECT DISTINCT f.doc_id, f.filing_year, f.first_assignee_name AS owner, f.dod_funded
        FROM tech.patent_areas a JOIN patents.doc_flags f ON f.kind = a.kind AND f.doc_id = a.doc_id
        WHERE a.kind = 'g' AND a.area = :area
          AND (f.dod_funded OR f.dod_owned OR f.defense_cpc_core OR f.defense_cpc_dual OR f.contractor_owned)"""),
        {"area": m["area"]})]


# ------------------------------------------------------------------------------------------------- award side ---
GRANT_TYPES = ["02", "03", "04", "05"]
AWARD_FIELDS = ["Award ID", "Recipient Name", "Recipient UEI", "Award Amount", "Start Date", "Awarding Sub Agency",
                "Description", "generated_internal_id"]
RD_STAGE = {"1": "research", "2": "research", "3": "research", "4": "prototype", "5": "prototype",
            "6": "research", "7": "prototype"}   # 6 = RDT&E management support, 7 = operational systems development


def _fy(d: str | None) -> int | None:
    if not d:
        return None
    y, m = int(d[:4]), int(d[5:7])
    return y + 1 if m >= 10 else y


def fetch_awards(market: str = "directed_energy", first_fy: int = 2016, last_fy: int = 2026, max_pages: int = 10) -> dict:
    """USAspending DoD awards matching the market keywords, by scope, into research.market_awards."""
    from backend.enrichment.usaspending import CONTRACT_TYPE_CODES, DOD_TOPTIER, UsaspendingClient
    from backend.db import get_engine
    from backend.industrial_base.procurement import _call
    m = MARKETS[market]
    client, eng = UsaspendingClient(), get_engine()
    scopes = [("contract", "rd", CONTRACT_TYPE_CODES, "Research and Development"),
              ("contract", "product", CONTRACT_TYPE_CODES, "Product"),
              ("contract", "service", CONTRACT_TYPE_CODES, "Service"),
              ("grant", "grant", GRANT_TYPES, None)]
    stats = Counter()
    try:
        for kind, scope, types, psc in scopes:
            f = {"keywords": m["keywords"], "award_type_codes": types,
                 "time_period": [{"start_date": f"{first_fy - 1}-10-01", "end_date": f"{last_fy}-09-30"}],
                 "agencies": [{"type": "awarding", "tier": "toptier", "name": DOD_TOPTIER}]}
            if psc:
                f["psc_codes"] = {"require": [[psc]]}
            page = 1
            while page <= max_pages:
                d = _call(client, "search/spending_by_award/", {"filters": f, "fields": AWARD_FIELDS, "limit": 100,
                                                                "page": page, "sort": "Award Amount", "order": "desc"})
                rows = d.get("results") or []
                with eng.begin() as conn:
                    for r in rows:
                        gid = r.get("generated_internal_id")
                        if not gid:
                            continue
                        psc_code, stage = None, {"product": "production", "service": "services", "grant": "research"}.get(scope)
                        if scope == "rd":
                            try:
                                det = client.request_json("GET", f"awards/{gid}/")
                                psc_code = ((det.get("latest_transaction_contract_data") or {}).get("product_or_service_code")
                                            or (det.get("psc_hierarchy") or {}).get("base_code", {}).get("code"))
                            except Exception:
                                psc_code = None
                            stage = RD_STAGE.get((psc_code or "")[-1:], "research") if psc_code else "research"
                        conn.execute(text("""
                            INSERT INTO research.market_awards (market, generated_id, award_id, award_kind, recipient_name, uei,
                                amount, start_date, fiscal_year, awarding_subagency, psc_code, stage, description, matched_terms)
                            VALUES (:mk, :g, :aid, :k, :rn, :u, :amt, :sd, :fy, :sub, :psc, :st, :d, :terms)
                            ON CONFLICT (market, generated_id) DO UPDATE SET amount = EXCLUDED.amount, stage = EXCLUDED.stage,
                                psc_code = coalesce(EXCLUDED.psc_code, research.market_awards.psc_code)"""),
                            {"mk": market, "g": gid, "aid": r.get("Award ID"), "k": kind, "rn": r.get("Recipient Name"),
                             "u": r.get("Recipient UEI"), "amt": r.get("Award Amount"), "sd": r.get("Start Date"),
                             "fy": _fy(r.get("Start Date")), "sub": r.get("Awarding Sub Agency"), "psc": psc_code, "st": stage,
                             "d": r.get("Description"), "terms": ", ".join(m["keywords"])})
                        stats[scope] += 1
                if not (d.get("page_metadata") or {}).get("hasNext"):
                    break
                page += 1
            log.info("pilot %s %s: %d awards", market, scope, stats[scope])
    finally:
        client.close()
    return dict(stats)


def matches(market: str, s: str | None) -> bool:
    return bool(s and re.search(MARKETS[market]["text"], s, re.I))
