"""DoD Other Transaction agreements harvested from FPDS (a separate source from the announcements)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.api.analytics_service import OT_METHODOLOGY, _exact
from backend.db import get_db

router = APIRouter(prefix="/api/other-transactions", tags=["other-transactions"])

SORT = {"value": "total_base_and_all_options_value", "obligated": "total_obligated_amount",
        "date": "coalesce(effective_date, first_signed_date)", "last_action": "last_signed_date",
        "vendor": "vendor_name"}
COLUMNS = """g.agreement_key, g.piid, g.referenced_idv_piid, g.record_kind, g.type_of_agreement, g.description,
             g.effective_date, g.award_signed_date, g.first_signed_date, g.last_signed_date,
             g.ultimate_completion_date, g.transaction_count, g.total_obligated_amount,
             g.total_base_and_exercised_value, g.total_base_and_all_options_value, g.vendor_name, g.uei,
             g.parent_uei_name, g.company_id, co.canonical_name AS company_name, g.is_consortium,
             g.parent_idv_description, g.parent_idv_vendor_name, g.contracting_agency_name,
             g.contracting_office_name, g.funding_agency_name, g.psc_code, g.psc_description,
             g.nontraditional_participation, g.extent_competed, g.announced_contract_id, g.fpds_url"""


@router.get("")
def list_other_transactions(
        q: str | None = Query(None, description="vendor, description, PIID or office"),
        company_id: int | None = None,
        kind: str | None = Query(None, pattern="^(agreement|order|idv)$"),
        type_of_agreement: str | None = Query(None, description="PROTOTYPE | PRODUCTION | RESEARCH"),
        consortium: bool | None = None,
        also_announced: bool | None = None,
        min_value: float | None = None,
        signed_from: date | None = None, signed_to: date | None = None,
        sort: str = "value", order: str = "desc",
        page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
        db: Session = Depends(get_db)) -> dict:
    where, p = ["true"], {}
    if q:
        where.append("""(g.vendor_name ILIKE :q OR g.description ILIKE :q OR g.piid ILIKE :q
                         OR g.contracting_office_name ILIKE :q OR co.canonical_name ILIKE :q
                         OR g.parent_idv_description ILIKE :q
                         OR EXISTS (SELECT 1 FROM fpds_ot_transactions t WHERE t.piid = g.piid
                                    AND coalesce(t.referenced_idv_piid, '') = coalesce(g.referenced_idv_piid, '')
                                    AND t.description ILIKE :q))""")
        p["q"] = f"%{q.strip()}%"
    if company_id:
        where.append("(g.company_id = :cid OR co.parent_company_id = :cid)")
        p["cid"] = company_id
    if kind:
        where.append("g.record_kind = :kind")
        p["kind"] = kind
    if type_of_agreement:
        where.append("upper(g.type_of_agreement) = upper(:toa)")
        p["toa"] = type_of_agreement
    if consortium is not None:
        where.append("coalesce(g.is_consortium, false) = :cons")
        p["cons"] = consortium
    if also_announced is not None:
        where.append("(g.announced_contract_id IS NOT NULL) = :ann")
        p["ann"] = also_announced
    if min_value is not None:
        where.append("g.total_base_and_all_options_value >= :minv")
        p["minv"] = min_value
    if signed_from:
        where.append("g.last_signed_date >= :sf")
        p["sf"] = signed_from
    if signed_to:
        where.append("coalesce(g.effective_date, g.first_signed_date) <= :st")
        p["st"] = signed_to
    base = f"FROM fpds_ot_agreements g LEFT JOIN companies co ON co.id = g.company_id WHERE {' AND '.join(where)}"
    col = SORT.get(sort, SORT["value"])
    direction = "ASC" if order == "asc" else "DESC"
    total = db.execute(text(f"SELECT count(*) {base}"), p).scalar() or 0
    summary = _exact(dict(db.execute(text(f"""
        SELECT coalesce(sum(g.total_base_and_all_options_value) FILTER (WHERE g.record_kind <> 'idv'), 0) AS value,
               coalesce(sum(g.total_obligated_amount) FILTER (WHERE g.record_kind <> 'idv'), 0) AS obligated,
               count(*) FILTER (WHERE g.record_kind <> 'idv') AS agreements_and_orders,
               count(*) FILTER (WHERE g.record_kind = 'idv') AS idvs,
               count(DISTINCT g.company_id) AS companies {base}"""), p).one()._mapping))
    rows = db.execute(text(f"SELECT {COLUMNS} {base} ORDER BY {col} {direction} NULLS LAST, g.piid "
                           f"LIMIT :lim OFFSET :off"), {**p, "lim": page_size, "off": (page - 1) * page_size})
    coverage = _exact(dict(db.execute(text("""
        SELECT min(window_start) AS harvested_from, max(window_end) AS harvested_to,
               count(*) FILTER (WHERE status <> 'complete') AS incomplete_windows
        FROM fpds_harvest_windows""")).one()._mapping))
    return {"items": [_exact(dict(r._mapping)) for r in rows], "total": total, "page": page, "page_size": page_size,
            "summary": summary, "coverage": coverage, "methodology": OT_METHODOLOGY}


@router.get("/transactions")
def agreement_transactions(piid: str, referenced_idv_piid: str | None = None, db: Session = Depends(get_db)) -> dict:
    """Every harvested FPDS action for one agreement/order/IDV, oldest first."""
    rows = db.execute(text("""
        SELECT mod_number, signed_date, action_type_description, reason_for_modification, description,
               obligated_amount, base_and_all_options_value, total_obligated_amount,
               total_base_and_all_options_value, vendor_name, fpds_status, fpds_url
        FROM fpds_ot_transactions
        WHERE piid = :piid AND coalesce(referenced_idv_piid, '') = coalesce(:ref, '')
        ORDER BY signed_date, mod_number"""), {"piid": piid.upper().replace("-", ""), "ref": referenced_idv_piid})
    items = [_exact(dict(r._mapping)) for r in rows]
    if not items:
        raise HTTPException(404, "no FPDS Other Transaction records for this PIID")
    return {"piid": piid, "referenced_idv_piid": referenced_idv_piid, "transactions": items}
