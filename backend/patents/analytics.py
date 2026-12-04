"""Defense patent analytics over patents.doc_flags (read-only SQL).

Scopes (definitions are reported separately, never silently combined):
  defense_core               DoD-funded OR DoD-owned OR inherently military CPC class   (headline)
  dod_funded / dod_owned / us_gov_owned / defense_cpc_core / defense_cpc_dual
  contractor_owned           assignee is a DoD contractor (includes their commercial portfolios)
  contractor_defense         contractor_owned AND (core OR dual defense class)
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.patents.holders import HOLDER_COLS, HOLDER_JOIN, merge_holders

SCOPES = {
    "defense_core": "(f.dod_funded or f.dod_owned or f.defense_cpc_core)",
    "dod_funded": "f.dod_funded",
    "dod_owned": "f.dod_owned",
    "us_gov_owned": "f.us_gov_owned",
    "defense_cpc_core": "f.defense_cpc_core",
    "defense_cpc_dual": "f.defense_cpc_dual",
    "contractor_owned": "f.contractor_owned",
    "contractor_defense": "(f.contractor_owned and (f.defense_cpc_core or f.defense_cpc_dual))",
}
PATENTSVIEW_END = date(2024, 12, 31)
# Filing-year counts lag: grants take years to issue, applications ~18 months to publish. A filing year is treated as
# complete this many years before the last full publication year (calibrated on the PatentsView release, which ended
# 2024: grants complete through 2019, applications through 2022).
FILING_LAG = {"g": 5, "p": 2}


def coverage(session: Session) -> dict:
    """Data end per document kind (latest weekly USPTO file loaded, else the PatentsView end) and the last year
    that is complete for each kind and year basis."""
    ends = {k: PATENTSVIEW_END for k in ("g", "p")}
    for product, d in session.execute(text("select product, max(file_date) from patents.bulk_files group by 1")).all():
        ends["g" if product == "PTGRXML" else "p"] = max(d, PATENTSVIEW_END)
    out = {"data_end": {k: v.isoformat() for k, v in ends.items()}, "complete_through": {}}
    for k, end in ends.items():
        last_full = end.year if end >= date(end.year, 12, 24) else end.year - 1
        out["complete_through"][(k, "issue")] = last_full
        out["complete_through"][(k, "filing")] = last_full - FILING_LAG[k]
    return out

METHODOLOGY = {
    "source": "USPTO PatentsView final release (through 2024-12-31; DOI 10.5281/zenodo.15783125, CC-BY-4.0) and, from "
              "2025, USPTO weekly full-text XML (grants and pre-grant publications, data.uspto.gov). Technology classes "
              "for every year come from one USPTO CPC Master Classification File vintage.",
    "definitions": {
        "defense_core": "DoD-funded (federal-interest statement names a DoD component) OR DoD-owned (assignee is the "
                        "US government via a DoD component) OR an inherently military CPC class (F41, F42, G21J, B63G, H04K)",
        "contractor_owned": "assignee matches (normalized name) a company with >= 3 announced DoD award actions; includes "
                            "commercial portfolios, so it is reported separately and as contractor_defense",
        "contractor_defense": "contractor-owned patents that also carry a defense or dual-use CPC class",
    },
    "caveats": [
        "Granted patents are counted by filing year (closest to when the invention was made) or grant year. Filing-year "
        "counts after ~2019 (grants) and ~2022 (applications) are incomplete because of examination and publication lag.",
        "Inventions under secrecy orders are never published; defense counts are a floor.",
        "Government ownership = a US federal assignee (decided on the as-printed name; PatentsView's disambiguated names "
        "merge some agencies, e.g. Commerce patents under an Air Force entity) OR a federal applicant. Since the 2012 "
        "AIA the owner may appear only as applicant, so government-owned application counts rise sharply 2013-2018 "
        "partly because ownership became visible at publication, not only because of more inventions.",
        "Federal-interest statements are self-reported by applicants and their completeness has varied over time.",
        "Patent counts measure patenting activity, not innovation value. CPC classes are reassigned over time "
        "(current CPC is used throughout).",
        "Federal funding agencies are coded from the statement text by one deterministic rule set for all years "
        "(PatentsView's own coding is kept for comparison). Checked against PatentsView in 1985, 1995, 2005, 2015 and "
        "2024, the rules find 97.7-99.6% of PatentsView's DoD-funded patents; the patents only the rules flag were, in a "
        "sample of 25, all genuine DoD funding PatentsView missed (contract-number-only statements, misspelled agency "
        "names), so PatentsView's DoD counts run a few percent low. Its remaining DoD-only cases are mostly mis-codings "
        "(Homeland Security, ARPA-E, FBI, Coast Guard coded as DoD). DoD components agree 98-100% in every checked year "
        "when PatentsView labels are only counted if the statement text supports them; PatentsView's 2024 labels add "
        "'Army Research Office' to Air Force, Navy and DARPA statements (raw 2024 agreement 75%, text-supported 97.9%). "
        "Funding is attributed to the agency named as the funder, not the contracting office that issued the number.",
        "2025 onward is parsed from USPTO weekly XML. On a December 2024 week covered by both sources, filing/grant "
        "dates and application numbers agree 100%, assignee presence 99.5-100%, and federal-interest statements 100% "
        "(grants) and 96% (applications; the gap is non-US funding statements PatentsView kept). Assignee names are "
        "not disambiguated after 2024, so name variants are joined by the normalized name key.",
    ],
}


def _rows(session: Session, sql: str, **p) -> list[dict]:
    out = []
    for r in session.execute(text(sql), p).mappings():
        out.append({k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return out


def _year_col(basis: str) -> str:
    return "f.issue_year" if basis == "issue" else "f.filing_year"


def overview(session: Session) -> dict:
    cov = coverage(session)
    counts = session.execute(text(f"""
        select f.kind,
               count(*) filter (where {SCOPES['defense_core']}) defense_core,
               count(*) filter (where f.dod_funded) dod_funded, count(*) filter (where f.dod_owned) dod_owned,
               count(*) filter (where f.us_gov_owned) us_gov_owned,
               count(*) filter (where f.defense_cpc_core) defense_cpc_core,
               count(*) filter (where f.defense_cpc_dual) defense_cpc_dual,
               count(*) filter (where f.contractor_owned) contractor_owned,
               count(*) filter (where {SCOPES['contractor_defense']}) contractor_defense,
               count(*) filter (where f.linked_contract_ids is not null) linked_to_announced_contracts,
               min(f.filing_year) first_filing_year, max(f.issue_year) last_issue_year
        from patents.doc_flags f group by 1""")).mappings().all()
    totals = dict(session.execute(text("select kind, count(*) from patents.documents group by 1")).all())
    return {"by_kind": {r["kind"]: dict(r) for r in counts}, "all_documents": totals,
            "data_end": max(cov["data_end"].values()), "data_end_by_kind": cov["data_end"],
            "complete_through": {f"{k}_{b}": v for (k, b), v in cov["complete_through"].items()},
            "methodology": METHODOLOGY}


def timeseries(session: Session, kind: str = "g", basis: str = "filing", start: int = 1990) -> dict:
    ct = coverage(session)["complete_through"][(kind, basis)]
    yc = _year_col(basis)
    sel = ",\n".join(f"count(*) filter (where {cond}) as {name}" for name, cond in SCOPES.items())
    rows = _rows(session, f"""
        select {yc} as year, {sel}
        from patents.doc_flags f where f.kind = :k and {yc} >= :s group by 1 order by 1""", k=kind, s=start)
    dcol = "issue_date" if basis == "issue" else "filing_date"
    totals = dict(session.execute(text(f"""
        select extract(year from {dcol})::int, count(*) from patents.documents
        where kind = :k and {dcol} >= make_date(:s, 1, 1) group by 1"""), {"k": kind, "s": start}).all())
    for r in rows:
        r["all_patents"] = totals.get(r["year"], 0)
        r["defense_core_share"] = round(r["defense_core"] / r["all_patents"], 5) if r["all_patents"] else None
        r["complete"] = r["year"] <= ct
    return {"kind": kind, "basis": basis, "rows": rows, "complete_through": ct,
            "methodology": METHODOLOGY}


def agencies(session: Session, kind: str = "g", start: int = 1990, basis: str = "filing") -> dict:
    yc = _year_col(basis)
    funded = _rows(session, f"""
        select {yc} as year, comp as component, count(*) n
        from patents.doc_flags f, unnest(f.dod_components) comp
        where f.kind = :k and f.dod_funded and {yc} >= :s group by 1, 2 order by 1, 3 desc""", k=kind, s=start)
    owned = _rows(session, """
        select f.dod_owner_component as component, count(*) n, min(f.filing_year) first_year, max(f.filing_year) last_year
        from patents.doc_flags f where f.kind = :k and f.dod_owned group by 1 order by 2 desc""", k=kind)
    other_gov = _rows(session, """
        select c.level_one as agency, count(distinct c.doc_id) n
        from patents.gov_interest_coded c
        join patents.documents d on d.kind = c.kind and d.doc_id = c.doc_id
        where c.kind = :k and d.filing_date >= make_date(:s, 1, 1) group by 1 order by 2 desc limit 15""", k=kind, s=start)
    return {"dod_funded_by_component_year": funded, "dod_owned_by_component": owned,
            "federal_funding_by_department": other_gov, "methodology": METHODOLOGY}


def topics(session: Session, kind: str = "g", basis: str = "filing", scope: str = "defense_core", start: int = 1995) -> dict:
    yc = _year_col(basis)
    cond = SCOPES.get(scope, SCOPES["defense_core"])
    rows = _rows(session, f"""
        select {yc} as year, t as topic, count(*) n
        from patents.doc_flags f, unnest(f.topics) t
        where f.kind = :k and {cond} and {yc} >= :s group by 1, 2 order by 1, 2""", k=kind, s=start)
    end = coverage(session)["complete_through"][(kind, basis)]
    recent, prior = range(end - 4, end + 1), range(end - 9, end - 4)
    agg: dict[str, dict] = {}
    for r in rows:
        a = agg.setdefault(r["topic"], {"topic": r["topic"], "recent": 0, "prior": 0, "total": 0})
        a["total"] += r["n"]
        if r["year"] in recent:
            a["recent"] += r["n"]
        elif r["year"] in prior:
            a["prior"] += r["n"]
    growth = []
    for a in agg.values():
        a["growth_pct"] = round(100 * (a["recent"] - a["prior"]) / a["prior"], 1) if a["prior"] else None
        a["recent_window"] = f"{recent.start}-{recent.stop - 1}"
        a["prior_window"] = f"{prior.start}-{prior.stop - 1}"
        growth.append(a)
    growth.sort(key=lambda a: (a["growth_pct"] is None, -(a["growth_pct"] or 0)))
    return {"scope": scope, "kind": kind, "basis": basis, "rows": rows, "growth": growth,
            "complete_through": end, "methodology": METHODOLOGY}


def cpc_growth(session: Session, kind: str = "g", scope: str = "defense_core", level: str = "subclass", limit: int = 25) -> dict:
    end = coverage(session)["complete_through"][(kind, "filing")]
    col = "c.subclass" if level == "subclass" else "c.cpc_group"
    cond = SCOPES.get(scope, SCOPES["defense_core"])
    rows = _rows(session, f"""
        with x as (
            select {col} code,
                   count(distinct (f.kind, f.doc_id)) filter (where f.filing_year between :e - 4 and :e) recent,
                   count(distinct (f.kind, f.doc_id)) filter (where f.filing_year between :e - 9 and :e - 5) prior
            from patents.doc_flags f join patents.cpc c on c.kind = f.kind and c.doc_id = f.doc_id
            where f.kind = :k and {cond} group by 1)
        select x.code, t.title, x.recent, x.prior,
               case when x.prior > 0 then round(100.0 * (x.recent - x.prior) / x.prior, 1) end growth_pct
        from x left join patents.cpc_titles t on t.level = :lvl and t.code = x.code
        where x.recent + x.prior >= 50
        order by growth_pct desc nulls last limit :lim""", k=kind, e=end, lvl=level, lim=limit)
    return {"scope": scope, "level": level, "recent_window": f"{end - 4}-{end}", "prior_window": f"{end - 9}-{end - 5}",
            "rows": rows, "methodology": METHODOLOGY}


def assignees(session: Session, kind: str = "g", scope: str = "defense_core", start: int = 2010, end: int | None = None,
              limit: int = 25, basis: str = "filing") -> dict:
    """Uses the first-listed assignee and owner type precomputed in doc_flags (see flags.OWNER_TYPE_SQL).
    The ranking and the owner mix follow `basis`; concentration and entrants stay on filing year."""
    end = end or coverage(session)["complete_through"][(kind, basis)]
    yc = _year_col(basis)
    cond = SCOPES.get(scope, SCOPES["defense_core"])
    # counted per spelling, then merged per holder (backend/patents/holders.py); the long tail beyond the
    # first few thousand spellings cannot reach the top of the ranking
    top = merge_holders(_rows(session, f"""
        select coalesce(f.first_assignee_name, '(unassigned)') name, f.owner_type, {HOLDER_COLS}, count(*) n
        from patents.doc_flags f {HOLDER_JOIN}
        where f.kind = :k and {cond} and {yc} between :s and :e
        group by 1, 2, 3, 4 order by 5 desc limit 5000""", k=kind, s=start, e=end), ("n",), limit)
    mix = _rows(session, f"""
        select {yc} as year, f.owner_type, count(*) n
        from patents.doc_flags f
        where f.kind = :k and {cond} and {yc} >= 1995
        group by 1, 2 order by 1, 2""", k=kind)
    conc = _rows(session, f"""
        with per as (
            select f.filing_year as year, coalesce(f.first_assignee_id, 'none:' || f.doc_id) who, count(*) n
            from patents.doc_flags f
            where f.kind = :k and {cond} and f.filing_year >= 1995 group by 1, 2),
        ranked as (select *, row_number() over (partition by year order by n desc) rn,
                          sum(n) over (partition by year) tot from per)
        select year, max(tot) total, round(sum(n) filter (where rn <= 10)::numeric / max(tot), 4) top10_share,
               round(sum((n::numeric / tot) ^ 2) * 10000, 0) hhi
        from ranked group by year order by year""", k=kind)
    entrants = _rows(session, f"""
        with firsts as (
            select f.first_assignee_id, min(f.filing_year) y from patents.doc_flags f
            where f.kind = :k and {cond} and f.first_assignee_id is not null group by 1)
        select y as year, count(*) new_assignees from firsts where y >= 1995 group by 1 order by 1""", k=kind)
    return {"scope": scope, "window": f"{start}-{end}", "top_assignees": top, "owner_mix_by_year": mix,
            "concentration_by_year": conc, "new_assignees_by_year": entrants, "methodology": METHODOLOGY}


def contractors(session: Session, kind: str = "g", limit: int = 30) -> dict:
    end = coverage(session)["complete_through"][(kind, "filing")]
    rows = _rows(session, f"""
        with pats as (
            select g as group_id, count(*) all_patents,
                   count(*) filter (where f.defense_cpc_core or f.defense_cpc_dual) defense_class_patents,
                   count(*) filter (where f.dod_funded) dod_funded_patents,
                   count(*) filter (where f.filing_year between :e - 4 and :e) recent,
                   count(*) filter (where f.filing_year between :e - 9 and :e - 5) prior
            from patents.doc_flags f, unnest(f.contractor_group_ids) g where f.kind = :k group by 1),
        awards as (
            select coalesce(c.parent_company_id, c.id) group_id, count(distinct a.id) award_actions,
                   sum(a.counted_value) filter (where a.company_count = 1) direct_award_value
            from award_actions a join award_companies ac on ac.award_action_id = a.id
            join companies c on c.id = ac.company_id
            where a.published_at is not null and a.action_type <> 'correction' group by 1)
        select co.id company_id, co.canonical_name, p.all_patents, p.defense_class_patents, p.dod_funded_patents,
               p.recent, p.prior,
               case when p.prior > 0 then round(100.0 * (p.recent - p.prior) / p.prior, 1) end growth_pct,
               w.award_actions, w.direct_award_value
        from pats p join companies co on co.id = p.group_id left join awards w on w.group_id = p.group_id
        order by p.defense_class_patents desc, p.all_patents desc limit :lim""", k=kind, e=end, lim=limit)
    return {"kind": kind, "recent_window": f"{end - 4}-{end}", "prior_window": f"{end - 9}-{end - 5}",
            "rows": rows, "methodology": METHODOLOGY}


def contract_links(session: Session, limit: int = 30) -> dict:
    by_year = _rows(session, """
        select f.filing_year as year, count(*) patents, count(distinct c) contracts
        from patents.doc_flags f, unnest(f.linked_contract_ids) c where f.filing_year >= 1995 group by 1 order by 1""")
    top = _rows(session, """
        select ct.id contract_id, ct.display_number, count(distinct (f.kind, f.doc_id)) patents,
               min(ct.first_observed_date) first_announced, ct.contract_description,
               (select string_agg(distinct ac.published_name, '; ') from award_actions a
                  join award_companies ac on ac.award_action_id = a.id where a.contract_id = ct.id) contractors
        from patents.doc_flags f, unnest(f.linked_contract_ids) cid join contracts ct on ct.id = cid
        group by ct.id, ct.display_number, ct.contract_description order by 3 desc limit :lim""", lim=limit)
    return {"by_year": by_year, "top_contracts": top, "methodology": METHODOLOGY}
