"""Technology-direction analytics over the shared lens (tech schema; read-only SQL).

Patents and contracts are measured against the same DoD Critical Technology Areas (config/tech_areas.yaml), so for
each area we can put side by side: how fast defense patenting in it is growing, what share of defense patents it
takes, how that compares with all US patenting, and how much announced DoD contract money goes to it.

Windows. Patent growth compares the last 5 complete years with the 5 before (filing years are complete only after
examination/publication lag; see backend.patents.analytics.coverage). Contract growth compares the last 3 full
calendar years of announcements with the 3 before. Emerging terms compare the last 3 complete years with the 5
before.
"""
from __future__ import annotations

import math
import re
import time
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.patents.holders import HOLDER_COLS, HOLDER_JOIN, merge_holders

from backend.patents import analytics as pa
from backend.tech import taxonomy as tx

MIN_BASE = 30                    # no growth rate when the earlier window has fewer documents than this
AWARD_FILTER = "a.published_at is not null and a.action_type <> 'correction'"
_CACHE: dict = {}
CACHE_TTL = 600

METHODOLOGY = {
    "framework": tx.config()["source"],
    "how": [
        "Each patent and each contract announcement is assigned to zero or more of the 14 Critical and Emerging "
        "Technology areas of the National Security Science & Technology Strategy (Aug 2026, Appendix A), and to the "
        "national-security missions named by the 2025 National Security Strategy (undersea, space, AI and autonomy, "
        "air, long-range strike, C5ISR; missile defense/Golden Dome, nuclear deterrence, border, cyber, biodefense; "
        "counter-drone and low-cost mass), by published rules (config/tech_areas.yaml). Patents match on examiner-assigned CPC codes (all codes, one USPTO "
        "Master Classification File vintage for every year) or on specific phrases in the title and abstract; contracts "
        "match on the same phrases in the announcement and its USAspending description. Every match stores the rule "
        "and the matched code or phrase.",
        "Contract text is cleaned before matching: the awardee name and the sentences naming the contracting office, "
        "funding line and work location are removed, so an award is classified by what it buys, not by who buys it "
        "(e.g. 'AFRL Directed Energy Directorate is the contracting activity' does not make an award directed energy).",
        "Contract dollars are announced values (counted_value: restatements and non-USD excluded) from DoD's daily "
        "announcements, which list awards of $7.5M or more. Announced values are often ceilings, not obligations.",
        "R&D stage comes from the USAspending Product/Service Code description of matched contracts (basic research, "
        "applied research, experimental development); PSC R&D codes changed format in FY2021, so the description is "
        "used rather than the code digit.",
        "Baseline: the share of ALL US patents in each area, using each patent's first CPC code only (the only signal "
        "available for all 18M documents). 'Defense intensity' compares defense and all-patent shares on that same "
        "first-CPC basis, so the two are like for like.",
        "Emerging terms: 1-3 word phrases in titles/abstracts (patents: defense CPC, DoD-funded or US-government-owned) "
        "and in contract descriptions, ranked by the change in the share of documents using them between windows. A "
        "rising phrase is a signal to read, not a forecast. Contract phrases come only from technology awards (an area "
        "tag or an R&D product code), and claim/funding scaffolding ('non-transitory', 'FY24') is filtered out.",
        "Themes: inside each area, patents and contracts are fitted together with non-negative matrix factorisation "
        "on TF-IDF-weighted terms, so a theme can be patent-led (invention not yet bought), contract-led (buying "
        "without much defense patenting) or both. Identical patent texts (continuation families) are counted once.",
    ],
    "validation": [
        "Contracts: in a random sample of 60 area tags, 56 (93%) were correct; the 4 errors were awards that mention "
        "the technology only in passing (maintenance of 'all aircraft including unmanned', network support listing "
        "information assurance among many duties). Measured on the earlier DoD 2022 area set, whose rules the NSSTS "
        "areas reuse; the new areas (nuclear energy, PNT) and the mission rules have not been sampled yet.",
        "Patents, phrase-only matches (7% of patent area tags; the rest come from examiner-assigned CPC codes): in a "
        "random sample of 56 (4 per area), 44 (79%) were correct. Errors were look-alike phrases ('C2' as a chemical "
        "position, a paintball loader that prevents 'jamming', industrial 'high power laser' drilling, underwater "
        "'glide bodies'), now excluded by rule, and passing mentions ('vaccine', 'satellite') that remain. Measured "
        "before those exclusions were added, on the earlier area set.",
        "Themes are bag-of-terms topics (NMF), checked by reading every theme's top terms and example documents; "
        "they group documents that share vocabulary, so one concept phrased two ways can sit in two themes.",
    ],
    "caveats": [
        "Areas overlap by design (an AI-enabled radar patent counts in both AI and sensing).",
        "'Communications and networking' by CPC includes all wireless network technology (H04W), commercial as well "
        "as military.",
        "Missions such as air superiority, long-range strike, C5ISR, missile defense, border security and low-cost "
        "mass have no CPC codes and are matched on phrases only; undersea also uses submarine/sonar/torpedo CPC codes.",
        "Contract text is short; an award is only tagged when its text names the technology, so contract counts are a "
        "floor (platform buys such as 'F-35 Lot 17' carry no technology words).",
        "Patents without an abstract (a small share, mostly pre-1976 reissues and some 2025-26 documents) are matched on "
        "CPC and title only.",
    ],
}


def _baseline_rows(sql: str, **p) -> list[dict] | None:
    """Read tech.baseline_area_year on its own connection with a short lock timeout: a running `tech-build baseline`
    truncates the table inside its transaction, and the API must not hang behind it (None = temporarily unavailable)."""
    from sqlalchemy.exc import OperationalError

    from backend.db import get_engine
    try:
        with get_engine().connect() as c:
            c.execute(text("SET lock_timeout = '2s'"))
            return [dict(r) for r in c.execute(text(sql), p).mappings()]
    except OperationalError:
        return None


def _rows(session: Session, sql: str, **p) -> list[dict]:
    return [dict(r) for r in session.execute(text(sql), p).mappings()]


def _cached(key, fn):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    val = fn()
    if not (isinstance(val, dict) and val.get("baseline_available") is False):   # retry soon if a rebuild held the lock
        _CACHE[key] = (time.time(), val)
    return val


def _growth(recent, prior) -> float | None:
    if not prior or prior < MIN_BASE:
        return None
    return round(100.0 * (recent - prior) / prior, 1)


def contract_last_full_year(session: Session) -> int:
    end = session.execute(text("select max(announcement_date) from award_actions")).scalar() or date.today()
    return end.year if end >= date(end.year, 12, 24) else end.year - 1


def windows(session: Session, kind: str, basis: str) -> dict:
    ct = pa.coverage(session)["complete_through"][(kind, basis)]
    cy = contract_last_full_year(session)
    return {"patent_complete_through": ct, "patent_recent": [ct - 4, ct], "patent_prior": [ct - 9, ct - 5],
            "contract_last_full_year": cy, "contract_recent": [cy - 2, cy], "contract_prior": [cy - 5, cy - 3]}


# ---------------------------------------------------------------------------------------------------------- areas
def areas(session: Session, kind: str = "p", basis: str = "filing", scope: str = "defense_core", start: int = 2000) -> dict:
    return _cached(("areas", kind, basis, scope, start), lambda: _areas(session, kind, basis, scope, start))


def _areas(session, kind, basis, scope, start):
    w = windows(session, kind, basis)
    (r0, r1), (p0, p1) = w["patent_recent"], w["patent_prior"]
    (cr0, cr1), (cp0, cp1) = w["contract_recent"], w["contract_prior"]
    yc = pa._year_col(basis)
    cond = pa.SCOPES[scope]
    names = {a.key: a for a in tx.areas()}

    # patents per area and year (scope), plus scope totals
    pyear = _rows(session, f"""
        select t.area, {yc} as year, count(*) n,
               count(*) filter (where t.by_cpc) by_cpc,
               count(*) filter (where t.by_first_cpc) by_first_cpc,
               count(*) filter (where f.dod_funded) dod_funded
        from tech.patent_areas t join patents.doc_flags f using (kind, doc_id)
        where f.kind = :k and {cond} and {yc} >= :s group by 1, 2""", k=kind, s=start)
    totals = dict(session.execute(text(f"""
        select {yc}, count(*) from patents.doc_flags f where f.kind = :k and {cond} and {yc} >= :s group by 1"""),
        {"k": kind, "s": start}).all())
    # first-CPC basis for the defense-vs-all comparison: scope totals with a first CPC, and baseline
    first_tot = dict(session.execute(text(f"""
        select {yc}, count(*) from patents.doc_flags f
        where f.kind = :k and {cond} and {yc} between :a and :b
          and exists (select 1 from tech.patent_cpc c where c.kind = f.kind and c.doc_id = f.doc_id and c.first)
        group by 1"""), {"k": kind, "a": r0, "b": r1}).all())
    base_rows = _baseline_rows("""select area, sum(docs) n from tech.baseline_area_year
                                  where kind = :k and basis = :b and year between :a and :z group by 1""",
                               k=kind, b=basis, a=r0, z=r1)
    base = {r["area"]: int(r["n"]) for r in base_rows or []}

    # contracts per area and year
    cyear = _rows(session, f"""
        select t.area, extract(year from a.announcement_date)::int as year, count(*) awards,
               coalesce(sum(a.counted_value), 0) value,
               count(*) filter (where p.rd_stage is not null) rd_awards
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        left join tech.award_profile p on p.award_action_id = a.id
        where {AWARD_FILTER} group by 1, 2""")
    call = _rows(session, f"""
        select extract(year from a.announcement_date)::int as year, count(*) awards, coalesce(sum(a.counted_value), 0) value
        from award_actions a where {AWARD_FILTER} group by 1""")
    ctot = {r["year"]: r for r in call}

    years = sorted(y for y in totals if y is not None)
    cyears = sorted(y for y in ctot if y is not None)
    out_rows = []
    series = {"years": years, "patents": {}, "patent_share": {}, "contract_years": cyears, "contract_value": {},
              "contract_awards": {}}
    for key, a in names.items():
        py = {r["year"]: r for r in pyear if r["area"] == key}
        cy = {r["year"]: r for r in cyear if r["area"] == key}

        def psum(lo, hi, f="n"):
            return sum(int(py[y][f]) for y in py if y is not None and lo <= y <= hi)

        def tsum(lo, hi):
            return sum(v for y, v in totals.items() if y is not None and lo <= y <= hi)

        def csum(lo, hi, f):
            return sum(float(cy[y][f]) for y in cy if y is not None and lo <= y <= hi)

        rec, pri = psum(r0, r1), psum(p0, p1)
        sr = rec / tsum(r0, r1) if tsum(r0, r1) else None
        sp = pri / tsum(p0, p1) if tsum(p0, p1) else None
        first_rec = psum(r0, r1, "by_first_cpc")
        dshare = first_rec / sum(first_tot.values()) if first_tot else None
        bshare = base.get(key, 0) / base["__all__"] if base.get("__all__") else None
        cv_r, cv_p = csum(cr0, cr1, "value"), csum(cp0, cp1, "value")
        ca_r, ca_p = csum(cr0, cr1, "awards"), csum(cp0, cp1, "awards")
        out_rows.append({
            "key": key, "name": a.name, "group": a.group,
            "patents_recent": rec, "patents_prior": pri, "patent_growth_pct": _growth(rec, pri),
            "share_recent": round(sr, 5) if sr is not None else None,
            "share_prior": round(sp, 5) if sp is not None else None,
            "share_change_pts": round(100 * (sr - sp), 2) if sr is not None and sp is not None else None,
            "dod_funded_recent": psum(r0, r1, "dod_funded"),
            "by_cpc_recent": psum(r0, r1, "by_cpc"), "text_only_recent": rec - psum(r0, r1, "by_cpc"),
            "defense_share_first_cpc": round(dshare, 5) if dshare is not None and a.cpc else None,
            "all_patents_share_first_cpc": round(bshare, 5) if bshare is not None and a.cpc else None,
            "defense_intensity": round(dshare / bshare, 2) if dshare and bshare and a.cpc else None,
            "contract_awards_recent": int(ca_r), "contract_awards_prior": int(ca_p),
            "contract_value_recent": round(cv_r), "contract_value_prior": round(cv_p),
            "contract_value_growth_pct": round(100 * (cv_r - cv_p) / cv_p, 1) if cv_p and ca_p >= 10 else None,
            "contract_awards_all": int(sum(float(r["awards"]) for r in cy.values())),
            "contract_value_all": round(sum(float(r["value"]) for r in cy.values())),
            "rd_awards_all": int(sum(float(r["rd_awards"]) for r in cy.values())),
        })
        series["patents"][key] = [int(py[y]["n"]) if y in py else 0 for y in years]
        series["patent_share"][key] = [round(int(py[y]["n"]) / totals[y], 5) if y in py and totals.get(y) else 0
                                       for y in years]
        series["contract_value"][key] = [round(float(cy[y]["value"])) if y in cy else 0 for y in cyears]
        series["contract_awards"][key] = [int(cy[y]["awards"]) if y in cy else 0 for y in cyears]
    series["patent_totals"] = [totals[y] for y in years]
    series["contract_value_totals"] = [round(float(ctot[y]["value"])) for y in cyears]
    series["contract_award_totals"] = [int(ctot[y]["awards"]) for y in cyears]
    out_rows.sort(key=lambda r: -(r["patents_recent"] or 0))
    return {"kind": kind, "basis": basis, "scope": scope, "windows": w, "rows": out_rows, "series": series,
            "baseline_available": base_rows is not None,
            "contract_partial_year": max(cyears) if cyears and max(cyears) > w["contract_last_full_year"] else None,
            "methodology": METHODOLOGY}


# ---------------------------------------------------------------------------------------------------- area detail
def area_detail(session: Session, key: str, kind: str = "p", basis: str = "filing", scope: str = "defense_core") -> dict:
    return _cached(("area", key, kind, basis, scope), lambda: _area_detail(session, key, kind, basis, scope))


def _area_detail(session, key, kind, basis, scope):
    a = {x.key: x for x in tx.areas()}.get(key)
    if a is None:
        return {"error": f"unknown area {key}"}
    w = windows(session, kind, basis)
    (r0, r1), (p0, p1) = w["patent_recent"], w["patent_prior"]
    yc = pa._year_col(basis)
    cond = pa.SCOPES[scope]
    holders = [{"holder": h.pop("name"), **h} for h in merge_holders(_rows(session, f"""
        select coalesce(f.first_assignee_name, '(no assignee)') as name, f.owner_type, {HOLDER_COLS},
               count(*) filter (where {yc} between :r0 and :r1) recent,
               count(*) filter (where {yc} between :p0 and :p1) prior
        from tech.patent_areas t join patents.doc_flags f using (kind, doc_id) {HOLDER_JOIN}
        where f.kind = :k and t.area = :a and {cond} and {yc} between :p0 and :r1
        group by 1, 2, 3, 4 order by 5 desc limit 3000""", k=kind, a=key, r0=r0, r1=r1, p0=p0, p1=p1),
        ("recent", "prior"), 15)]
    # what the area is made of: CPC main groups inside the area's prefixes, with growth
    groups = []
    if a.cpc:
        like = " or ".join("c.cpc_group like '" + p.replace("'", "''") + "%'" for p in a.cpc)
        groups = _rows(session, f"""
            select split_part(c.cpc_group, '/', 1) || '/00' as main_group,
                   count(distinct (c.kind, c.doc_id)) filter (where {yc} between :r0 and :r1) recent,
                   count(distinct (c.kind, c.doc_id)) filter (where {yc} between :p0 and :p1) prior
            from tech.patent_cpc c join patents.doc_flags f using (kind, doc_id)
            where f.kind = :k and ({like}) and {cond} and {yc} between :p0 and :r1
            group by 1 order by 2 desc limit 15""", k=kind, r0=r0, r1=r1, p0=p0, p1=p1)
        titles = dict(session.execute(text("select code, title from patents.cpc_titles where level = 'group' and code = any(:c)"),
                                      {"c": [g["main_group"] for g in groups]}).all()) if groups else {}
        for g in groups:
            g["title"] = titles.get(g["main_group"])
            g["growth_pct"] = _growth(g["recent"], g["prior"])
    examples = _rows(session, f"""
        select f.kind, f.doc_id, d.title, {yc} as year, f.first_assignee_name holder, t.evidence,
               f.dod_funded, f.dod_components
        from tech.patent_areas t join patents.doc_flags f using (kind, doc_id) join patents.documents d using (kind, doc_id)
        where f.kind = :k and t.area = :a and {cond} and f.dod_funded and {yc} is not null
        order by {yc} desc, f.doc_id desc limit 12""", k=kind, a=key)
    awards = _rows(session, f"""
        select a.id, a.announcement_date, coalesce(a.program_name, left(a.description, 160)) what,
               a.counted_value, t.evidence, p.rd_stage,
               (select string_agg(ac.published_name, '; ' order by ac.company_order) from award_companies ac
                 where ac.award_action_id = a.id and ac.company_order < 3) companies
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        left join tech.award_profile p on p.award_action_id = a.id
        where t.area = :a and {AWARD_FILTER} and a.counted_value is not null
        order by a.announcement_date desc limit 15""", a=key)
    contractors = _rows(session, f"""
        select coalesce(pc.canonical_name, c.canonical_name) company, count(distinct a.id) awards,
               sum(a.counted_value) filter (where a.company_count = 1) direct_value
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        join award_companies ac on ac.award_action_id = a.id join companies c on c.id = ac.company_id
        left join companies pc on pc.id = c.parent_company_id
        where t.area = :a and {AWARD_FILTER} group by 1 order by 3 desc nulls last, 2 desc limit 12""", a=key)
    stages = _rows(session, f"""
        select coalesce(p.rd_stage, 'not R&D / unknown') stage, count(*) awards, coalesce(sum(a.counted_value), 0) value
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        left join tech.award_profile p on p.award_action_id = a.id
        where t.area = :a and {AWARD_FILTER} group by 1 order by 3 desc""", a=key)
    for r in holders:
        r["growth_pct"] = _growth(r["recent"], r["prior"])
    return {"area": {"key": a.key, "name": a.name, "group": a.group, "cpc": list(a.cpc),
                     "text_rule": a.text.pattern if a.text else None},
            "windows": w, "holders": holders, "cpc_groups": groups, "dod_funded_examples": examples,
            "recent_awards": awards, "contractors": contractors, "rd_stages": stages}


# ------------------------------------------------------------------------------------------------- emerging terms
def _term_windows(session, source, kind, basis):
    if source == "contract":
        last = contract_last_full_year(session)
    else:
        last = pa.coverage(session)["complete_through"][(kind, basis)]
    return (last - 2, last), (last - 7, last - 3)


def emerging(session: Session, source: str = "patent", kind: str = "p", basis: str = "issue", limit: int = 40) -> dict:
    return _cached(("emerging", source, kind, basis, limit), lambda: _emerging(session, source, kind, basis, limit))


def _term_stats(session, source, kind, basis):
    (r0, r1), (p0, p1) = _term_windows(session, source, kind, basis)
    rows = session.execute(text("""
        select term, sum(docs) filter (where year between :r0 and :r1) r, sum(docs) filter (where year between :p0 and :p1) p
        from tech.term_year where source = :s and kind = :k and basis = :b and year between :p0 and :r1
        group by 1"""), {"s": source, "k": kind, "b": basis, "r0": r0, "r1": r1, "p0": p0, "p1": p1}).all()
    stats = {t: (int(r or 0), int(p or 0)) for t, r, p in rows}
    nr, np_ = stats.pop("__docs__", (0, 0))
    return stats, nr, np_, (r0, r1), (p0, p1)


# Scaffolding that rises with drafting fashion, not technology ("non-transitory computer-readable medium" claims,
# "leveraging ... framework" prose, "FY24" funding labels). Applied when ranking, per source.
_FILLER = frozenset("""
non-transitory computer-readable medium media storage execute executing executed instructions stored lower upper
surface surfaces framework solution solutions ensuring leveraging leverage require requires required applicable add
perform obtaining obtain candidate hits project seeks mature approximately eligible competed accelerate
""".split())
_FY = re.compile(r"^fy\d+$")


def _noise(term: str, source: str | None) -> bool:
    from backend.tech.themes import CONTRACT_STOP, JOINT_STOP, PATENT_STOP, _stopped
    words = term.split()
    if any(w in _FILLER or _FY.match(w) for w in words) or _stopped(term, JOINT_STOP):
        return True
    if source == "patent":
        return _stopped(term, PATENT_STOP)
    if source == "contract":
        return _stopped(term, CONTRACT_STOP)
    return False


def _score_terms(stats, nr, np_, min_recent, source: str | None = None):
    out = []
    if not nr or not np_:
        return out
    for t, (r, p) in stats.items():
        if r < min_recent and p < min_recent:
            continue
        if _noise(t, source):
            continue
        sr, sp = r / nr, p / np_
        floor = 0.5 / np_
        ratio = (sr + floor) / (sp + floor)
        out.append({"term": t, "recent_docs": r, "prior_docs": p, "recent_share": round(sr, 6),
                    "prior_share": round(sp, 6), "ratio": round(ratio, 2),
                    "score": round(math.log(ratio) * math.log1p(max(r, p)), 3)})
    return out


def _dedupe(terms: list[dict], key: str = "recent_docs") -> list[dict]:
    """Drop a phrase when a longer kept phrase containing it covers >= 80% of its documents (keeps 'directed energy
    weapon' or 'directed energy', not both, when they are the same signal)."""
    kept: list[dict] = []
    for t in terms:
        words = f" {t['term']} "
        if any((f" {t['term']} " in f" {k['term']} " or f" {k['term']} " in words) and
               min(k[key], t[key]) >= 0.8 * max(k[key], t[key]) for k in kept):
            continue
        kept.append(t)
    return kept


def _emerging(session, source, kind, basis, limit):
    if source == "contract":
        kind, basis = "c", "announced"
    stats, nr, np_, rw, pw = _term_stats(session, source, kind, basis)
    min_recent = 8 if source == "contract" else 40
    scored = _score_terms(stats, nr, np_, min_recent, source)
    rising = _dedupe(sorted((s for s in scored if s["ratio"] >= 1.5 and s["recent_docs"] >= min_recent),
                            key=lambda s: -s["score"]))[:limit]
    falling = _dedupe(sorted((s for s in scored if s["ratio"] <= 0.67 and s["prior_docs"] >= min_recent),
                             key=lambda s: s["score"]), key="prior_docs")[:limit]
    new = _dedupe(sorted((s for s in scored if s["prior_docs"] <= 2 and s["recent_docs"] >= min_recent),
                         key=lambda s: -s["recent_docs"]))[:limit]
    return {"source": source, "kind": kind, "basis": basis, "recent_window": list(rw), "prior_window": list(pw),
            "documents_recent": nr, "documents_prior": np_, "rising": rising, "falling": falling, "new": new,
            "methodology": METHODOLOGY}


def converging(session: Session, kind: str = "p", basis: str = "issue", limit: int = 40) -> dict:
    """Phrases rising in BOTH defense patents and DoD contract announcements over the same calendar windows."""
    return _cached(("converging", kind, basis, limit), lambda: _converging(session, kind, basis, limit))


def _converging(session, kind, basis, limit):
    ps, pnr, pnp, prw, ppw = _term_stats(session, "patent", kind, basis)
    cs, cnr, cnp, crw, cpw = _term_stats(session, "contract", "c", "announced")
    pscore = {s["term"]: s for s in _score_terms(ps, pnr, pnp, 15, "patent")}
    cscore = {s["term"]: s for s in _score_terms(cs, cnr, cnp, 4, "contract")}
    both = []
    for t in pscore.keys() & cscore.keys():
        p, c = pscore[t], cscore[t]
        if p["ratio"] >= 1.3 and c["ratio"] >= 1.3 and p["recent_docs"] >= 15 and c["recent_docs"] >= 4:
            both.append({"term": t, "patent": p, "contract": c,
                         "score": round(p["score"] + c["score"], 3), "recent_docs": p["recent_docs"]})
    both = _dedupe(sorted(both, key=lambda r: -r["score"]))[:limit]
    return {"kind": kind, "basis": basis, "patent_windows": [list(prw), list(ppw)],
            "contract_windows": [list(crw), list(cpw)], "rows": both, "methodology": METHODOLOGY}


# ---------------------------------------------------------------------------------------------------- contractors
def contractor_profiles(session: Session, kind: str = "g", limit: int = 25) -> dict:
    return _cached(("contractors", kind, limit), lambda: _contractor_profiles(session, kind, limit))


def _contractor_profiles(session, kind, limit):
    """Per contractor group: technology mix of its patents (last 10 complete filing years) vs of its announced DoD
    awards (all years), and how well the two mixes align (cosine similarity of area shares)."""
    ct = pa.coverage(session)["complete_through"][(kind, "filing")]
    keys = [a.key for a in tx.areas()]
    pats = _rows(session, """
        select g as group_id, t.area, count(*) n
        from patents.doc_flags f cross join unnest(f.contractor_group_ids) g
        join tech.patent_areas t on t.kind = f.kind and t.doc_id = f.doc_id
        where f.kind = :k and f.filing_year between :a and :b group by 1, 2""", k=kind, a=ct - 9, b=ct)
    ptot = dict(session.execute(text("""
        select g, count(*) from patents.doc_flags f cross join unnest(f.contractor_group_ids) g
        where f.kind = :k and f.filing_year between :a and :b group by 1"""), {"k": kind, "a": ct - 9, "b": ct}).all())
    awards = _rows(session, f"""
        select coalesce(c.parent_company_id, c.id) group_id, t.area, count(distinct a.id) n,
               coalesce(sum(a.counted_value) filter (where a.company_count = 1), 0) value
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        join award_companies ac on ac.award_action_id = a.id join companies c on c.id = ac.company_id
        where {AWARD_FILTER} group by 1, 2""")
    atot = {r["group_id"]: r for r in _rows(session, f"""
        select coalesce(c.parent_company_id, c.id) group_id, count(distinct a.id) n,
               coalesce(sum(a.counted_value) filter (where a.company_count = 1), 0) value
        from award_actions a join award_companies ac on ac.award_action_id = a.id join companies c on c.id = ac.company_id
        where {AWARD_FILTER} group by 1""")}
    pm: dict = {}
    for r in pats:
        pm.setdefault(r["group_id"], {})[r["area"]] = r["n"]
    am: dict = {}
    for r in awards:
        am.setdefault(r["group_id"], {})[r["area"]] = r["n"]
    cand = sorted((g for g in pm if g in am), key=lambda g: -ptot.get(g, 0))
    names = dict(session.execute(text("select id, canonical_name from companies where id = any(:i)"),
                                 {"i": cand[:limit * 3]}).all())
    out = []
    for g in cand:
        if len(out) >= limit:
            break
        pv = [pm[g].get(k, 0) for k in keys]
        av = [am[g].get(k, 0) for k in keys]
        if sum(av) < 5 or sum(pv) < 50:
            continue
        dot = sum(x * y for x, y in zip(pv, av))
        cos = dot / (math.sqrt(sum(x * x for x in pv)) * math.sqrt(sum(y * y for y in av))) if dot else 0.0
        out.append({"group_id": g, "company": names.get(g, str(g)), "patents": ptot.get(g, 0),
                    "patents_in_areas": sum(pv), "tagged_awards": sum(av), "awards": int(atot[g]["n"]),
                    "direct_award_value": float(atot[g]["value"]),
                    "patent_mix": {k: v for k, v in zip(keys, pv) if v},
                    "award_mix": {k: v for k, v in zip(keys, av) if v},
                    "alignment": round(cos, 3),
                    "top_patent_area": keys[pv.index(max(pv))], "top_award_area": keys[av.index(max(av))]})
    return {"kind": kind, "patent_window": [ct - 9, ct], "areas": tx.area_names(), "rows": out,
            "methodology": METHODOLOGY}


# ---------------------------------------------------------------------------------------------- R&D and domains
def rd_pipeline(session: Session) -> dict:
    return _cached(("rd",), lambda: _rd_pipeline(session))


def _rd_pipeline(session):
    by_area = _rows(session, f"""
        select t.area, p.rd_stage stage, count(*) awards, coalesce(sum(a.counted_value), 0) value
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        join tech.award_profile p on p.award_action_id = a.id
        where {AWARD_FILTER} and p.rd_stage is not null group by 1, 2""")
    by_year = _rows(session, f"""
        select extract(year from a.announcement_date)::int as year, p.rd_stage stage, count(*) awards,
               coalesce(sum(a.counted_value), 0) value
        from award_actions a join tech.award_profile p on p.award_action_id = a.id
        where {AWARD_FILTER} and p.rd_stage is not null group by 1, 2 order by 1""")
    coverage = session.execute(text(f"""
        select count(*) filter (where e.id is not null), count(*)
        from award_actions a left join contract_enrichments e on e.contract_id = a.contract_id
             and e.source = 'usaspending' and e.match_status = 'matched'
        where {AWARD_FILTER}""")).one()
    for r in by_area + by_year:
        r["value"] = float(r["value"])
    return {"by_area": by_area, "by_year": by_year, "areas": tx.area_names(),
            "awards_with_usaspending_match": coverage[0], "awards_total": coverage[1],
            "note": "R&D stage is known only for awards matched to USAspending with a research PSC code.",
            "methodology": METHODOLOGY}


def domains(session: Session, kind: str = "p", basis: str = "filing", scope: str = "defense_core") -> dict:
    return _cached(("domains", kind, basis, scope), lambda: _domains(session, kind, basis, scope))


def _domains(session, kind, basis, scope):
    yc = pa._year_col(basis)
    w = windows(session, kind, basis)
    pat = _rows(session, f"""
        select d.domain, {yc} as year, count(*) n
        from tech.patent_domains d join patents.doc_flags f using (kind, doc_id)
        where f.kind = :k and {pa.SCOPES[scope]} and {yc} >= 2000 group by 1, 2 order by 2""", k=kind)
    con = _rows(session, f"""
        select p.domain, extract(year from a.announcement_date)::int as year, count(*) awards,
               coalesce(sum(a.counted_value), 0) value
        from tech.award_profile p join award_actions a on a.id = p.award_action_id
        where {AWARD_FILTER} and p.domain is not null group by 1, 2 order by 2""")
    for r in con:
        r["value"] = float(r["value"])
    return {"kind": kind, "basis": basis, "scope": scope, "windows": w, "domains": tx.domain_names(),
            "patents": pat, "contracts": con, "methodology": METHODOLOGY}


# --------------------------------------------------------------------------------------------------------- themes
THEME_METHOD = (
    "Themes: inside each area, the defense patent applications (defense CPC, DoD-funded or US-government-owned; by "
    "filing year) and the tagged contract announcements are fitted together with non-negative matrix factorisation "
    "on TF-IDF-weighted 1-3 word terms (numpy, fixed seed; backend/tech/themes.py). A document belongs to its "
    "strongest theme when that theme carries at least 30% of its weight. Labels are the theme's top terms, not "
    "editorial names. Orientation compares a theme's share of the area's patents with its share of the area's "
    "contracts (recent windows): 'patent-led' when the patent share is at least twice the contract share, "
    "'contract-led' for the reverse.")


def _orientation(ps, cs):
    if ps is None or cs is None:
        return None
    if ps >= 2 * cs and ps >= 0.03:
        return "patent-led"
    if cs >= 2 * ps and cs >= 0.03:
        return "contract-led"
    return "both"


def themes(session: Session, area: str | None = None) -> dict:
    return _cached(("themes", area), lambda: _themes(session, area))


def _themes(session, area):
    w = windows(session, "p", "filing")
    (r0, r1), (p0, p1) = w["patent_recent"], w["patent_prior"]
    (cr0, cr1), (cp0, cp1) = w["contract_recent"], w["contract_prior"]
    flt = "where t.area = :a" if area else ""
    themes_ = _rows(session, f"select t.* from tech.themes t {flt} order by area, theme", a=area)
    agg = _rows(session, f"""
        select y.area, y.theme,
          coalesce(sum(docs) filter (where source = 'patent' and year between :r0 and :r1), 0) p_recent,
          coalesce(sum(docs) filter (where source = 'patent' and year between :p0 and :p1), 0) p_prior,
          coalesce(sum(docs) filter (where source = 'contract' and year between :cr0 and :cr1), 0) c_recent,
          coalesce(sum(docs) filter (where source = 'contract' and year between :cp0 and :cp1), 0) c_prior,
          coalesce(sum(value) filter (where source = 'contract' and year between :cr0 and :cr1), 0) v_recent,
          coalesce(sum(value) filter (where source = 'contract' and year between :cp0 and :cp1), 0) v_prior
        from tech.theme_year y {flt.replace('t.', 'y.')} group by 1, 2""",
                a=area, r0=r0, r1=r1, p0=p0, p1=p1, cr0=cr0, cr1=cr1, cp0=cp0, cp1=cp1)
    by = {(r["area"], r["theme"]): r for r in agg}
    tot: dict[str, dict] = {}
    for r in agg:
        t = tot.setdefault(r["area"], {"p_recent": 0, "p_prior": 0, "c_recent": 0, "c_prior": 0})
        for k in t:
            t[k] += int(r[k])
    names = tx.area_names()
    rows = []
    for t in themes_:
        a = by.get((t["area"], t["theme"]), {})
        T = tot.get(t["area"], {})
        pr, pp, cr, cp = (int(a.get(k, 0)) for k in ("p_recent", "p_prior", "c_recent", "c_prior"))
        ps_r = pr / T["p_recent"] if T.get("p_recent") else None
        ps_p = pp / T["p_prior"] if T.get("p_prior") else None
        cs_r = cr / T["c_recent"] if T.get("c_recent") else None
        rows.append({
            "area": t["area"], "area_name": names.get(t["area"], t["area"]), "theme": t["theme"], "label": t["label"],
            "terms": t["terms"], "patent_docs": t["patent_docs"], "contract_docs": t["contract_docs"],
            "patents_recent": pr, "patents_prior": pp, "patent_growth_pct": _growth(pr, pp),
            "share_of_area_recent": round(ps_r, 4) if ps_r is not None else None,
            "share_of_area_prior": round(ps_p, 4) if ps_p is not None else None,
            "share_change_pts": round(100 * (ps_r - ps_p), 2) if ps_r is not None and ps_p is not None else None,
            "contract_share_of_area_recent": round(cs_r, 4) if cs_r is not None else None,
            "contracts_recent": cr, "contracts_prior": cp, "contract_growth_pct": _growth(cr, cp) if cp >= 10 else None,
            "contract_value_recent": float(a.get("v_recent", 0)), "contract_value_prior": float(a.get("v_prior", 0)),
            "orientation": _orientation(ps_r, cs_r) if T.get("c_recent", 0) >= 20 else ("patent-led" if pr else None),
        })
    out = {"windows": w, "rows": rows, "method": THEME_METHOD,
           "models": {t["area"]: t["model"] for t in themes_}}
    if area:
        out["examples"] = _rows(session, """
            select theme, source, ref, title, year, weight from tech.theme_examples where area = :a
            order by theme, source, rank""", a=area)
        out["series"] = _rows(session, """
            select theme, source, year, docs, value::float value from tech.theme_year where area = :a and year >= 2005
            order by theme, source, year""", a=area)
    return out


def area_terms(session: Session, area: str, limit: int = 25) -> dict:
    """Rising / new phrases INSIDE one area (patents: applications by filing year; contracts: announcements)."""
    return _cached(("area_terms", area, limit), lambda: _area_terms(session, area, limit))


def _area_terms(session, area, limit):
    out = {"area": area}
    for source, kind, basis, min_recent in (("patent", "p", "filing", 15), ("contract", "c", "announced", 4)):
        (r0, r1), (p0, p1) = _term_windows(session, source, kind, basis)
        rows = session.execute(text("""
            select term, sum(docs) filter (where year between :r0 and :r1) r, sum(docs) filter (where year between :p0 and :p1) p
            from tech.area_term_year where area = :a and source = :s and year between :p0 and :r1 group by 1"""),
            {"a": area, "s": source, "r0": r0, "r1": r1, "p0": p0, "p1": p1}).all()
        stats = {t: (int(r or 0), int(p or 0)) for t, r, p in rows}
        nr, np_ = stats.pop("__docs__", (0, 0))
        scored = _score_terms(stats, nr, np_, min_recent, source)
        out[source] = {
            "recent_window": [r0, r1], "prior_window": [p0, p1], "documents_recent": nr, "documents_prior": np_,
            "rising": _dedupe(sorted((s for s in scored if s["ratio"] >= 1.5 and s["recent_docs"] >= min_recent),
                                     key=lambda s: -s["score"]))[:limit],
            "falling": _dedupe(sorted((s for s in scored if s["ratio"] <= 0.67 and s["prior_docs"] >= min_recent),
                                      key=lambda s: s["score"]), key="prior_docs")[:limit],
        }
    return out


# --------------------------------------------------------------------------------------------------------- trends
LINK_MIN_SCORE = 0.35            # award<->patent link counted at or above this cosine (calibrated by sample, see LINK_METHOD)


def trends(session: Session, kind: str = "p", basis: str = "filing", scope: str = "defense_core") -> dict:
    """Year-by-year series per area for the trends view (everything the windows above summarise)."""
    return _cached(("trends", kind, basis, scope), lambda: _trends(session, kind, basis, scope))


def _trends(session, kind, basis, scope):
    yc = pa._year_col(basis)
    cond = pa.SCOPES[scope]
    ct = pa.coverage(session)["complete_through"][(kind, basis)]
    keys = [a.key for a in tx.areas()]
    has_cpc = {a.key for a in tx.areas() if a.cpc}
    p = _rows(session, f"""
        select t.area, {yc} as year, count(*) n, count(*) filter (where t.by_first_cpc) first_n,
               count(*) filter (where f.dod_funded) dod
        from tech.patent_areas t join patents.doc_flags f using (kind, doc_id)
        where f.kind = :k and {cond} and {yc} between 2000 and :ct group by 1, 2""", k=kind, ct=ct)
    tot = dict(session.execute(text(f"""select {yc}, count(*) from patents.doc_flags f
        where f.kind = :k and {cond} and {yc} between 2000 and :ct group by 1"""), {"k": kind, "ct": ct}).all())
    first_tot = dict(session.execute(text(f"""select {yc}, count(*) from patents.doc_flags f
        where f.kind = :k and {cond} and {yc} between 2000 and :ct
          and exists (select 1 from tech.patent_cpc c where c.kind = f.kind and c.doc_id = f.doc_id and c.first)
        group by 1"""), {"k": kind, "ct": ct}).all())
    base_rows = _baseline_rows("""
        select area, year, docs from tech.baseline_area_year where kind = :k and basis = :b and year between 2000 and :ct""",
        k=kind, b=basis, ct=ct)
    base = {(r["area"], r["year"]): int(r["docs"]) for r in base_rows or []}
    c = _rows(session, f"""
        select t.area, extract(year from a.announcement_date)::int as year, count(*) awards,
               coalesce(sum(a.counted_value), 0)::float value, count(*) filter (where pr.rd_stage is not null) rd,
               count(*) filter (where exists (select 1 from tech.award_patent_links l where l.award_action_id = a.id
                     and l.area = t.area and l.own_group and l.score >= :m)) backed
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        left join tech.award_profile pr on pr.award_action_id = a.id
        where {AWARD_FILTER} group by 1, 2""", m=LINK_MIN_SCORE)
    stages = _rows(session, f"""
        select extract(year from a.announcement_date)::int as year, pr.rd_stage stage, count(*) awards,
               coalesce(sum(a.counted_value), 0)::float value
        from tech.award_profile pr join award_actions a on a.id = pr.award_action_id
        where pr.rd_stage is not null and {AWARD_FILTER} group by 1, 2 order by 1, 2""")
    years = list(range(2000, ct + 1))
    cyears = sorted({r["year"] for r in c})
    P = {(r["area"], r["year"]): r for r in p}
    C = {(r["area"], r["year"]): r for r in c}
    areas = {}
    for k in keys:
        def pv(y, f):
            r = P.get((k, y))
            return int(r[f]) if r else 0
        areas[k] = {
            "patents": [pv(y, "n") for y in years],
            "share": [round(pv(y, "n") / tot[y], 5) if tot.get(y) else None for y in years],
            "dod_funded": [pv(y, "dod") for y in years],
            # like-for-like first-CPC shares: defense vs every US patent, and their ratio (specialisation)
            "defense_share_first_cpc": [round(pv(y, "first_n") / first_tot[y], 5) if k in has_cpc and first_tot.get(y)
                                        else None for y in years],
            "all_us_share_first_cpc": [round(base.get((k, y), 0) / base[("__all__", y)], 5)
                                       if k in has_cpc and base.get(("__all__", y)) else None for y in years],
            "awards": [int(C[(k, y)]["awards"]) if (k, y) in C else 0 for y in cyears],
            "value": [round(C[(k, y)]["value"]) if (k, y) in C else 0 for y in cyears],
            "rd_awards": [int(C[(k, y)]["rd"]) if (k, y) in C else 0 for y in cyears],
            "backed_awards": [int(C[(k, y)]["backed"]) if (k, y) in C else 0 for y in cyears],
        }
    return {"kind": kind, "basis": basis, "scope": scope, "years": years, "contract_years": cyears,
            "contract_partial_year": cyears[-1] if cyears and cyears[-1] > contract_last_full_year(session) else None,
            "patent_totals": [tot.get(y, 0) for y in years], "areas": areas, "names": tx.area_names(),
            "rd_stages": stages, "link_min_score": LINK_MIN_SCORE, "baseline_available": base_rows is not None}


# ---------------------------------------------------------------------------------------------------------- links
LINK_METHOD = (
    "Links compare each technology award's text (announcement without awardee/office boilerplate, plus USAspending "
    "description) with every patent in the same area filed since 2005, by cosine similarity of TF-IDF vectors over "
    "the terms the area's contracts use. A link needs at least two shared terms, one of them specific (a phrase, or "
    "a word used by at most 2% of the area's patents); a grant and its application count once. 'Backed by own "
    "patents' = the awardee's corporate group holds a patent with similarity >= 0.35. Calibration: in a random "
    "sample of awardee-owned links, 11 of 12 at >= 0.35 were about the award's subject (e.g. APG-79 AESA radar repair "
    "-> the maker's AESA subassembly patent), 4 of 6 at 0.25-0.35, and few below. Contract text is short, so a "
    "link means 'about the same thing in the same words', not that the patent is used on the contract.")


def links_summary(session: Session) -> dict:
    return _cached(("links_summary",), lambda: _links_summary(session))


def _links_summary(session):
    rows = _rows(session, f"""
        with aw as (
          select t.area, a.id, a.counted_value,
                 max(l.score) filter (where true) best_any,
                 max(l.score) filter (where l.own_group) best_own
          from tech.award_areas t join award_actions a on a.id = t.award_action_id
          left join tech.award_patent_links l on l.award_action_id = a.id and l.area = t.area
          where {AWARD_FILTER} group by 1, 2, 3)
        select area, count(*) awards,
               count(*) filter (where best_any >= :m) linked,
               count(*) filter (where best_own >= :m) backed,
               coalesce(sum(counted_value) filter (where best_own >= :m), 0)::float backed_value,
               coalesce(sum(counted_value), 0)::float value
        from aw group by 1""", m=LINK_MIN_SCORE)
    names = tx.area_names()
    top = _rows(session, f"""
        select coalesce(c.parent_company_id, c.id) group_id, max(pc.canonical_name) company,
               count(distinct a.id) awards,
               count(distinct a.id) filter (where l.own_group and l.score >= :m) backed
        from tech.award_areas t join award_actions a on a.id = t.award_action_id
        join award_companies ac on ac.award_action_id = a.id join companies c on c.id = ac.company_id
        join companies pc on pc.id = coalesce(c.parent_company_id, c.id)
        left join tech.award_patent_links l on l.award_action_id = a.id and l.area = t.area
        where {AWARD_FILTER} group by 1 having count(distinct a.id) >= 10
        order by 4 desc, 3 desc limit 25""", m=LINK_MIN_SCORE)
    for r in rows:
        r["area_name"] = names.get(r["area"], r["area"])
        r["linked_share"] = round(r["linked"] / r["awards"], 3) if r["awards"] else None
        r["backed_share"] = round(r["backed"] / r["awards"], 3) if r["awards"] else None
    rows.sort(key=lambda r: -(r["backed_share"] or 0))
    for r in top:
        r["backed_share"] = round(r["backed"] / r["awards"], 3)
    return {"areas": rows, "contractors": top, "min_score": LINK_MIN_SCORE, "method": LINK_METHOD}


def area_links(session: Session, area: str, limit: int = 30) -> dict:
    return _cached(("area_links", area, limit), lambda: _area_links(session, area, limit))


def _area_links(session, area, limit):
    pairs = _rows(session, f"""
        select l.award_action_id award_id, a.announcement_date::text date, a.counted_value::float value,
               left(coalesce(a.description, a.raw_text), 220) what,
               (select string_agg(distinct c.canonical_name, '; ') from award_companies ac
                  join companies c on c.id = ac.company_id where ac.award_action_id = a.id) companies,
               l.kind, l.doc_id, d.title, extract(year from d.filing_date)::int filed, l.score, l.own_group,
               l.shared_terms,
               (select string_agg(distinct coalesce(x.organization, x.individual_last), '; ') from patents.assignees x
                  where x.kind = l.kind and x.doc_id = l.doc_id) holder
        from tech.award_patent_links l join award_actions a on a.id = l.award_action_id
        join patents.documents d on d.kind = l.kind and d.doc_id = l.doc_id
        where l.area = :a and l.score >= :m and {AWARD_FILTER}
        order by l.own_group desc, a.announcement_date desc, l.score desc limit :n""", a=area, m=LINK_MIN_SCORE, n=limit)
    return {"area": area, "pairs": pairs, "min_score": LINK_MIN_SCORE, "method": LINK_METHOD}


def award_patents(session: Session, award_id: int) -> dict:
    rows = _rows(session, """
        select l.area, l.kind, l.doc_id, d.title, extract(year from d.filing_date)::int filed, l.score, l.own_group,
               l.rank, l.shared_terms
        from tech.award_patent_links l join patents.documents d on d.kind = l.kind and d.doc_id = l.doc_id
        where l.award_action_id = :i order by l.own_group desc, l.score desc""", i=award_id)
    return {"award_id": award_id, "links": rows, "min_score": LINK_MIN_SCORE, "method": LINK_METHOD}


# ------------------------------------------------------------------------------------------------------- missions
def missions(session: Session, kind: str = "p", basis: str = "filing", scope: str = "defense_core") -> dict:
    """NSS/NSSTS national-security missions: defense patents and DoD contract awards per mission and year."""
    return _cached(("missions", kind, basis, scope), lambda: _missions(session, kind, basis, scope))


def _missions(session, kind, basis, scope):
    w = windows(session, kind, basis)
    (r0, r1), (p0, p1) = w["patent_recent"], w["patent_prior"]
    (cr0, cr1), (cp0, cp1) = w["contract_recent"], w["contract_prior"]
    yc = pa._year_col(basis)
    cond = pa.SCOPES[scope]
    p = _rows(session, f"""
        select m.mission, {yc} as year, count(*) n from tech.patent_missions m
        join patents.doc_flags f using (kind, doc_id)
        where f.kind = :k and {cond} and {yc} between 2005 and :ct group by 1, 2""", k=kind, ct=w["patent_complete_through"])
    tot = dict(session.execute(text(f"""select {yc}, count(*) from patents.doc_flags f
        where f.kind = :k and {cond} and {yc} between 2005 and :ct group by 1"""), {"k": kind, "ct": w["patent_complete_through"]}).all())
    c = _rows(session, f"""
        select m.mission, extract(year from a.announcement_date)::int as year, count(*) awards,
               coalesce(sum(a.counted_value), 0)::float value
        from tech.award_missions m join award_actions a on a.id = m.award_action_id
        where {AWARD_FILTER} group by 1, 2""")
    call = {r["year"]: r for r in _rows(session, f"""
        select extract(year from a.announcement_date)::int as year, count(*) awards,
               count(distinct a.announcement_date) days
        from award_actions a where {AWARD_FILTER} group by 1""")}
    years = list(range(2005, w["patent_complete_through"] + 1))
    cyears = sorted({r["year"] for r in c})
    P = {(r["mission"], r["year"]): r["n"] for r in p}
    C = {(r["mission"], r["year"]): r for r in c}
    rows = []
    for m in tx.missions():
        def ps(lo, hi):
            return sum(P.get((m.key, y), 0) for y in range(lo, hi + 1))

        def ts(lo, hi):
            return sum(tot.get(y, 0) for y in range(lo, hi + 1))

        def cs(lo, hi, f):
            return sum(float(C[(m.key, y)][f]) for y in range(lo, hi + 1) if (m.key, y) in C)

        rec, pri = ps(r0, r1), ps(p0, p1)
        sr = rec / ts(r0, r1) if ts(r0, r1) else None
        sp = pri / ts(p0, p1) if ts(p0, p1) else None
        cv_r, cv_p = cs(cr0, cr1, "value"), cs(cp0, cp1, "value")
        ca_r, ca_p = cs(cr0, cr1, "awards"), cs(cp0, cp1, "awards")
        all_r = sum(int(call[y]["awards"]) for y in range(cr0, cr1 + 1) if y in call)
        all_p = sum(int(call[y]["awards"]) for y in range(cp0, cp1 + 1) if y in call)
        csr = ca_r / all_r if all_r else None
        csp = ca_p / all_p if all_p else None
        rows.append({
            "key": m.key, "name": m.name, "group": m.group, "defined_by_area": m.area,
            "contract_share_recent": round(csr, 5) if csr is not None else None,
            "contract_share_change_pts": round(100 * (csr - csp), 2) if csr is not None and csp is not None and ca_p >= 10 else None,
            "patents_recent": rec, "patents_prior": pri, "patent_growth_pct": _growth(rec, pri),
            "share_recent": round(sr, 5) if sr is not None else None,
            "share_change_pts": round(100 * (sr - sp), 2) if sr is not None and sp is not None else None,
            "contract_awards_recent": int(ca_r), "contract_awards_prior": int(ca_p),
            "contract_value_recent": round(cv_r), "contract_value_prior": round(cv_p),
            "contract_award_growth_pct": _growth(ca_r, ca_p) if ca_p >= 10 else None,
            "patents_series": [P.get((m.key, y), 0) for y in years],
            "share_series": [round(P.get((m.key, y), 0) / tot[y], 5) if tot.get(y) else None for y in years],
            "awards_series": [int(C[(m.key, y)]["awards"]) if (m.key, y) in C else 0 for y in cyears],
            "value_series": [round(C[(m.key, y)]["value"]) if (m.key, y) in C else 0 for y in cyears],
        })
    return {"kind": kind, "basis": basis, "scope": scope, "windows": w, "years": years, "contract_years": cyears,
            "contract_partial_year": cyears[-1] if cyears and cyears[-1] > w["contract_last_full_year"] else None,
            "rows": rows, "source": tx.config()["source"],
            "announcement_days": {y: int(call[y]["days"]) for y in cyears if y in call},
            "groups": {"battlefield_priority": "NSS battlefield priority", "battlefield": "Other battlefield-critical area",
                       "homeland": "Homeland defense", "industrial_base": "Defense industrial base"}}
