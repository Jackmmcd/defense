"""JOB E - NORMALIZE: companies, agencies, contract identifiers, classification, corrections."""
from __future__ import annotations

import logging
import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.classification.classifier import classify, load_rules
from backend.models import (
    Article, AwardAction, AwardCompany, AwardTag, Category, Company, CompanyAlias, Contract,
    ContractIdentifier, ManualCorrection, ReviewItem, Tag,
)
from backend.normalization.agencies import normalize_agency
from backend.normalization.companies import compatible_suffix, normalize_company_name, similarity
from backend.parsers.extract import PIID_RE, load_programs, normalize_contract_number
from backend.parsers.text_utils import split_sentences
from backend.services.reference import get_or_create_agency, sync_reference
from backend.services.runs import add_review_item, now, tracked_run

log = logging.getLogger("normalize")


# ---------------------------------------------------------------------------
# companies
# ---------------------------------------------------------------------------
def resolve_company(session: Session, published: str, city: str | None, state: str | None, country: str | None,
                    seen_date=None) -> tuple[Company, str, float, list[str]]:
    """Return (company, method, confidence, suggestions). Alias table is the cache."""
    n = normalize_company_name(published)
    alias = session.scalar(select(CompanyAlias).where(CompanyAlias.alias == n.display))
    if alias is not None:
        method = "manual" if alias.manually_verified else f"alias:{alias.normalization_method}"
        return alias.company, method, float(alias.confidence), []

    method, conf = "new_entity", 1.0
    company = session.scalar(select(Company).where(Company.normalized_name == n.normalized))
    if company is not None:
        method, conf = "exact_normalized", 1.0
    else:
        candidates = session.scalars(select(Company).where(Company.match_key == n.match_key)).all()
        compatible = [c for c in candidates if compatible_suffix(c.suffix_class, n.suffix_class)
                      and c.is_joint_venture == n.is_joint_venture]
        if len(compatible) == 1:
            company, method, conf = compatible[0], "suffix_equivalent", 0.9
    suggestions: list[str] = []
    if company is None:
        company = Company(canonical_name=n.display, normalized_name=n.normalized, match_key=n.match_key,
                          suffix_class=n.suffix_class, city=city, state=state, country=country,
                          is_joint_venture=n.is_joint_venture, first_seen_date=seen_date)
        session.add(company)
        session.flush()
        # Near-duplicate suggestions (never auto-merged)
        first = n.match_key.split(" ")[0] if n.match_key else ""
        if first:
            for other in session.scalars(select(Company).where(Company.match_key.like(f"{first}%"),
                                                               Company.id != company.id).limit(200)):
                sim = similarity(other.match_key, n.match_key)
                if sim >= 0.9:
                    suggestions.append(f"{other.canonical_name} (#{other.id}, similarity {sim:.2f})")
    elif seen_date and (company.first_seen_date is None or seen_date < company.first_seen_date):
        company.first_seen_date = seen_date
    session.add(CompanyAlias(company_id=company.id, alias=n.display, normalized_alias=n.normalized,
                             normalization_method=method, confidence=conf, manually_verified=False))
    session.flush()
    return company, method, conf, suggestions


# ---------------------------------------------------------------------------
# contracts
# ---------------------------------------------------------------------------
# "Lockheed Martin Corp., Lockheed Martin Aeronautics Co." -> parent "Lockheed Martin Corp."
_DIVISION_RE = re.compile(
    r"^(?P<parent>.+?\b(?:Corp\.|Corporation|Co\.|Company|Inc\.|Incorporated|LLC|L\.L\.C\.|Ltd\.|PLC|plc))\s*,\s+"
    r"(?P<division>.{3,})$")
_NOT_DIVISION_RE = re.compile(r"^(?:doing business as|d/?b/?a\b|dba\b|formerly\b|Inc\b|LLC\b|Ltd\b|L\.?P\.?\b|Co\b|Corp\b|"
                              r"a\s|an\s)", re.I)


def link_published_parent(session: Session, company: Company, published_name: str) -> None:
    """Divisions published as 'Parent, Division' keep their own entity but are linked to the parent.
    The published name itself is the evidence; ownership is never inferred from similarity."""
    if company.parent_method in ("published", "manual"):
        return
    m = _DIVISION_RE.match(published_name.strip())
    if not m or _NOT_DIVISION_RE.match(m.group("division")):
        return
    parent, _, _, _ = resolve_company(session, m.group("parent"), None, None, None)
    if parent.id != company.id and parent.parent_company_id != company.id:
        company.parent_company_id = parent.id
        company.parent_evidence = f"Published as '{published_name}'"
        company.parent_method = "published"


# "Anduril Federal, a Division of Anduril Industries Inc." -> parent "Anduril Industries Inc."
# Only an explicit "division/subsidiary of X" statement links; vaguer forms such as
# "a Lockheed Martin Co." stay as text.
_AFFILIATION_PARENT_RE = re.compile(
    r"^an?\s+(?:wholly[- ]owned\s+)?(?:division|subsidiary|business\s+unit|operating\s+unit)\s+of\s+(?:the\s+)?"
    r"(?P<parent>.{3,}?)\s*$", re.I)


def link_affiliation_parent(session: Session, company: Company, published_name: str,
                            affiliation: str | None) -> None:
    if company.parent_method in ("published", "manual") or not affiliation:
        return
    m = _AFFILIATION_PARENT_RE.match(affiliation.strip())
    if not m:
        return
    parent, _, _, _ = resolve_company(session, m.group("parent"), None, None, None)
    if parent.id != company.id and parent.parent_company_id != company.id:
        company.parent_company_id = parent.id
        company.parent_evidence = f"Published as '{published_name}, {affiliation.strip()}'"
        company.parent_method = "published"


def link_name_families(session: Session) -> int:
    """Recompute automatic name-family links (see backend/normalization/families.py), then flatten
    every link so each company's parent is a root. Published and manual links are kept as they are."""
    from collections import defaultdict

    from sqlalchemy import func, text

    from backend.normalization.families import CompanyKey, family_links, load_config

    companies = session.scalars(select(Company)).all()
    by_id = {c.id: c for c in companies}
    for c in companies:
        if c.parent_method == "name_family":
            c.parent_company_id, c.parent_evidence, c.parent_method = None, None, None
    counts = dict(session.execute(select(AwardCompany.company_id, func.count()).group_by(AwardCompany.company_id)).all())
    alias_keys: dict[int, set[str]] = defaultdict(set)
    for cid, alias in session.execute(select(CompanyAlias.company_id, CompanyAlias.alias)):
        alias_keys[cid].add(normalize_company_name(alias).match_key)
    # Whole place values seen at least twice: one-off values are usually parser spill-over
    # ("a General Dynamics Information Technology company in Falls Church").
    places: set[str] = set()
    for (v,) in session.execute(text(
            "SELECT p FROM (SELECT upper(city) AS p FROM award_companies UNION ALL "
            "SELECT upper(state) FROM award_companies UNION ALL SELECT upper(country) FROM award_companies) t "
            "WHERE p IS NOT NULL GROUP BY p HAVING count(*) >= 2")):
        places.add(" ".join(v.replace(".", " ").split()))
    generic, always = load_config()
    keys = [CompanyKey(c.id, c.match_key, bool(c.is_joint_venture), counts.get(c.id, 0)) for c in companies]
    linked = 0
    for child_id, (head_id, key) in family_links(keys, alias_keys, places, generic, always).items():
        child = by_id[child_id]
        if child.parent_method in ("published", "manual"):
            continue
        child.parent_company_id, child.parent_method = head_id, "name_family"
        child.parent_evidence = f"Name family: shares the name '{key.title()}' with {by_id[head_id].canonical_name}"
        linked += 1
    flatten_parents(by_id)
    session.flush()
    return linked


def flatten_parents(by_id: dict[int, Company]) -> None:
    """Point every company at its root so rollups (one level deep) count everything. A cycle can only
    come from mixing link kinds; it is broken by dropping the automatic link."""
    for c in by_id.values():
        seen = {c.id}
        root = c.parent_company_id
        while root is not None and by_id.get(root) is not None and by_id[root].parent_company_id is not None:
            if root in seen:
                break
            seen.add(root)
            root = by_id[root].parent_company_id
        if root is not None and root in seen:  # cycle
            for cid in seen:
                if by_id[cid].parent_method == "name_family":
                    by_id[cid].parent_company_id = by_id[cid].parent_evidence = by_id[cid].parent_method = None
            continue
        if root != c.parent_company_id:
            c.parent_company_id = root


def get_or_create_contract(session: Session, identifier: str, description: str | None, seen) -> Contract | None:
    m = PIID_RE.search(identifier.upper())
    if not m:
        return None
    base = f"{m.group(1)}-{m.group(2)}-{m.group(3)}-{m.group(4)}"
    norm = normalize_contract_number(base)
    c = session.scalar(select(Contract).where(Contract.normalized_primary_contract_number == norm))
    if c is None:
        c = Contract(normalized_primary_contract_number=norm, display_number=base, contract_description=description,
                     contract_family=m.group(1), fiscal_year_code=m.group(2), instrument_type_code=m.group(3),
                     first_observed_date=seen, last_observed_date=seen)
        session.add(c)
        session.flush()
    else:
        if seen and (c.first_observed_date is None or seen < c.first_observed_date):
            c.first_observed_date = seen
        if seen and (c.last_observed_date is None or seen > c.last_observed_date):
            c.last_observed_date = seen
        if not c.contract_description and description:
            c.contract_description = description
    return c


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------
def _category(session: Session, name: str, version: str, parent_id: int | None = None) -> Category | None:
    q = select(Category).where(Category.name == name, Category.taxonomy_version == version)
    q = q.where(Category.parent_category_id == parent_id) if parent_id else q.where(Category.parent_category_id.is_(None))
    return session.scalar(q)


def classify_action(session: Session, act: AwardAction) -> None:
    rules = load_rules()
    platform = None
    if act.program_name:
        platform = next((p for n, p, _ in load_programs() if n == act.program_name), None)
    first = split_sentences(act.raw_text)[0] if act.raw_text else ""
    # remove contractor names/locations from the context so names do not drive classification
    for c in act.companies:
        first = first.replace(c.published_name, " ")
    c = classify(act.description, act.program_name, platform, first, rules)

    manual = session.scalar(select(ManualCorrection).where(
        ManualCorrection.block_hash == act.block_hash, ManualCorrection.field_name == "category",
        ManualCorrection.active.is_(True), ManualCorrection.correction_type == "correct")
        .order_by(ManualCorrection.created_at.desc()))
    method, conf, cat_name, sub_name = c.method, c.confidence, c.category, c.subcategory
    if manual is not None:
        v = manual.corrected_value or {}
        cat_name = v.get("category", cat_name) if isinstance(v, dict) else str(v)
        sub_name = v.get("subcategory") if isinstance(v, dict) else None
        method, conf = "manual", 1.0
    cat = _category(session, cat_name, rules.taxonomy_version)
    sub = _category(session, sub_name, rules.taxonomy_version, cat.id) if (sub_name and cat) else None
    act.category_id = cat.id if cat else None
    act.subcategory_id = sub.id if sub else None
    act.classification_method = method
    act.classification_confidence = conf
    act.classification_evidence = c.evidence or None
    act.taxonomy_version = rules.taxonomy_version
    session.execute(delete(AwardTag).where(AwardTag.award_action_id == act.id))
    tag_rows = {t.name: t for t in session.scalars(select(Tag))}
    added = set()
    for name, ev in c.tags:
        if name in tag_rows and name not in added:
            session.add(AwardTag(award_action_id=act.id, tag_id=tag_rows[name].id, method="rules", confidence=0.8, evidence=ev))
            added.add(name)
    for name in c.secondary_categories:
        if name in tag_rows and name not in added and name != cat_name:
            session.add(AwardTag(award_action_id=act.id, tag_id=tag_rows[name].id, method="rules:secondary",
                                 confidence=0.6, evidence=f"score {c.scores.get(name)}"))
            added.add(name)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def normalize_action(session: Session, act: AwardAction, stats: dict) -> None:
    # agency
    m = normalize_agency(act.original_agency_heading)
    if m:
        ag = get_or_create_agency(session, m)
        act.agency_id = ag.id
        if not m.recognized:
            stats["unrecognized_agencies"] += 1
            add_review_item(session, award_action_id=act.id, block_hash=act.block_hash, field_name="agency",
                            current_value=act.original_agency_heading, reason_code="unrecognized_agency",
                            reason=f"Heading '{act.original_agency_heading}' is not in config/agencies.yaml.",
                            severity="warning")
    else:
        act.agency_id = None

    # companies
    piid_company: dict[str, int] = {}
    for ac in act.companies:
        company, method, conf, sugg = resolve_company(session, ac.published_name, ac.city, ac.state, ac.country,
                                                      act.announcement_date)
        ac.company_id, ac.match_method, ac.match_confidence = company.id, method, conf
        link_published_parent(session, company, ac.published_name)
        link_affiliation_parent(session, company, ac.published_name, ac.affiliation_text)
        if ac.company_contract_number:
            piid_company[normalize_contract_number(ac.company_contract_number)] = company.id
        stats["company_links"] += 1
        if sugg:
            # One item per new company; all near matches listed together (first = best match).
            add_review_item(session, award_action_id=act.id, block_hash=act.block_hash, field_name="company",
                            current_value=ac.published_name, proposed_value="; ".join(sugg),
                            reason_code=f"possible_duplicate_company:{company.id}",
                            reason="New company name closely resembles an existing company; merge only if "
                                   "they are the same legal entity.", severity="info", confidence=0.5)

    # contracts
    primary_contract = None
    for ident in act.identifiers:
        if ident.identifier_type in ("piid", "order"):
            c = get_or_create_contract(session, ident.identifier, act.description if ident.identifier_type == "piid" else None,
                                       act.announcement_date)
            ident.contract_id = c.id if c else None
            if c is not None and ident.identifier_type == "piid":
                ident.company_id = piid_company.get(ident.normalized_identifier) or (
                    act.companies[0].company_id if len(act.companies) == 1 else None)
    if act.parent_contract_number:
        primary_contract = get_or_create_contract(session, act.parent_contract_number, None, act.announcement_date)
    else:
        piids = [i for i in act.identifiers if i.identifier_type == "piid" and i.contract_id]
        if len(piids) == 1:
            primary_contract = session.get(Contract, piids[0].contract_id)
    act.contract_id = primary_contract.id if primary_contract else None

    classify_action(session, act)
    act.normalized_at = now()


def link_corrections(session: Session) -> int:
    """Link correction notices to the original action when contract numbers + referenced date agree."""
    linked = 0
    corrections = session.scalars(select(AwardAction).where(AwardAction.action_type == "correction")).all()
    for corr in corrections:
        ids = {i.normalized_identifier for i in corr.identifiers if i.identifier_type in ("piid", "order")}
        ref_date = None
        ev = next((e for e in corr.evidence if e.field_name == "corrected_reference" and e.value_text), None)
        if ev:
            from datetime import date as _d
            ref_date = _d.fromisoformat(ev.value_text)
        if not ids:
            continue
        q = select(AwardAction).join(ContractIdentifier).where(
            ContractIdentifier.normalized_identifier.in_(ids), AwardAction.id != corr.id,
            AwardAction.action_type != "correction")
        if ref_date:
            q = q.where(AwardAction.announcement_date == ref_date)
        cands = session.scalars(q).unique().all()
        if len(cands) == 1:
            corr.corrects_award_action_id = cands[0].id
            linked += 1
            # The original is NOT overwritten; flag it for review under the correction policy.
            existing = session.scalar(select(ReviewItem).where(ReviewItem.award_action_id == cands[0].id,
                                                               ReviewItem.reason_code == "corrected_by_later_notice"))
            if existing is None:
                session.add(ReviewItem(
                    award_action_id=cands[0].id, block_hash=cands[0].block_hash, field_name="announced_value",
                    current_value=str(cands[0].announced_value), reason_code="corrected_by_later_notice",
                    proposed_value=corr.raw_text[:500],
                    reason=f"A correction published {corr.announcement_date} references this award. Original "
                           f"values are kept; apply the correction via review if appropriate.", severity="warning"))
        else:
            corr.corrects_award_action_id = None
    return linked


def normalize(session: Session, all_: bool = True, force: bool = False, article_ids: list[int] | None = None) -> dict:
    with tracked_run(session, "normalize") as (run, stats):
        stats.update(awards=0, company_links=0, unrecognized_agencies=0, corrections_linked=0)
        sync_reference(session)
        session.commit()
        q = select(AwardAction)
        if article_ids:
            q = q.where(AwardAction.article_id.in_(article_ids))
        if not force:
            q = q.where(AwardAction.normalized_at.is_(None))
        ids = session.scalars(q.with_only_columns(AwardAction.id).order_by(AwardAction.id)).all()
        for i, aid in enumerate(ids):
            act = session.get(AwardAction, aid)
            normalize_action(session, act, stats)
            stats["awards"] += 1
            if i % 200 == 0:
                session.commit()
        session.commit()
        stats["corrections_linked"] = link_corrections(session)
        stats["name_family_links"] = link_name_families(session)
        art_ids = {a for (a,) in session.execute(select(AwardAction.article_id).distinct())}
        for art in session.scalars(select(Article).where(Article.id.in_(art_ids), Article.parse_status == "extracted")):
            art.parse_status = "normalized"
        session.commit()
    return stats


__all__ = ["normalize", "resolve_company", "link_corrections"]
