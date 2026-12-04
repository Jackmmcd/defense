"""JOB F - VALIDATE: traceability, duplicates, collective-value inflation, consistency.

Severity:
  error   -> record withheld from publication until reviewed (untraceable facts)
  warning -> published but flagged as needs_review
  info    -> informational only
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Article, AwardAction, ManualCorrection, ReviewItem
from backend.parsers.text_utils import clean_ws
from backend.services.runs import tracked_run

LOW_CONFIDENCE = 0.6


def _add(session: Session, act: AwardAction, field: str, code: str, reason: str, severity: str = "warning",
         current=None, proposed=None, existing: set | None = None) -> bool:
    key = (act.id, field, code)
    if existing is not None and key in existing:
        return False
    # A reviewer already confirmed/corrected this field for this source block -> do not re-flag
    if session.scalar(select(ManualCorrection.id).where(ManualCorrection.block_hash == act.block_hash,
                                                        ManualCorrection.field_name.in_([field, f"{act.sub_order}:{field}"]),
                                                        ManualCorrection.active.is_(True)).limit(1)):
        return False
    session.add(ReviewItem(award_action_id=act.id, block_hash=act.block_hash, field_name=field, reason_code=code,
                           reason=reason, severity=severity, confidence=act.extraction_confidence,
                           current_value=None if current is None else str(current),
                           proposed_value=None if proposed is None else str(proposed)))
    if existing is not None:
        existing.add(key)
    return True


def _digits(s: str) -> str:
    return re.sub(r"[^0-9]", "", s)


def validate_action(session: Session, act: AwardAction, existing: set, stats: dict) -> None:
    text = clean_ws(act.raw_text)
    # 1. Financial values must be traceable to the source text
    if act.announced_value is not None and act.value_type != "sum_of_allocations":
        phrase = act.announced_value_text or ""
        if not phrase or phrase not in text:
            if _add(session, act, "announced_value", "value_not_traceable",
                    "Announced value phrase not found verbatim in source text.", "error", act.announced_value,
                    existing=existing):
                stats["errors"] += 1
    for am in act.amounts:
        if am.raw_phrase not in text:
            if _add(session, act, "amounts", "amount_not_traceable", f"Amount phrase {am.raw_phrase!r} not in source.",
                    "error", am.amount, existing=existing):
                stats["errors"] += 1
    # 2. Identifiers traceable (allow dash-less publication)
    digits_text = re.sub(r"[^A-Z0-9]", "", text.upper())
    for ident in act.identifiers:
        if ident.normalized_identifier not in digits_text:
            if _add(session, act, "contract_number", "identifier_not_traceable",
                    f"Identifier {ident.identifier} not found in source.", "error", ident.identifier, existing=existing):
                stats["errors"] += 1
    # 3. Company names traceable
    text_nostar = re.sub(r"\s*\*+\s*", " ", text).replace(" ,", ",")
    text_nostar = re.sub(r"\s+", " ", text_nostar)
    for ac in act.companies:
        if ac.published_name not in text and ac.published_name not in text_nostar:
            if _add(session, act, "company", "company_not_traceable",
                    f"Company '{ac.published_name}' not found verbatim in source.", "error", ac.published_name,
                    existing=existing):
                stats["errors"] += 1
    # 4. Collective awards must not inflate per-company values
    if act.is_collective and act.announced_value is not None:
        for ac in act.companies:
            if ac.allocation_amount is not None and Decimal(ac.allocation_amount) == Decimal(act.announced_value):
                _add(session, act, "allocation_amount", "collective_value_inflation",
                     "Collective value attributed in full to a single company.", "error", ac.allocation_amount,
                     existing=existing)
                stats["errors"] += 1
    if act.is_collective and act.value_type not in ("collective_ceiling", "collective_announced", "per_contractor_each"):
        _add(session, act, "value_type", "collective_value_type",
             f"Multi-company award with value_type={act.value_type}.", "warning", act.value_type, existing=existing)
    # 5. Missing / low confidence
    if act.action_type != "correction":
        if not act.companies:
            _add(session, act, "company", "missing_company", "No contractor could be identified.", "warning",
                 existing=existing)
        if act.extraction_confidence is not None and float(act.extraction_confidence) < LOW_CONFIDENCE:
            _add(session, act, "record", "low_confidence",
                 f"Extraction confidence {act.extraction_confidence} below {LOW_CONFIDENCE}.", "warning",
                 existing=existing)
        if act.action_type in ("modification", "option_exercise") and not act.parent_contract_number:
            _add(session, act, "parent_contract_number", "modification_without_parent",
                 "Modification/option without an identifiable parent contract.", "warning", existing=existing)
        if act.bid_count is not None and act.bid_count > 100:
            _add(session, act, "bid_count", "implausible_bid_count",
                 f"Published bid count {act.bid_count} looks like a placeholder; kept as published.", "warning",
                 act.bid_count, existing=existing)
        if act.completion_date and act.announcement_date and act.completion_date < act.announcement_date:
            _add(session, act, "completion_date", "completion_before_announcement",
                 "Completion date precedes announcement date.", "warning", act.completion_date, existing=existing)
    if act.action_type != "correction" and act.category is not None and act.category.name.startswith("Other"):
        _add(session, act, "category", "unclassified", "No classification rule matched with sufficient evidence.",
             "info", existing=existing)
    if act.original_agency_heading is None:
        _add(session, act, "agency", "missing_agency_heading", "Award appears before any agency heading.", "warning",
             existing=existing)


RESTATEMENT_WINDOW_DAYS = 730
SHARED_CEILING_TYPES = ("collective_ceiling", "collective_announced", "per_contractor_each")
DESCRIPTION_SIMILARITY_MIN = 0.6


def _description_similarity(a: str | None, b: str | None) -> float:
    from difflib import SequenceMatcher
    a = re.sub(r"\W+", " ", (a or "").lower())[:300]
    b = re.sub(r"\W+", " ", (b or "").lower())[:300]
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def restatement_links(acts: list[AwardAction]) -> dict[int, tuple[int, str]]:
    """Evidence-based detection of values that repeat an earlier announcement. Returns {id: (earlier_id, why)}.

    A record restates an earlier one only when
      1. it carries a contract number already announced with the same value and currency, and it is
         not a numbered modification/option (those add value) - any time gap; or
      2. both are SHARED multi-award ceilings from the same issuing office (DoDAAC) with the same value,
         within 2 years, with similar descriptions (a vehicle re-announced as new awardees join).
    A single-vendor "maximum" is that vendor's own contract and is never linked on value alone
    (audit 2026-11-19: 510 such links were wrong and excluded $139.4B of genuine awards)."""
    order = sorted(acts, key=lambda x: (x.announcement_date or date.min, x.id))
    first_by_piid: dict[tuple, AwardAction] = {}
    shared: dict[tuple, list[AwardAction]] = defaultdict(list)
    links: dict[int, tuple[int, str]] = {}
    for a in order:
        if a.announced_value is None or a.action_type == "correction":
            continue
        piids = sorted({i.normalized_identifier for i in a.identifiers if i.identifier_type == "piid"})
        numbered = a.action_type in ("modification", "option_exercise") and bool(a.modification_number)
        if not numbered:
            for p in piids:
                earlier = first_by_piid.get((p, a.announced_value, a.currency))
                if earlier is not None and earlier.id != a.id and earlier.article_id != a.article_id:
                    links[a.id] = (earlier.id, f"contract {p} was already announced with the same value "
                                               f"on {earlier.announcement_date}")
                    break
        if a.id not in links and a.value_type in SHARED_CEILING_TYPES and not numbered:
            offices = {p[:6] for p in piids}
            if len(offices) == 1:
                key = (offices.pop(), a.announced_value, a.currency)
                for earlier in reversed(shared[key]):
                    if a.announcement_date and earlier.announcement_date and \
                            (a.announcement_date - earlier.announcement_date).days <= RESTATEMENT_WINDOW_DAYS and \
                            _description_similarity(a.description, earlier.description) >= DESCRIPTION_SIMILARITY_MIN:
                        links[a.id] = (earlier.id, f"shared ceiling re-announced: same issuing office {key[0]}, value "
                                                   f"and description as award #{earlier.id} ({earlier.announcement_date})")
                        break
                shared[key].append(a)
        for p in piids:
            first_by_piid.setdefault((p, a.announced_value, a.currency), a)
    return links


def link_restated_ceilings(session: Session, acts: list[AwardAction], existing: set) -> int:
    """Apply restatement_links(): a linked record keeps its published value (announced_value) but is
    excluded from totals (counted_value). Review items from earlier rule versions that no longer
    apply are dismissed with a note, never deleted."""
    links = restatement_links(acts)
    for a in acts:
        a.restates_award_action_id = links[a.id][0] if a.id in links else None
    session.flush()
    for a in acts:
        if a.id in links:
            _add(session, a, "announced_value", "restated_ceiling",
                 f"{links[a.id][1]}; value not added to totals again. Clear if this is a different contract.",
                 "info", a.announced_value, existing=existing)
    stale = session.scalars(select(ReviewItem).where(ReviewItem.reason_code == "restated_ceiling",
                                                     ReviewItem.resolution_status == "open")).all()
    for item in stale:
        if item.award_action_id not in links:
            item.resolution_status = "dismissed"
            item.resolution_note = "Restatement rule revised (evidence-based, audit 2026-11-19); no longer linked."
    return len(links)


def validate(session: Session, article_ids: list[int] | None = None) -> dict:
    with tracked_run(session, "validate") as (run, stats):
        stats.update(awards=0, errors=0, needs_review=0, duplicate_articles=0, duplicate_actions=0)
        existing = set(session.execute(select(ReviewItem.award_action_id, ReviewItem.field_name, ReviewItem.reason_code)).all())
        q = select(AwardAction)
        if article_ids:
            q = q.where(AwardAction.article_id.in_(article_ids))
        acts = session.scalars(q.order_by(AwardAction.id)).all()
        for act in acts:
            validate_action(session, act, existing, stats)
            stats["awards"] += 1
        session.flush()

        # Cross-record: same contract number + date + amount in different articles (republished?)
        groups: dict[tuple, list[AwardAction]] = defaultdict(list)
        for act in acts:
            for i in act.identifiers:
                if i.identifier_type == "piid" and act.announced_value is not None:
                    groups[(i.normalized_identifier, act.announcement_date, act.announced_value)].append(act)
        for key, lst in groups.items():
            arts = {a.article_id for a in lst}
            if len(arts) > 1:
                for a in lst:
                    if _add(session, a, "record", "possible_duplicate_action",
                            f"Same contract {key[0]}, date and amount appear in {len(arts)} articles.", "warning",
                            existing=existing):
                        stats["duplicate_actions"] += 1
        stats["restated_ceilings"] = link_restated_ceilings(session, acts, existing)
        stats["duplicate_articles"] = session.scalar(
            select(func.count()).select_from(Article).where(Article.duplicate_of_article_id.is_not(None))) or 0

        # Review status roll-up
        open_items = defaultdict(set)
        for aid, sev in session.execute(select(ReviewItem.award_action_id, ReviewItem.severity)
                                        .where(ReviewItem.resolution_status.in_(["open", "unresolved"]))):
            open_items[aid].add(sev)
        for act in acts:
            if act.review_status in ("reviewed", "superseded"):
                continue
            sev = open_items.get(act.id, set())
            act.review_status = "needs_review" if ({"error", "warning"} & sev) else "ok"
            stats["needs_review"] += int(act.review_status == "needs_review")
        for art in session.scalars(select(Article).where(Article.parse_status == "normalized")):
            art.parse_status = "validated"
        session.commit()
    return stats
