"""Neo-prime analytics: how fast new defense-technology companies are winning DoD money, through which
instruments, from whom, for which national-security priorities, and whether they patent.

Money is DoD obligations by fiscal year from two public systems:
  contracts  USAspending (FPDS contracts, award types A-D), attributed by recipient UEI   -> neo.obligations_year
  OTs        FPDS Other Transaction agreements (not in USAspending), attributed by UEI     -> fpds_ot_transactions
The latest fiscal year is provisional: DoD contract data is published with a 90-day delay.
"""
from __future__ import annotations

import time
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.neo.fetch import config, last_fy
from backend.tech import taxonomy as tx

_CACHE: dict = {}
TTL = 600
AWARD_FILTER = "a.published_at is not null and a.action_type <> 'correction'"


def _cached(key, fn):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    v = fn()
    _CACHE[key] = (time.time(), v)
    return v


def _rows(s: Session, sql: str, **p) -> list[dict]:
    return [dict(r) for r in s.execute(text(sql), p).mappings()]


def _fy_provisional(today: date | None = None) -> int:
    """Fiscal year whose data is still filling in (DoD's 90-day FPDS publication delay)."""
    t = today or date.today()
    fy = last_fy(t)
    # the FY that ended on Sep 30 is provisional until ~Jan 1 (90 days after its end)
    return fy - 1 if t.month in (10, 11, 12) else fy


def ot_coverage(s: Session) -> dict:
    r = s.execute(text("""select min(window_start), max(window_end) from fpds_harvest_windows where status = 'complete'""")).one()
    gaps = s.execute(text("""
        select count(*) from generate_series(cast(:a as date), cast(:b as date), interval '1 month') m
        where not exists (select 1 from fpds_harvest_windows w where w.status = 'complete'
                          and m::date between w.window_start and w.window_end)"""), {"a": r[0], "b": r[1]}).scalar() if r[0] else 0
    first_fy = (r[0].year + 1 if r[0] and r[0].month >= 10 else r[0].year) if r[0] else None
    return {"start": r[0].isoformat() if r[0] else None, "end": r[1].isoformat() if r[1] else None,
            "first_fy": first_fy, "months_missing": int(gaps or 0)}


def overview(s: Session) -> dict:
    return _cached(("overview",), lambda: _overview(s))


def _overview(s):
    c = config()
    cos = c["companies"]
    by_uei = {u: x["key"] for x in cos for u in x["ueis"]}
    prov = _fy_provisional()
    years = list(range(2016, prov + 1))          # stop at the provisional year; the new FY has barely begun
    cov = ot_coverage(s)

    usa = _rows(s, "select entity_key k, entity_kind kind, fiscal_year fy, amount::float a from neo.obligations_year")
    ot = _rows(s, """select uei, fiscal_year fy, sum(obligated_amount)::float a, count(distinct piid) agreements
                     from fpds_ot_transactions where uei = any(:u) group by 1, 2""", u=list(by_uei))
    ot_type = _rows(s, """
        select fiscal_year fy, coalesce(nullif(upper(type_of_agreement), ''), 'NOT STATED') t,
               sum(obligated_amount)::float a
        from fpds_ot_transactions where uei = any(:u) group by 1, 2""", u=list(by_uei))
    ot_all = {r["fy"]: r["a"] for r in _rows(s, """
        select fiscal_year fy, sum(obligated_amount)::float a from fpds_ot_transactions group by 1""")}
    new_ot = _rows(s, """
        select uei, extract(year from first_signed_date + interval '3 months')::int fy, count(*) n,
               sum(total_base_and_all_options_value)::float ceiling
        from fpds_ot_agreements where uei = any(:u) and first_signed_date is not null group by 1, 2""", u=list(by_uei))

    per = {x["key"]: {"contracts": {}, "ot": {}, "new_ot": {}, "new_ot_ceiling": {}} for x in cos}
    bench, dod = {}, {}
    for r in usa:
        if r["kind"] == "neo" and r["k"] in per:
            per[r["k"]]["contracts"][r["fy"]] = r["a"]
        elif r["kind"] == "benchmark":
            bench.setdefault(r["k"], {})[r["fy"]] = r["a"]
        elif r["kind"] == "dod_total":
            dod[r["fy"]] = r["a"]
    for r in ot:
        k = by_uei[r["uei"]]
        per[k]["ot"][r["fy"]] = per[k]["ot"].get(r["fy"], 0) + r["a"]
    for r in new_ot:
        k = by_uei[r["uei"]]
        per[k]["new_ot"][r["fy"]] = per[k]["new_ot"].get(r["fy"], 0) + r["n"]
        per[k]["new_ot_ceiling"][r["fy"]] = per[k]["new_ot_ceiling"].get(r["fy"], 0) + (r["ceiling"] or 0)

    seg_names = c["segments"]
    companies = []
    for x in cos:
        p = per[x["key"]]
        tot = {y: p["contracts"].get(y, 0) + p["ot"].get(y, 0) for y in years}
        r5 = sum(tot.get(y, 0) for y in range(prov - 5, prov))          # last 5 complete FYs
        p5 = sum(tot.get(y, 0) for y in range(prov - 10, prov - 5))
        last3 = range(prov - 3, prov)
        ot3 = sum(p["ot"].get(y, 0) for y in last3)
        all3 = sum(tot.get(y, 0) for y in last3)
        first = next((y for y in years if tot.get(y, 0) > 0), None)
        companies.append({
            "key": x["key"], "name": x["name"], "segment": x["segment"], "segment_name": seg_names[x["segment"]],
            "scaled": bool(x.get("scaled")), "first_fy": first,
            "contracts": [round(p["contracts"].get(y, 0)) for y in years],
            "ot": [round(p["ot"].get(y, 0)) for y in years],
            "total": [round(tot[y]) for y in years],
            "new_ot_agreements": [p["new_ot"].get(y, 0) for y in years],
            "total_recent3": round(all3), "ot_share_recent3": round(ot3 / all3, 3) if all3 else None,
            "total_last_complete": round(tot.get(prov - 1, 0)), "total_provisional": round(tot.get(prov, 0)),
            "total_all": round(sum(tot.values())),
        })
    companies.sort(key=lambda r: -r["total_recent3"])

    def cohort(filter_fn):
        sel = [r for r in companies if filter_fn(r)]
        return {"contracts": [sum(r["contracts"][i] for r in sel) for i in range(len(years))],
                "ot": [sum(r["ot"][i] for r in sel) for i in range(len(years))],
                "total": [sum(r["total"][i] for r in sel) for i in range(len(years))]}

    all_c = cohort(lambda r: True)
    new_c = cohort(lambda r: not r["scaled"])
    dod_total = [round(dod.get(y, 0) + ot_all.get(y, 0)) for y in years]
    big5 = {k: [round(v.get(y, 0)) for y in years] for k, v in bench.items()}
    big5_total = [sum(v[i] for v in big5.values()) for i in range(len(years))]
    segments = {seg: cohort(lambda r, seg=seg: r["segment"] == seg)["total"] for seg in seg_names}
    return {
        "years": years, "provisional_fy": prov, "ot_coverage": cov,
        "companies": companies, "segments": segments, "segment_names": seg_names,
        "cohort": all_c, "cohort_excl_scaled": new_c,
        "dod": {"contracts": [round(dod.get(y, 0)) for y in years], "ot": [round(ot_all.get(y, 0)) for y in years],
                "total": dod_total},
        "benchmark": big5, "benchmark_total": big5_total,
        "benchmark_names": {b["key"]: b["name"] for b in c["benchmark"]},
        "ot_by_type": {t: [round(sum(r["a"] for r in ot_type if r["t"] == t and r["fy"] == y)) for y in years]
                       for t in sorted({r["t"] for r in ot_type})},
        "share_of_dod": [round(all_c["total"][i] / dod_total[i], 5) if dod_total[i] else None for i in range(len(years))],
        "share_of_dod_ot": [round(all_c["ot"][i] / ot_all[y], 4) if ot_all.get(y) else None for i, y in enumerate(years)],
        "method": METHOD,
    }


def company(s: Session, key: str) -> dict:
    return _cached(("company", key), lambda: _company(s, key))


def _company(s, key):
    x = next((c for c in config()["companies"] if c["key"] == key), None)
    if not x:
        return {"error": f"unknown company {key}"}
    ueis, names = x["ueis"], x["names"]
    ot_agreements = _rows(s, """
        select piid, first_signed_date::text signed, contracting_agency_name agency, description,
               total_obligated_amount::float obligated, total_base_and_all_options_value::float ceiling,
               type_of_agreement, nontraditional_participation, extent_competed, fpds_url
        from fpds_ot_agreements where uei = any(:u) order by first_signed_date desc nulls last limit 40""", u=ueis)
    contracts = _rows(s, """
        select award_id, start_date::text start, end_date::text "end", awarding_subagency agency, amount::float amount,
               description, award_type from neo.awards where entity_key = :k order by amount desc nulls last limit 25""", k=key)
    agencies = _rows(s, """
        select initcap(regexp_replace(replace(upper(agency), 'DEPT OF', 'DEPARTMENT OF'), '\s+', ' ', 'g')) agency,
               sum(a)::float amount, sum(n)::int n from (
          select contracting_agency_name agency, sum(obligated_amount) a, count(distinct piid) n
          from fpds_ot_transactions where uei = any(:u) group by 1
          union all
          select awarding_subagency, sum(amount), count(*) from neo.awards where entity_key = :k group by 1) z
        where agency is not null group by 1 order by 2 desc nulls last limit 12""", u=ueis, k=key)
    announced = _rows(s, f"""
        select a.id, a.announcement_date::text date, left(coalesce(a.description, a.raw_text), 240) what,
               a.counted_value::float value,
               (select array_agg(m.mission) from tech.award_missions m where m.award_action_id = a.id) missions,
               (select array_agg(t.area) from tech.award_areas t where t.award_action_id = a.id) areas
        from award_actions a join award_companies ac on ac.award_action_id = a.id
        join companies c on c.id = ac.company_id left join companies p on p.id = c.parent_company_id
        where {AWARD_FILTER} and coalesce(p.canonical_name, c.canonical_name) ~* :n
        order by a.announcement_date desc limit 30""", n=names)
    # Every document with the company among its owners (any assignee or organization-applicant position, any patent
    # class; since the AIA the owner is often named only as applicant), matched with
    # the same name pattern as its announcements. patents.doc_flags holds only defense-flagged documents and its
    # first-listed owner, which left firms that patent outside military classes (most neo-primes) with none.
    own = """with own as (
        select distinct a.kind, a.doc_id from patents.assignees a
        where a.assignee_type in (2, 3) and coalesce(a.raw_organization, a.organization) ~* :n
        union
        select ap.kind, ap.doc_id from patents.applicants ap where ap.organization ~* :n)"""
    patents = _rows(s, own + """
        select own.kind, extract(year from d.filing_date)::int y, count(*) n,
               count(*) filter (where coalesce(f.dod_funded or f.dod_owned or f.defense_cpc_core, false)) defense_core
        from own join patents.documents d on d.kind = own.kind and d.doc_id = own.doc_id
        left join patents.doc_flags f on f.kind = own.kind and f.doc_id = own.doc_id
        where d.filing_date >= date '2010-01-01' group by 1, 2 order by 1, 2""", n=names)
    patent_areas = _rows(s, own + """
        select t.area, count(distinct (own.kind, own.doc_id)) n from own
        join tech.patent_areas t on t.kind = own.kind and t.doc_id = own.doc_id
        group by 1 order by 2 desc""", n=names)
    recent_patents = _rows(s, own + """
        select own.kind, own.doc_id, d.title, extract(year from d.filing_date)::int y from own
        join patents.documents d on d.kind = own.kind and d.doc_id = own.doc_id
        order by d.filing_date desc nulls last limit 10""", n=names)
    an = tx.area_names()
    for r in patent_areas:
        r["name"] = an.get(r["area"], r["area"])
    return {"company": {k: x.get(k) for k in ("key", "name", "segment", "scaled", "ueis")},
            "ot_agreements": ot_agreements, "contracts": contracts, "agencies": agencies, "announced": announced,
            "patents_by_year": patents, "patent_areas": patent_areas, "recent_patents": recent_patents,
            "mission_names": tx.mission_names(), "area_names": an}


def priorities(s: Session) -> dict:
    """Neo-prime vs everyone in each NSSTS area and NSS mission: tagged DoD announcements (count, announced value)."""
    return _cached(("priorities",), lambda: _priorities(s))


def _priorities(s):
    pattern = "|".join(f"({x['names']})" for x in config()["companies"])
    rows = _rows(s, f"""
        with aw as (
          select a.id, extract(year from a.announcement_date)::int y, a.counted_value v,
                 bool_or(coalesce(p.canonical_name, c.canonical_name) ~* :pat) neo
          from award_actions a join award_companies ac on ac.award_action_id = a.id
          join companies c on c.id = ac.company_id left join companies p on p.id = c.parent_company_id
          where {AWARD_FILTER} group by 1, 2, 3)
        select 'mission' kind, m.mission key, aw.y, count(*) n, count(*) filter (where aw.neo) neo_n,
               coalesce(sum(aw.v), 0)::float v, coalesce(sum(aw.v) filter (where aw.neo), 0)::float neo_v
        from aw join tech.award_missions m on m.award_action_id = aw.id group by 2, 3
        union all
        select 'area', t.area, aw.y, count(*), count(*) filter (where aw.neo),
               coalesce(sum(aw.v), 0)::float, coalesce(sum(aw.v) filter (where aw.neo), 0)::float
        from aw join tech.award_areas t on t.award_action_id = aw.id group by 2, 3""", pat=pattern)
    return {"rows": rows, "mission_names": tx.mission_names(), "area_names": tx.area_names(),
            "mission_groups": {m.key: m.group for m in tx.missions()}}


METHOD = [
    "Cohort: venture-backed defense-technology companies founded 2000 or later that win DoD prime awards "
    "(config/neo_primes.yaml). SpaceX and Palantir are flagged 'scaled' and also shown separately.",
    "Obligations are DoD money committed in each fiscal year, from two public systems: contracts from USAspending "
    "(FPDS award types A-D) and Other Transaction agreements from FPDS (OTs are not in USAspending). Companies are "
    "matched by SAM.gov UEI, not by name.",
    "The benchmark is the five largest traditional primes (Lockheed Martin, RTX, General Dynamics, Boeing, Northrop "
    "Grumman), matched by recipient name in USAspending contracts; their OTs are not added, so the comparison "
    "slightly understates them.",
    "The latest fiscal year is provisional: DoD publishes contract actions in FPDS with a 90-day delay.",
    "Obligations are not revenue or contract ceilings. Large OT production agreements and enterprise agreements "
    "(e.g. Palantir's and Anduril's Army enterprise agreements) carry ceilings far above annual obligations.",
]
