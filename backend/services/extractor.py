"""JOB D - EXTRACT: candidate blocks -> structured award_actions (+children).

Order of precedence for every field:
  1. Human-reviewed manual_corrections (keyed by block hash)  -> method 'manual'
  2. Deterministic rules (cached in normalization_cache)       -> method 'rules'
  3. Optional AI assistance for low-confidence blocks (cached, validated
     against the source text; only fills fields the rules left empty) -> 'ai'
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import PARSER_VERSION, get_settings
from backend.models import (
    Article, AwardAction, AwardAmount, AwardCompany, AwardLocation, ContractIdentifier, ExtractionEvidence,
    ManualCorrection, NormalizationCache, ReviewItem, Segment,
)
from backend.parsers.extract import (
    ExtractedAward, ExtractedCompany, ExtractedIdentifier, ExtractedLocation, extract_block,
)
from backend.parsers.money import Amount
from backend.services.runs import add_review_item, tracked_run

log = logging.getLogger("extract")
TASK = "extract_award"

# Fields a reviewer may correct, with their python type for coercion.
CORRECTABLE_FIELDS = {
    "announced_value": Decimal, "obligated_value": Decimal, "value_type": str, "contract_type": str,
    "action_type": str, "description": str, "program_name": str, "completion_date": date, "bid_count": int,
    "contracting_office": str, "parent_contract_number": str, "category": str, "is_sole_source": bool,
}


# ---------------------------------------------------------------------------
# cache (de)serialization
# ---------------------------------------------------------------------------
def awards_from_json(items: list[dict]) -> list[ExtractedAward]:
    out = []
    for d in items:
        d = dict(d)
        comps = [ExtractedCompany(**{**c, "allocation_amount": Decimal(c["allocation_amount"]) if c.get("allocation_amount") else None})
                 for c in d.pop("companies")]
        amts = [Amount(**{**x, "value": Decimal(x["value"])}) for x in d.pop("amounts")]
        ids = [ExtractedIdentifier(**x) for x in d.pop("identifiers")]
        locs = [ExtractedLocation(**{**x, "work_percentage": Decimal(x["work_percentage"]) if x["work_percentage"] else None})
                for x in d.pop("locations")]
        for k in ("announced_value", "obligated_value", "ceiling_value", "cumulative_value", "total_with_options_value"):
            d[k] = Decimal(d[k]) if d.get(k) is not None else None
        for k in ("completion_date", "corrected_reference_date"):
            d[k] = date.fromisoformat(d[k]) if d.get(k) else None
        d["review_reasons"] = [tuple(x) for x in d.get("review_reasons", [])]
        out.append(ExtractedAward(companies=comps, amounts=amts, identifiers=ids, locations=locs, **d))
    return out


def cached_extract(session: Session, seg: Segment) -> tuple[list[ExtractedAward], bool]:
    hit = session.scalar(select(NormalizationCache).where(
        NormalizationCache.content_hash == seg.block_hash, NormalizationCache.task_name == TASK,
        NormalizationCache.parser_or_model_version == PARSER_VERSION, NormalizationCache.prompt_version == "none"))
    if hit is not None:
        hit.hit_count += 1
        return awards_from_json(hit.result_json["awards"]), True
    awards = extract_block(seg.raw_text, seg.segment_type, float(seg.confidence))
    session.add(NormalizationCache(content_hash=seg.block_hash, task_name=TASK, parser_or_model_version=PARSER_VERSION,
                                   prompt_version="none", result_json={"awards": [a.to_json() for a in awards]}))
    session.flush()
    return awards, False


# ---------------------------------------------------------------------------
# manual corrections
# ---------------------------------------------------------------------------
def coerce(field: str, value):
    if value is None:
        return None
    typ = CORRECTABLE_FIELDS.get(field, str)
    if typ is Decimal:
        return Decimal(str(value).replace(",", "").replace("$", ""))
    if typ is date:
        return date.fromisoformat(str(value))
    if typ is int:
        return int(value)
    if typ is bool:
        return str(value).lower() in ("1", "true", "yes")
    return str(value)


def apply_corrections(session: Session, action: AwardAction) -> list[str]:
    applied = []
    rows = session.scalars(select(ManualCorrection).where(
        ManualCorrection.block_hash == action.block_hash, ManualCorrection.active.is_(True))
        .order_by(ManualCorrection.created_at)).all()
    for c in rows:
        if c.correction_type != "correct" or c.field_name == "category":
            continue
        key = c.field_name
        if key.startswith(f"{action.sub_order}:"):
            key = key.split(":", 1)[1]
        elif ":" in key:
            continue
        if key in CORRECTABLE_FIELDS and hasattr(action, key):
            setattr(action, key, coerce(key, c.corrected_value))
            action.evidence.append(ExtractionEvidence(field_name=key, value_text=str(c.corrected_value),
                                                      source_text=c.note, extraction_method="manual", confidence=1))
            applied.append(key)
    if applied:
        action.extraction_method = "rules+manual"
        action.review_status = "reviewed"
    return applied


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------
def persist_award(session: Session, art: Article, seg: Segment, a: ExtractedAward, order: int, group_key: str | None) -> AwardAction:
    act = AwardAction(
        article_id=art.id, segment_id=seg.id, action_order=order, sub_order=a.sub_order, group_key=group_key,
        announcement_date=art.announcement_date, original_agency_heading=seg.original_agency_heading,
        raw_text=a.raw_text, block_hash=seg.block_hash, description=a.description, program_name=a.program_name,
        announced_value=a.announced_value, value_type=a.value_type, announced_value_text=a.announced_value_text,
        obligated_value=a.obligated_value, ceiling_value=a.ceiling_value, cumulative_value=a.cumulative_value,
        total_with_options_value=a.total_with_options_value, is_value_shared=a.is_value_shared, currency=a.currency,
        contract_type=a.contract_type, action_type=a.action_type, is_modification=a.is_modification,
        is_option_exercise=a.is_option_exercise, is_order=a.is_order, is_idiq=a.is_idiq,
        is_multiple_award=a.is_multiple_award, is_collective=a.is_collective, is_correction=a.is_correction,
        company_count=len(a.companies), parent_contract_number=a.parent_contract_number,
        modification_number=a.modification_number, completion_date=a.completion_date,
        completion_date_precision=a.completion_date_precision, completion_text=a.completion_text,
        bid_count=a.bid_count, bid_text=a.bid_text, is_sole_source=a.is_sole_source,
        contracting_office=a.contracting_office, contracting_office_location=a.contracting_office_location,
        funding_fiscal_years=a.funding_fiscal_years, funding_text=a.funding_text,
        corrected_reference_text=a.corrected_reference_text,
        extraction_method="rules", extraction_confidence=a.confidence, missing_fields=a.missing_fields,
        ambiguous_fields=a.ambiguous_fields, review_status="ok", parser_version=a.parser_version,
    )
    for c in a.companies:
        act.companies.append(AwardCompany(
            company_order=c.order, published_name=c.published_name, published_location=c.published_location,
            city=c.city, state=c.state, country=c.country, affiliation_text=c.affiliation_text,
            relationship_type="co_awardee" if len(a.companies) > 1 else "sole_awardee",
            allocation_amount=c.allocation_amount, is_collective_award=len(a.companies) > 1,
            company_contract_number=c.company_contract_number, small_business_marker=c.small_business_marker,
        ))
    for am in a.amounts:
        act.amounts.append(AwardAmount(position=am.position, amount=am.value, amount_type=am.amount_type, currency=am.currency,
                                       fiscal_year=am.fiscal_year, evidence_text=am.evidence_text, raw_phrase=am.raw_phrase))
    for i in a.identifiers:
        act.identifiers.append(ContractIdentifier(identifier=i.identifier, normalized_identifier=i.normalized,
                                                  identifier_type=i.identifier_type,
                                                  published_company_name=i.published_company_name,
                                                  evidence_text=i.evidence_text))
    for l in a.locations:
        act.locations.append(AwardLocation(location_type=l.location_type, original_text=l.original_text, city=l.city,
                                           state=l.state, country=l.country, work_percentage=l.work_percentage))
    for field_name, src in a.evidence.items():
        val = getattr(a, field_name, None)
        if field_name == "companies":
            val = "; ".join(c.published_name for c in a.companies)
        elif field_name == "work_locations":
            val = "; ".join(l.original_text for l in a.locations if l.location_type == "work")
        elif field_name == "corrected_reference":
            val = str(a.corrected_reference_date) if a.corrected_reference_date else None
        act.evidence.append(ExtractionEvidence(field_name=field_name, value_text=None if val is None else str(val),
                                               source_text=src, extraction_method="rules",
                                               confidence=a.confidence))
    session.add(act)
    session.flush()
    for fld, code, msg in a.review_reasons:
        # the same flag can fire more than once per award (e.g. two contractors without a location)
        add_review_item(session, award_action_id=act.id, block_hash=seg.block_hash, field_name=fld,
                        reason_code=code, reason=msg, severity="warning", confidence=a.confidence,
                        current_value=None if not hasattr(act, fld) else str(getattr(act, fld)))
    return act


def extract_article(session: Session, art: Article, stats: dict, ai_budget: list[int]) -> None:
    session.execute(delete(AwardAction).where(AwardAction.article_id == art.id))
    order = 0
    segs = session.scalars(select(Segment).where(Segment.article_id == art.id).order_by(Segment.block_order)).all()
    for seg in segs:
        if seg.segment_type == "note":
            continue
        awards, hit = cached_extract(session, seg)
        stats["cache_hits"] += int(hit)
        group_key = seg.block_hash[:16] if len(awards) > 1 else None
        for a in awards:
            if get_settings().ai_provider != "none" and a.confidence < get_settings().ai_confidence_threshold \
                    and ai_budget[0] > 0:
                from backend.services.ai_assist import assist_award
                if assist_award(session, seg, a):
                    stats["ai_assisted"] += 1
                ai_budget[0] -= 1
            act = persist_award(session, art, seg, a, order, group_key)
            if apply_corrections(session, act):
                stats["manual_applied"] += 1
            order += 1
            stats["awards"] += 1
    art.parse_status = "extracted"


def extract(session: Session, all_: bool = True, force: bool = False, article_ids: list[int] | None = None) -> dict:
    with tracked_run(session, "extract") as (run, stats):
        stats.update(articles=0, awards=0, cache_hits=0, ai_assisted=0, manual_applied=0, failed=0)
        ai_budget = [get_settings().ai_max_calls_per_run]
        q = select(Article).where(Article.parse_status.in_(
            ["segmented"] if not force else ["segmented", "extracted", "normalized", "validated", "published"]))
        if article_ids:
            q = q.where(Article.id.in_(article_ids))
        for art in session.scalars(q.order_by(Article.id)).all():
            try:
                extract_article(session, art, stats, ai_budget)
                stats["articles"] += 1
                session.commit()
            except Exception as e:
                session.rollback()
                log.exception("extract failed for article %s", art.id)
                art = session.get(Article, art.id)
                art.parse_status, art.parse_error = "failed", f"extract: {type(e).__name__}: {e}"
                stats["failed"] += 1
                session.commit()
        if stats["failed"]:
            run.status = "partial"
    return stats
