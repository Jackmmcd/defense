"""Review queue and human corrections (single local reviewer; no auth in the MVP).

Every decision is persisted as a ManualCorrection keyed by the source block hash
(so it survives re-parsing) and recorded in audit_log.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import (
    AuditLog, AwardAction, AwardCompany, Category, Company, CompanyAlias, ContractIdentifier, ManualCorrection, ReviewItem,
)
from backend.schemas.api import (
    ClearParentRequest, FieldCorrectionRequest, MergeCompaniesRequest, ReclassifyRequest, ResolveRequest, ReviewItemOut,
    SetParentRequest,
)
from backend.services.extractor import CORRECTABLE_FIELDS, coerce
from backend.services.normalizer import classify_action, flatten_parents, link_name_families
from backend.services.runs import now

router = APIRouter(tags=["review"])


def _jsonable(v):
    return None if v is None else str(v)


def _audit(db: Session, entity: str, eid: int | None, action: str, before=None, after=None, note=None) -> None:
    db.add(AuditLog(entity_type=entity, entity_id=eid, action=action, before=before, after=after, note=note))


@router.get("/api/review-queue")
def review_queue(status: str | None = "open", severity: str | None = None, reason_code: str | None = None,
                 field_name: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, le=500),
                 db: Session = Depends(get_db)):
    q = select(ReviewItem, AwardAction).outerjoin(AwardAction, AwardAction.id == ReviewItem.award_action_id)
    if status:
        q = q.where(ReviewItem.resolution_status == status)
    if severity:
        q = q.where(ReviewItem.severity == severity)
    if reason_code:
        q = q.where(ReviewItem.reason_code.like(f"{reason_code}%"))
    if field_name:
        q = q.where(ReviewItem.field_name == field_name)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    sev_order = func.array_position(["error", "warning", "info"], ReviewItem.severity)
    rows = db.execute(q.order_by(sev_order, ReviewItem.id).offset((page - 1) * page_size).limit(page_size)).all()
    items = []
    for item, act in rows:
        d = ReviewItemOut.model_validate(item).model_dump()
        if act is not None:
            d["award"] = {"id": act.id, "announcement_date": act.announcement_date, "raw_text": act.raw_text,
                          "agency_heading": act.original_agency_heading, "action_type": act.action_type,
                          "announced_value": act.announced_value, "value_type": act.value_type,
                          "contractors": [c.published_name for c in act.companies],
                          "company_ids": [c.company_id for c in act.companies]}
        items.append(d)
    reasons = dict(db.execute(select(ReviewItem.reason_code, func.count())
                              .where(ReviewItem.resolution_status == (status or "open"))
                              .group_by(ReviewItem.reason_code)).all())
    return {"items": items, "total": total or 0, "page": page, "page_size": page_size, "reason_counts": reasons}


def _record_field(db: Session, act: AwardAction, field: str, value, note: str | None, kind: str = "correct") -> None:
    if field not in CORRECTABLE_FIELDS:
        raise HTTPException(400, f"field '{field}' is not correctable; allowed: {sorted(CORRECTABLE_FIELDS)}")
    key = field if act.sub_order == 0 else f"{act.sub_order}:{field}"
    previous = getattr(act, field, None) if field != "category" else (act.category.name if act.category else None)
    db.execute(update(ManualCorrection).where(ManualCorrection.block_hash == act.block_hash,
                                              ManualCorrection.field_name == key).values(active=False))
    db.add(ManualCorrection(block_hash=act.block_hash, field_name=key, corrected_value=value if field == "category" else _jsonable(value),
                            previous_value=_jsonable(previous), correction_type=kind, note=note))
    if kind == "correct" and field != "category":
        setattr(act, field, coerce(field, value))
        act.extraction_method = "rules+manual"
    _audit(db, "award_action", act.id, f"{kind}:{field}", {"value": _jsonable(previous)}, {"value": _jsonable(value)}, note)


def _refresh_status(db: Session, act: AwardAction) -> None:
    open_n = db.scalar(select(func.count()).select_from(ReviewItem).where(
        ReviewItem.award_action_id == act.id, ReviewItem.resolution_status.in_(["open", "unresolved"]),
        ReviewItem.severity.in_(["error", "warning"])))
    if act.review_status != "superseded":
        act.review_status = "needs_review" if open_n else "reviewed"
    errors = db.scalar(select(func.count()).select_from(ReviewItem).where(
        ReviewItem.award_action_id == act.id, ReviewItem.resolution_status.in_(["open", "unresolved"]),
        ReviewItem.severity == "error"))
    if not errors and act.published_at is None and act.normalized_at is not None:
        act.published_at = now()


@router.post("/api/review-queue/{item_id}/resolve", response_model=ReviewItemOut)
def resolve(item_id: int, req: ResolveRequest, db: Session = Depends(get_db)):
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise HTTPException(404, "review item not found")
    act = db.get(AwardAction, item.award_action_id) if item.award_action_id else None
    field = req.field_name or item.field_name
    if req.action == "correct":
        if act is None:
            raise HTTPException(400, "item is not attached to an award")
        if field == "category":
            _reclassify(db, act, ReclassifyRequest(category=str(req.value), note=req.note))
        else:
            _record_field(db, act, field, req.value, req.note, "correct")
        item.resolution_status = "corrected"
    elif req.action == "confirm":
        if act is not None and field in CORRECTABLE_FIELDS:
            _record_field(db, act, field, getattr(act, field, None), req.note or "confirmed", "confirm")
        item.resolution_status = "confirmed"
    elif req.action == "dismiss":
        item.resolution_status = "dismissed"
    else:
        item.resolution_status = "unresolved"
    item.resolution_note, item.resolved_at = req.note, now()
    _audit(db, "review_item", item.id, f"resolve:{req.action}", None, {"field": field, "value": _jsonable(req.value)}, req.note)
    if act is not None:
        db.flush()
        _refresh_status(db, act)
    db.commit()
    return ReviewItemOut.model_validate(item)


def _reclassify(db: Session, act: AwardAction, req: ReclassifyRequest) -> None:
    cat = db.scalar(select(Category).where(Category.name == req.category, Category.parent_category_id.is_(None))
                    .order_by(Category.taxonomy_version.desc()))
    if cat is None:
        raise HTTPException(400, f"unknown category '{req.category}'")
    if req.subcategory and not db.scalar(select(Category).where(Category.name == req.subcategory,
                                                                Category.parent_category_id == cat.id)):
        raise HTTPException(400, f"unknown subcategory '{req.subcategory}' for '{req.category}'")
    before = act.category.name if act.category else None
    db.execute(update(ManualCorrection).where(ManualCorrection.block_hash == act.block_hash,
                                              ManualCorrection.field_name == "category").values(active=False))
    db.add(ManualCorrection(block_hash=act.block_hash, field_name="category",
                            corrected_value={"category": req.category, "subcategory": req.subcategory},
                            previous_value=before, correction_type="correct", note=req.note))
    db.flush()
    classify_action(db, act)
    _audit(db, "award_action", act.id, "reclassify", {"category": before},
           {"category": req.category, "subcategory": req.subcategory}, req.note)


@router.post("/api/awards/{award_id}/reclassify")
def reclassify(award_id: int, req: ReclassifyRequest, db: Session = Depends(get_db)):
    act = db.get(AwardAction, award_id)
    if act is None:
        raise HTTPException(404, "award not found")
    _reclassify(db, act, req)
    db.commit()
    return {"id": act.id, "category_id": act.category_id, "subcategory_id": act.subcategory_id,
            "classification_method": act.classification_method}


@router.post("/api/awards/{award_id}/correct")
def correct_field(award_id: int, req: FieldCorrectionRequest, db: Session = Depends(get_db)):
    act = db.get(AwardAction, award_id)
    if act is None:
        raise HTTPException(404, "award not found")
    _record_field(db, act, req.field_name, req.value, req.note)
    act.review_status = "reviewed"
    db.commit()
    return {"id": act.id, req.field_name: _jsonable(getattr(act, req.field_name, None))}


@router.post("/api/awards/{award_id}/supersede")
def supersede(award_id: int, note: str | None = None, db: Session = Depends(get_db)):
    """Exclude an award from value totals (e.g. replaced by a correction). Reversible via /restore."""
    act = db.get(AwardAction, award_id)
    if act is None:
        raise HTTPException(404, "award not found")
    _audit(db, "award_action", act.id, "supersede", {"review_status": act.review_status}, {"review_status": "superseded"}, note)
    act.review_status = "superseded"
    db.commit()
    return {"id": act.id, "review_status": act.review_status}


@router.post("/api/awards/{award_id}/restore")
def restore(award_id: int, db: Session = Depends(get_db)):
    act = db.get(AwardAction, award_id)
    if act is None:
        raise HTTPException(404, "award not found")
    _audit(db, "award_action", act.id, "restore", {"review_status": act.review_status}, {"review_status": "reviewed"})
    act.review_status = "reviewed"
    db.commit()
    return {"id": act.id, "review_status": act.review_status}


@router.post("/api/companies/merge")
def merge_companies(req: MergeCompaniesRequest, db: Session = Depends(get_db)):
    """Merge a company record into another (aliases become manually verified mappings, reused on re-ingest)."""
    if req.source_company_id == req.target_company_id:
        raise HTTPException(400, "source and target are the same")
    src, tgt = db.get(Company, req.source_company_id), db.get(Company, req.target_company_id)
    if src is None or tgt is None:
        raise HTTPException(404, "company not found")
    aliases = db.scalars(select(CompanyAlias).where(CompanyAlias.company_id == src.id)).all()
    for al in aliases:
        al.company_id, al.manually_verified, al.normalization_method, al.confidence = tgt.id, True, "manual", 1
    db.execute(update(AwardCompany).where(AwardCompany.company_id == src.id)
               .values(company_id=tgt.id, match_method="manual", match_confidence=1))
    db.execute(update(ContractIdentifier).where(ContractIdentifier.company_id == src.id).values(company_id=tgt.id))
    db.execute(update(Company).where(Company.parent_company_id == src.id).values(parent_company_id=tgt.id))
    db.execute(update(ReviewItem).where(ReviewItem.reason_code == f"possible_duplicate_company:{src.id}",
                                        ReviewItem.resolution_status == "open")
               .values(resolution_status="corrected", resolution_note=f"merged into #{tgt.id}", resolved_at=now()))
    _audit(db, "company", src.id, "merge", {"id": src.id, "name": src.canonical_name, "aliases": [a.alias for a in aliases]},
           {"merged_into": tgt.id, "name": tgt.canonical_name}, req.note)
    db.flush()
    db.delete(src)
    db.flush()
    link_name_families(db)  # the moved aliases can change which family names exist
    db.commit()
    return {"merged": req.source_company_id, "into": tgt.id, "aliases_moved": len(aliases)}


def _parent_state(c: Company) -> dict:
    return {"parent_company_id": c.parent_company_id, "parent_method": c.parent_method, "parent_evidence": c.parent_evidence}


@router.post("/api/companies/{company_id}/parent")
def set_parent(company_id: int, req: SetParentRequest, db: Session = Depends(get_db)):
    """Group a company under a parent (or keep it standalone with parent_company_id = null).
    Manual decisions override published and automatic links and survive re-normalization."""
    co = db.get(Company, company_id)
    if co is None:
        raise HTTPException(404, "company not found")
    before = _parent_state(co)
    if req.parent_company_id is None:
        co.parent_company_id, co.parent_evidence = None, "Kept standalone by reviewer"
    else:
        target = db.get(Company, req.parent_company_id)
        if target is None:
            raise HTTPException(404, "parent company not found")
        root = db.get(Company, target.parent_company_id) if target.parent_company_id else target
        if root.id == co.id:
            raise HTTPException(400, "a company cannot be grouped under itself or one of its own group")
        co.parent_company_id = root.id
        co.parent_evidence = f"Grouped under {root.canonical_name} by reviewer"
        # its own group moves with it, keeping groups one level deep
        db.execute(update(Company).where(Company.parent_company_id == co.id).values(parent_company_id=root.id))
    co.parent_method = "manual"
    if req.note:
        co.parent_evidence += f": {req.note}"
    db.flush()
    flatten_parents({c.id: c for c in db.scalars(select(Company)).all()})
    _audit(db, "company", co.id, "set_parent", before, _parent_state(co), req.note)
    db.commit()
    return {"id": co.id, **_parent_state(co)}


@router.delete("/api/companies/{company_id}/parent")
def clear_parent_decision(company_id: int, req: ClearParentRequest | None = None, db: Session = Depends(get_db)):
    """Drop a manual grouping decision and return the company to automatic grouping."""
    co = db.get(Company, company_id)
    if co is None:
        raise HTTPException(404, "company not found")
    if co.parent_method != "manual":
        raise HTTPException(400, "no manual grouping decision to clear")
    before = _parent_state(co)
    co.parent_company_id = co.parent_evidence = co.parent_method = None
    db.flush()
    link_name_families(db)
    _audit(db, "company", co.id, "clear_parent", before, _parent_state(co), req.note if req else None)
    db.commit()
    return {"id": co.id, **_parent_state(co)}


@router.get("/api/audit-log")
def audit_log(limit: int = Query(100, le=1000), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"id": r.id, "entity_type": r.entity_type, "entity_id": r.entity_id, "action": r.action, "before": r.before,
             "after": r.after, "note": r.note, "actor": r.actor, "created_at": r.created_at} for r in rows]
