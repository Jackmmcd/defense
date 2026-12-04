"""Seed / sync reference dimensions (agencies, categories, tags) from config."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.classification.classifier import load_rules
from backend.models import Agency, Category, Tag
from backend.normalization.agencies import AgencyMatch, all_agencies


def sync_reference(session: Session) -> dict:
    created = {"agencies": 0, "categories": 0, "tags": 0}
    by_name = {a.canonical_name: a for a in session.scalars(select(Agency))}
    for a in all_agencies():
        if a["name"] not in by_name:
            ag = Agency(canonical_name=a["name"], abbreviation=a.get("abbreviation"), agency_type=a["type"])
            session.add(ag)
            by_name[a["name"]] = ag
            created["agencies"] += 1
    session.flush()
    for a in all_agencies():
        if a.get("parent") and a["parent"] in by_name:
            by_name[a["name"]].parent_agency_id = by_name[a["parent"]].id

    rules = load_rules()
    v = rules.taxonomy_version
    for c in rules.categories + [None]:
        name = c.name if c else rules.unclassified
        cat = session.scalar(select(Category).where(Category.name == name, Category.parent_category_id.is_(None),
                                                    Category.taxonomy_version == v))
        if cat is None:
            cat = Category(name=name, taxonomy_version=v, level="category")
            session.add(cat)
            session.flush()
            created["categories"] += 1
        for sub_name, _ in (c.subcategories if c else []):
            sub = session.scalar(select(Category).where(Category.name == sub_name, Category.parent_category_id == cat.id,
                                                        Category.taxonomy_version == v))
            if sub is None:
                session.add(Category(name=sub_name, parent_category_id=cat.id, taxonomy_version=v, level="subcategory"))
                created["categories"] += 1
    tag_names = {t.name for t in session.scalars(select(Tag))}
    for name, _ in rules.tags:
        if name not in tag_names:
            session.add(Tag(name=name, tag_type="technology"))
            created["tags"] += 1
    for c in rules.categories:
        if c.name not in tag_names:
            session.add(Tag(name=c.name, tag_type="secondary_category"))
            created["tags"] += 1
    session.flush()
    return created


def get_or_create_agency(session: Session, m: AgencyMatch) -> Agency:
    ag = session.scalar(select(Agency).where(Agency.canonical_name == m.canonical_name))
    if ag is None:
        ag = Agency(canonical_name=m.canonical_name, abbreviation=m.abbreviation, agency_type=m.agency_type)
        session.add(ag)
        session.flush()
    return ag
