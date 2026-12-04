"""Award endpoints: explorer list (server-side filtering/paging), detail, export."""
from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.db import get_db
from backend.models import (
    Agency, AwardAction, AwardCompany, AwardTag, Category, ContractEnrichment, ContractIdentifier, ManualCorrection,
    ReviewItem, Segment,
)
from backend.schemas.api import (
    AmountOut, AwardCompanyOut, AwardDetail, AwardListItem, EvidenceOut, IdentifierOut, LocationOut, Page,
    RelatedAction, ReviewItemOut,
)

router = APIRouter(prefix="/api/awards", tags=["awards"])

SORTS = {
    "date": AwardAction.announcement_date, "value": AwardAction.announced_value, "agency": Agency.canonical_name,
    "category": Category.name, "action_type": AwardAction.action_type, "contract_type": AwardAction.contract_type,
    "program": AwardAction.program_name, "bids": AwardAction.bid_count, "confidence": AwardAction.extraction_confidence,
}


class AwardFilters:
    def __init__(
        self,
        q: str | None = Query(None, description="full-text search over source text and program"),
        date_from: date | None = None, date_to: date | None = None,
        company_id: int | None = None, company: str | None = Query(None, description="contractor name contains"),
        agency_id: int | None = None, category_id: int | None = None,
        min_value: Decimal | None = None, max_value: Decimal | None = None,
        action_type: str | None = None, contract_type: str | None = None, value_type: str | None = None,
        program: str | None = None, contract_number: str | None = None,
        bid_count: int | None = None, bids_disclosed: bool | None = None,
        review_status: str | None = None, collective: bool | None = None,
        include_unpublished: bool = False, include_corrections: bool = True,
    ):
        params = dict(locals())  # note: locals() inside a comprehension would see the wrong scope
        params.pop("self")
        self.__dict__.update(params)

    def apply(self, q):
        c = []
        if not self.include_unpublished:
            c.append(AwardAction.published_at.is_not(None))
        if not self.include_corrections:
            c.append(AwardAction.action_type != "correction")
        if self.q:
            ts = func.websearch_to_tsquery("english", self.q)
            c.append(or_(AwardAction.search_vector.op("@@")(ts), AwardAction.raw_text.ilike(f"%{self.q}%")))
        if self.date_from:
            c.append(AwardAction.announcement_date >= self.date_from)
        if self.date_to:
            c.append(AwardAction.announcement_date <= self.date_to)
        if self.company_id:
            c.append(AwardAction.companies.any(AwardCompany.company_id == self.company_id))
        if self.company:
            c.append(AwardAction.companies.any(AwardCompany.published_name.ilike(f"%{self.company}%")))
        if self.agency_id:
            c.append(AwardAction.agency_id == self.agency_id)
        if self.category_id:
            c.append(or_(AwardAction.category_id == self.category_id, AwardAction.subcategory_id == self.category_id))
        if self.min_value is not None:
            c.append(AwardAction.announced_value >= self.min_value)
        if self.max_value is not None:
            c.append(AwardAction.announced_value <= self.max_value)
        if self.action_type:
            c.append(AwardAction.action_type == self.action_type)
        if self.contract_type:
            c.append(AwardAction.contract_type.ilike(f"%{self.contract_type}%"))
        if self.value_type:
            c.append(AwardAction.value_type == self.value_type)
        if self.program:
            c.append(AwardAction.program_name.ilike(f"%{self.program}%"))
        if self.contract_number:
            norm = "".join(ch for ch in self.contract_number.upper() if ch.isalnum())
            c.append(AwardAction.identifiers.any(ContractIdentifier.normalized_identifier.like(f"%{norm}%")))
        if self.bid_count is not None:
            c.append(AwardAction.bid_count == self.bid_count)
        if self.bids_disclosed is not None:
            c.append(AwardAction.bid_count.is_not(None) if self.bids_disclosed else AwardAction.bid_count.is_(None))
        if self.review_status:
            c.append(AwardAction.review_status == self.review_status)
        if self.collective is not None:
            c.append(AwardAction.is_collective.is_(self.collective))
        return q.where(and_(*c)) if c else q


def _base_query():
    return (select(AwardAction)
            .outerjoin(Agency, Agency.id == AwardAction.agency_id)
            .outerjoin(Category, Category.id == AwardAction.category_id)
            .options(selectinload(AwardAction.companies).selectinload(AwardCompany.company),
                     selectinload(AwardAction.identifiers), selectinload(AwardAction.agency),
                     selectinload(AwardAction.category), selectinload(AwardAction.subcategory),
                     selectinload(AwardAction.article)))


def to_list_item(a: AwardAction) -> AwardListItem:
    return AwardListItem(
        id=a.id, announcement_date=a.announcement_date, article_id=a.article_id,
        external_article_id=a.article.external_article_id if a.article else None,
        agency=a.agency.canonical_name if a.agency else None, original_agency_heading=a.original_agency_heading,
        contractors=[c.published_name for c in a.companies], company_ids=[c.company_id for c in a.companies],
        company_count=a.company_count, announced_value=a.announced_value, value_type=a.value_type,
        action_type=a.action_type, contract_type=a.contract_type,
        category=a.category.name if a.category else None, subcategory=a.subcategory.name if a.subcategory else None,
        program_name=a.program_name,
        contract_numbers=[i.identifier for i in a.identifiers if i.identifier_type in ("piid", "order")],
        bid_count=a.bid_count, review_status=a.review_status,
        extraction_confidence=float(a.extraction_confidence) if a.extraction_confidence is not None else None,
        is_synthetic=bool(a.article and a.article.is_synthetic), description=a.description,
    )


@router.get("", response_model=Page[AwardListItem])
def list_awards(f: AwardFilters = Depends(), sort: str = "date", order: str = "desc",
                page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    q = f.apply(_base_query())
    total = db.scalar(f.apply(select(func.count(AwardAction.id))
                              .select_from(AwardAction)
                              .outerjoin(Agency, Agency.id == AwardAction.agency_id)
                              .outerjoin(Category, Category.id == AwardAction.category_id)))
    col = SORTS.get(sort, AwardAction.announcement_date)
    direction = desc if order == "desc" else asc
    q = q.order_by(direction(col).nulls_last(), AwardAction.article_id, AwardAction.action_order)
    rows = db.scalars(q.offset((page - 1) * page_size).limit(page_size)).unique().all()
    return Page(items=[to_list_item(a) for a in rows], total=total or 0, page=page, page_size=page_size)


@router.get("/export", response_class=StreamingResponse)
def export_awards(f: AwardFilters = Depends(), db: Session = Depends(get_db)):
    """Export the current filtered result set as CSV (up to 100,000 rows)."""
    rows = db.scalars(f.apply(_base_query()).order_by(AwardAction.announcement_date, AwardAction.id).limit(100_000)).unique().all()
    buf = io.StringIO()
    cols = list(AwardListItem.model_fields)
    w = csv.writer(buf)
    w.writerow(cols + ["source_url", "raw_text"])
    for a in rows:
        item = to_list_item(a).model_dump()
        w.writerow([("; ".join(map(str, item[c])) if isinstance(item[c], list) else item[c]) for c in cols]
                   + [a.article.canonical_url, a.raw_text])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=awards_export.csv"})


_ENRICH_SKIP = {"raw_award", "contract_id", "id"}


def _federal_record(db: Session, a: AwardAction) -> dict | None:
    """What USAspending/FPDS reports for this award's contract, kept separate from the announcement.
    When the announcement names a modification, the matching reported action is singled out."""
    if not a.contract_id:
        return None
    e = db.scalar(select(ContractEnrichment).where(ContractEnrichment.contract_id == a.contract_id)
                  .options(selectinload(ContractEnrichment.transactions)))
    if e is None:
        return None
    out = {c.name: getattr(e, c.name) for c in ContractEnrichment.__table__.columns if c.name not in _ENRICH_SKIP}
    txs = [{"modification_number": t.modification_number, "action_date": t.action_date,
            "action_type": t.action_type_description, "description": t.description,
            "obligation": t.federal_action_obligation} for t in e.transactions]
    out["transactions"] = txs
    mod = (a.modification_number or "").replace("-", "").upper()
    out["matching_transaction"] = next((t for t in txs if mod and (t["modification_number"] or "").upper() == mod), None)
    return out


def _award_dict(a: AwardAction) -> dict:
    skip = {"search_vector"}
    d = {c.name: getattr(a, c.name) for c in AwardAction.__table__.columns if c.name not in skip}
    d["agency"] = a.agency.canonical_name if a.agency else None
    d["category"] = a.category.name if a.category else None
    d["subcategory"] = a.subcategory.name if a.subcategory else None
    d["contract_number_display"] = a.contract.display_number if a.contract else None
    return d


@router.get("/{award_id}", response_model=AwardDetail)
def award_detail(award_id: int, db: Session = Depends(get_db)):
    a = db.scalar(_base_query().where(AwardAction.id == award_id).options(
        selectinload(AwardAction.amounts), selectinload(AwardAction.locations), selectinload(AwardAction.evidence),
        selectinload(AwardAction.tags).selectinload(AwardTag.tag), selectinload(AwardAction.contract)))
    if a is None:
        raise HTTPException(404, "award not found")
    art = a.article
    seg = db.get(Segment, a.segment_id) if a.segment_id else None

    related: dict[int, RelatedAction] = {}

    def add(rel: AwardAction, why: str):
        if rel.id != a.id and rel.id not in related:
            related[rel.id] = RelatedAction(id=rel.id, announcement_date=rel.announcement_date, action_type=rel.action_type,
                                            announced_value=rel.announced_value, value_type=rel.value_type, relation=why,
                                            contractors=[c.published_name for c in rel.companies])
    norm_ids = [i.normalized_identifier for i in a.identifiers if i.identifier_type in ("piid", "order")]
    if a.parent_contract_number:
        norm_ids.append("".join(ch for ch in a.parent_contract_number if ch.isalnum()))
    if norm_ids:
        for rel in db.scalars(_base_query().where(AwardAction.identifiers.any(
                ContractIdentifier.normalized_identifier.in_(norm_ids))).limit(50)).unique():
            add(rel, "shares contract number")
    if a.contract_id:
        for rel in db.scalars(_base_query().where(AwardAction.contract_id == a.contract_id).limit(50)).unique():
            add(rel, "same underlying contract")
    if a.group_key:
        for rel in db.scalars(_base_query().where(AwardAction.group_key == a.group_key)).unique():
            add(rel, "announced in same paragraph")
    if a.corrects_award_action_id:
        rel = db.scalar(_base_query().where(AwardAction.id == a.corrects_award_action_id))
        if rel:
            add(rel, "corrected by this notice")
    for rel in db.scalars(_base_query().where(AwardAction.corrects_award_action_id == a.id)).unique():
        add(rel, "correction notice for this award")

    companies = []
    for c in a.companies:
        out = AwardCompanyOut.model_validate(c)
        out.canonical_name = c.company.canonical_name if c.company else None
        companies.append(out)
    reviews = db.scalars(select(ReviewItem).where(ReviewItem.award_action_id == a.id).order_by(ReviewItem.id)).all()
    corrections = db.scalars(select(ManualCorrection).where(ManualCorrection.block_hash == a.block_hash)
                             .order_by(ManualCorrection.created_at)).all()
    return AwardDetail(
        award=_award_dict(a),
        article={"id": art.id, "external_article_id": art.external_article_id, "title": art.title,
                 "canonical_url": art.canonical_url, "announcement_date": art.announcement_date,
                 "is_synthetic": art.is_synthetic, "source_kind": art.source_kind, "fetched_at": art.fetched_at,
                 "content_hash": art.content_hash, "raw_html_path": art.raw_html_path,
                 "aliases": [u.discovered_url for u in art.urls], "retrieved_via": art.retrieved_via,
                 "mirror_url": art.mirror_url, "snapshot_timestamp": art.snapshot_timestamp},
        companies=companies,
        amounts=[AmountOut.model_validate(x) for x in a.amounts],
        identifiers=[IdentifierOut.model_validate(x) for x in a.identifiers],
        locations=[LocationOut.model_validate(x) for x in a.locations],
        evidence=[EvidenceOut.model_validate(x) for x in a.evidence],
        tags=[{"name": t.tag.name, "type": t.tag.tag_type, "method": t.method, "evidence": t.evidence} for t in a.tags],
        review_items=[ReviewItemOut.model_validate(r) for r in reviews],
        related=list(related.values()),
        segment=None if seg is None else {"id": seg.id, "block_order": seg.block_order, "raw_text": seg.raw_text,
                                          "paragraph_start": seg.paragraph_start, "paragraph_end": seg.paragraph_end,
                                          "paragraph_count": seg.paragraph_count, "confidence": seg.confidence,
                                          "segment_type": seg.segment_type, "notes": seg.segmentation_notes,
                                          "block_hash": seg.block_hash},
        manual_corrections=[{"id": m.id, "field_name": m.field_name, "corrected_value": m.corrected_value,
                             "previous_value": m.previous_value, "type": m.correction_type, "note": m.note,
                             "active": m.active, "created_at": m.created_at} for m in corrections],
        federal_record=_federal_record(db, a),
    )


__all__ = ["router", "AwardFilters", "to_list_item", "_base_query"]
