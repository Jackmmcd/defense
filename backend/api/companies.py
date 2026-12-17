from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.api.analytics_service import (
    COUNTED, OT_METHODOLOGY, _exact, company_metrics, company_sql, ot_company_metrics, ot_company_sql,
)
from backend.api.awards import _base_query, to_list_item
from backend.db import get_db
from backend.models import AwardAction, AwardCompany, Company, CompanyAlias
from backend.schemas.api import CompanyDetail, CompanyListItem, Page

router = APIRouter(prefix="/api/companies", tags=["companies"])

SORT = {"direct_value": "direct_announced_value", "awards": "award_count", "shared_value": "shared_vehicle_value",
        "agencies": "agency_count", "categories": "category_count", "name": "canonical_name", "last_date": "last_date",
        "ot_value": "ot_value", "ot_agreements": "ot_agreement_count", "patents": "patent_count"}

# Granted US patents the company owns: ANY assignee position matched to the company (patents.assignee_company_match,
# including OT-only companies), whatever the patent class. Not restricted to defense-core patents: a defense firm
# whose patents sit in software, sensing or aircraft classes without a DoD funding statement (Anduril, Shield AI,
# Skydio, Palantir) would otherwise show none. The defense-core subset is reported next to it on the profile.
# Rolled up to the group when {cid} is the group key.
# Owned = the company is an assignee OR an organization applicant (since the AIA the owner is often named only as
# applicant on published applications; patents.applicants, matched in patents-flags).
OWNED_DOCS = """
    SELECT a.kind, a.doc_id, pm.company_id FROM patents.assignee_company_match pm
    JOIN patents.assignees a ON a.assignee_id = pm.assignee_id
    UNION
    SELECT ap.kind, ap.doc_id, am.company_id FROM patents.applicant_company_match am
    JOIN patents.applicants ap ON ap.organization = am.organization"""
PATENT_SQL = """
    SELECT {cid} AS company_id, count(DISTINCT o.doc_id) AS patent_count
    FROM (""" + OWNED_DOCS + """) o
    JOIN companies c0 ON c0.id = o.company_id
    WHERE o.kind = 'g'
    GROUP BY 1"""
NO_PATENTS_SQL = "SELECT NULL::int AS company_id, 0 AS patent_count WHERE false"


def _has_patents(db: Session) -> bool:
    """Patent tables are optional (loaded separately with patents-load / patents-flags)."""
    return db.execute(text("SELECT to_regclass('patents.doc_flags') IS NOT NULL")).scalar()

# Companies with announced awards and/or FPDS Other Transactions. Announcement metrics and OT
# metrics come from separate sources and are reported side by side, never summed.
LIST_SQL = """
    SELECT co.id AS company_id, co.canonical_name,
           coalesce(m.award_count, 0) AS award_count,
           coalesce(m.direct_announced_value, 0) AS direct_announced_value,
           coalesce(m.sole_award_count, 0) AS sole_award_count,
           coalesce(m.shared_award_count, 0) AS shared_award_count,
           coalesce(m.shared_vehicle_value, 0) AS shared_vehicle_value,
           coalesce(m.total_vehicle_value, 0) AS total_vehicle_value,
           coalesce(m.agency_count, 0) AS agency_count, coalesce(m.category_count, 0) AS category_count,
           m.first_date, greatest(m.last_date, o.ot_last_date) AS last_date,
           coalesce(o.ot_agreement_count, 0) AS ot_agreement_count, coalesce(o.ot_value, 0) AS ot_value,
           coalesce(o.ot_obligated, 0) AS ot_obligated, coalesce(o.ot_consortium_value, 0) AS ot_consortium_value,
           coalesce(o.ot_idv_count, 0) AS ot_idv_count, coalesce(p.patent_count, 0) AS patent_count
    FROM companies co
    LEFT JOIN ({ann}) m ON m.company_id = co.id
    LEFT JOIN ({ot}) o ON o.company_id = co.id
    LEFT JOIN ({pat}) p ON p.company_id = co.id
    WHERE (m.company_id IS NOT NULL OR o.company_id IS NOT NULL) {rollup} {extra}
"""


# The list query aggregates every award and OT row (~5 s). Cache the full, unfiltered row set per
# grouping for a few minutes; search, filtering, sorting and paging then run on the cached rows.
LIST_TTL = 600
_LIST_CACHE: dict[bool, tuple[float, list[dict]]] = {}


def _all_rows(db: Session, rollup: bool, force: bool = False) -> list[dict]:
    hit = _LIST_CACHE.get(rollup)
    if hit and not force and time.time() - hit[0] < LIST_TTL:
        return hit[1]
    sql = LIST_SQL.format(ann=company_sql(rollup), ot=ot_company_sql(rollup), extra="",
                          pat=PATENT_SQL.format(cid="coalesce(c0.parent_company_id, c0.id)" if rollup else "c0.id")
                          if _has_patents(db) else NO_PATENTS_SQL,
                          rollup="AND co.parent_company_id IS NULL" if rollup else "")
    rows = [dict(r._mapping) for r in db.execute(text(sql))]
    _LIST_CACHE[rollup] = (time.time(), rows)
    return rows


def clear_list_cache() -> None:
    _LIST_CACHE.clear()


def refresh_list_cache(db: Session) -> None:
    """Rebuild both groupings (called at startup and periodically, so visitors never wait for a cold build)."""
    for rollup in (False, True):
        _all_rows(db, rollup, force=True)


@router.get("", response_model=Page[CompanyListItem])
def list_companies(q: str | None = None, sort: str = "direct_value", order: str = "desc",
                   rollup: bool = Query(False, description="group divisions and name families under their parent"),
                   has_ot: bool = Query(False, description="only companies with FPDS Other Transactions"),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    rows = _all_rows(db, rollup)
    if q:
        # grouped: a group is found by any member's name or alias ("USG" finds the Palantir group)
        member = "coalesce(mc.parent_company_id, mc.id)" if rollup else "mc.id"
        ids = set(db.execute(text(f"""SELECT DISTINCT {member} FROM companies mc
                   LEFT JOIN company_aliases ca ON ca.company_id = mc.id
                   WHERE mc.canonical_name ILIKE :q OR ca.alias ILIKE :q"""), {"q": f"%{q}%"}).scalars())
        rows = [r for r in rows if r["company_id"] in ids]
    if has_ot:
        rows = [r for r in rows if r["ot_agreement_count"] or r["ot_idv_count"]]
    col = SORT.get(sort, "direct_announced_value")
    desc = order != "asc"
    # ties by name ascending (stable sort: name first, then the column); NULLs last
    present = sorted(sorted((r for r in rows if r[col] is not None), key=lambda r: r["canonical_name"]),
                     key=lambda r: r[col], reverse=desc)
    ordered = present + sorted((r for r in rows if r[col] is None), key=lambda r: r["canonical_name"])
    start = (page - 1) * page_size
    return Page(items=[CompanyListItem(**r) for r in ordered[start:start + page_size]], total=len(ordered),
                page=page, page_size=page_size)


@router.get("/{company_id}", response_model=CompanyDetail)
def company_detail(company_id: int, db: Session = Depends(get_db)):
    co = db.get(Company, company_id)
    if co is None:
        raise HTTPException(404, "company not found")
    # A group head's profile covers the whole group (as its row on the grouped list does); each award counts once.
    divisions = db.scalars(select(Company).where(Company.parent_company_id == co.id).order_by(Company.canonical_name)).all()
    ids = [co.id, *[d.id for d in divisions]]
    is_group = len(ids) > 1
    aliases = db.scalars(select(CompanyAlias).where(CompanyAlias.company_id.in_(ids)).order_by(CompanyAlias.alias)).all()

    def grouped(col: str, join: str, order: str = "award_count DESC") -> list[dict]:
        return [_exact(dict(r._mapping)) for r in db.execute(text(f"""
            WITH x AS (
                SELECT a.id, {col} AS label, a.counted_value, a.company_count, count(*) AS members
                FROM award_actions a JOIN award_companies ac ON ac.award_action_id = a.id {join}
                WHERE ac.company_id = ANY(:ids) AND {COUNTED} GROUP BY 1, 2, 3, 4)
            SELECT label, count(*) AS award_count,
                   coalesce(sum(counted_value) FILTER (WHERE members = company_count), 0) AS direct_value,
                   coalesce(sum(counted_value) FILTER (WHERE members < company_count), 0) AS shared_vehicle_value
            FROM x GROUP BY 1 ORDER BY {order}"""), {"ids": ids})]
    largest = db.scalars(_base_query().where(AwardAction.companies.any(AwardCompany.company_id.in_(ids)),
                                             AwardAction.published_at.is_not(None))
                         .order_by(AwardAction.announced_value.desc().nulls_last()).limit(25)).unique().all()
    locs = [dict(r._mapping) for r in db.execute(text("""
        SELECT ac.published_name, ac.published_location, count(*) AS n, min(a.announcement_date) AS first_seen
        FROM award_companies ac JOIN award_actions a ON a.id = ac.award_action_id WHERE ac.company_id = ANY(:ids)
        GROUP BY 1, 2 ORDER BY n DESC"""), {"ids": ids})]
    parent = db.get(Company, co.parent_company_id) if co.parent_company_id else None
    return CompanyDetail(
        company={"id": co.id, "canonical_name": co.canonical_name, "normalized_name": co.normalized_name,
                 "match_key": co.match_key, "city": co.city, "state": co.state, "country": co.country,
                 "is_joint_venture": co.is_joint_venture, "first_seen_date": co.first_seen_date,
                 "parent_company": None if parent is None else {"id": parent.id, "name": parent.canonical_name},
                 "parent_evidence": co.parent_evidence, "parent_method": co.parent_method,
                 "divisions": [{"id": d.id, "name": d.canonical_name, "evidence": d.parent_evidence,
                                "method": d.parent_method} for d in divisions]},
        aliases=[{"alias": a.alias, "method": a.normalization_method, "confidence": a.confidence,
                  "manually_verified": a.manually_verified} for a in aliases],
        metrics=group_metrics(db, co.id) if is_group else company_metrics(db, co.id),
        other_transactions={
            "metrics": ot_group_metrics(db, co.id) if is_group else ot_company_metrics(db, co.id),
            "agreements": [_exact(dict(r._mapping)) for r in db.execute(text("""
                SELECT agreement_key, piid, referenced_idv_piid, record_kind, type_of_agreement, description,
                       effective_date, award_signed_date, last_signed_date, ultimate_completion_date,
                       transaction_count, total_obligated_amount, total_base_and_all_options_value, vendor_name,
                       is_consortium, contracting_agency_name, contracting_office_name, psc_description,
                       announced_contract_id, fpds_url
                FROM fpds_ot_agreements WHERE company_id = ANY(:ids)
                ORDER BY total_base_and_all_options_value DESC NULLS LAST LIMIT 200"""), {"ids": ids})],
            "methodology": OT_METHODOLOGY,
        },
        by_agency=grouped("coalesce(ag.canonical_name, '(none)')", "LEFT JOIN agencies ag ON ag.id = a.agency_id"),
        by_category=grouped("coalesce(c.name, '(none)')", "LEFT JOIN categories c ON c.id = a.category_id"),
        by_year=grouped("extract(year FROM a.announcement_date)::int", "", order="label"),
        largest_awards=[to_list_item(a) for a in largest],
        published_locations=locs,
        patents=company_patents(db, ids) if _has_patents(db) else None,
    )


def group_metrics(db: Session, cid: int) -> dict:
    rows = [_exact(dict(r._mapping)) for r in db.execute(text(company_sql(True, "AND co.id = :cid")), {"cid": cid})]
    return rows[0] if rows else company_metrics(db, cid)


def ot_group_metrics(db: Session, cid: int) -> dict:
    rows = [_exact(dict(r._mapping)) for r in db.execute(
        text(f"SELECT * FROM ({ot_company_sql(True)}) o WHERE o.company_id = :cid"), {"cid": cid})]
    return rows[0] if rows else ot_company_metrics(db, cid)


DEFENSE_CORE = "coalesce(f.dod_funded OR f.dod_owned OR f.defense_cpc_core, false)"


def company_patents(db: Session, ids: list[int]) -> dict:
    """Granted patents the company or its group owns (any assignee or organization-applicant position), with the
    defense-core subset."""
    own = f"""WITH own AS (
        SELECT DISTINCT o.kind, o.doc_id FROM ({OWNED_DOCS}) o WHERE o.company_id = ANY(:ids) AND o.kind = 'g')"""
    src = """FROM own JOIN patents.documents d ON d.kind = own.kind AND d.doc_id = own.doc_id
        LEFT JOIN patents.doc_flags f ON f.kind = own.kind AND f.doc_id = own.doc_id
        WHERE coalesce(d.withdrawn, false) = false"""
    by_year = [dict(r._mapping) for r in db.execute(text(f"""{own}
        SELECT extract(year FROM d.filing_date)::int AS year, count(*) AS n,
               count(*) FILTER (WHERE {DEFENSE_CORE}) AS defense_core,
               count(*) FILTER (WHERE coalesce(f.dod_funded, false)) AS dod_funded
        {src} AND d.filing_date IS NOT NULL GROUP BY 1 ORDER BY 1"""), {"ids": ids})]
    recent = [dict(r._mapping) for r in db.execute(text(f"""{own}
        SELECT d.doc_id, d.title, extract(year FROM d.filing_date)::int AS year,
               coalesce(f.dod_funded, false) AS dod_funded, {DEFENSE_CORE} AS defense_core
        {src} ORDER BY d.filing_date DESC NULLS LAST, d.doc_id DESC LIMIT 10"""), {"ids": ids})] if by_year else []
    return {"total": sum(r["n"] for r in by_year), "defense_core": sum(r["defense_core"] for r in by_year),
            "dod_funded": sum(r["dod_funded"] for r in by_year), "by_year": by_year, "recent": recent,
            "definition": "Granted US patents with the company (or a company in its group) among the assignees or "
                          "organization applicants, any "
                          "patent class. Defense-core: DoD-funded, DoD-owned or in an inherently military patent class."}

