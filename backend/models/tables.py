"""Relational data model.

Design principles
-----------------
* Source layer (archive_pages, articles, article_urls, segments) preserves what
  was published. It is never rewritten by normalization.
* Interpretation layer (award_actions and children) is derived from the source
  layer by a versioned parser and can be rebuilt from stored HTML at any time.
* Human decisions (manual_corrections, verified company_aliases, audit_log) are
  keyed to source content hashes / published names so they survive re-parsing.
* Money is stored as NUMERIC, never float.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

MONEY = Numeric(20, 2)


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Source layer
# ---------------------------------------------------------------------------
class ArchivePage(Base):
    __tablename__ = "archive_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # pending | fetched | empty | failed | blocked
    crawl_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    http_status: Mapped[Optional[int]] = mapped_column(Integer)
    discovered_article_count: Mapped[Optional[int]] = mapped_column(Integer)
    earliest_date: Mapped[Optional[date]] = mapped_column(Date)
    latest_date: Mapped[Optional[date]] = mapped_column(Date)
    raw_html_path: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    needs_investigation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # live | wayback | imported_file | synthetic_fixture
    retrieved_via: Mapped[Optional[str]] = mapped_column(String(20))
    mirror_url: Mapped[Optional[str]] = mapped_column(Text)
    snapshot_timestamp: Mapped[Optional[str]] = mapped_column(String(14))
    error_message: Mapped[Optional[str]] = mapped_column(Text)


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_article_id: Mapped[Optional[int]] = mapped_column(BigInteger, unique=True)
    canonical_url: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text)
    announcement_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    raw_html_path: Mapped[Optional[str]] = mapped_column(Text)
    raw_text: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    body_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    http_status: Mapped[Optional[int]] = mapped_column(Integer)
    fetch_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    parser_version: Mapped[Optional[str]] = mapped_column(String(20))
    # discovered | fetched | failed | blocked | not_found
    crawl_status: Mapped[str] = mapped_column(String(20), default="discovered", nullable=False, index=True)
    # pending | segmented | extracted | normalized | validated | published | failed | not_contract
    parse_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    parse_error: Mapped[Optional[str]] = mapped_column(Text)
    duplicate_of_article_id: Mapped[Optional[int]] = mapped_column(ForeignKey("articles.id"))
    # live | imported_file | synthetic_fixture
    source_kind: Mapped[str] = mapped_column(String(30), default="live", nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # live | wayback | imported_file | synthetic_fixture
    retrieved_via: Mapped[Optional[str]] = mapped_column(String(20))
    mirror_url: Mapped[Optional[str]] = mapped_column(Text)
    snapshot_timestamp: Mapped[Optional[str]] = mapped_column(String(14))

    urls: Mapped[list["ArticleUrl"]] = relationship(back_populates="article", cascade="all, delete-orphan")
    segments: Mapped[list["Segment"]] = relationship(back_populates="article", cascade="all, delete-orphan")


class ArticleUrl(Base):
    __tablename__ = "article_urls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    discovered_url: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    source_page_number: Mapped[Optional[int]] = mapped_column(Integer)
    listed_title: Mapped[Optional[str]] = mapped_column(Text)
    listed_date: Mapped[Optional[date]] = mapped_column(Date)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    article: Mapped[Article] = relationship(back_populates="urls")


class Segment(Base):
    """A candidate award block: one or more adjacent source paragraphs."""

    __tablename__ = "segments"
    __table_args__ = (UniqueConstraint("article_id", "block_order", name="uq_segment_article_order"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    block_order: Mapped[int] = mapped_column(Integer, nullable=False)
    original_agency_heading: Mapped[Optional[str]] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    paragraph_start: Mapped[int] = mapped_column(Integer)
    paragraph_end: Mapped[int] = mapped_column(Integer)
    paragraph_count: Mapped[int] = mapped_column(Integer)
    block_hash: Mapped[str] = mapped_column(String(64), index=True)
    # award | correction | note
    segment_type: Mapped[str] = mapped_column(String(20), default="award")
    confidence: Mapped[float] = mapped_column(Numeric(4, 3))
    segmentation_notes: Mapped[Optional[str]] = mapped_column(Text)
    parser_version: Mapped[str] = mapped_column(String(20))

    article: Mapped[Article] = relationship(back_populates="segments")


# ---------------------------------------------------------------------------
# Reference dimensions
# ---------------------------------------------------------------------------
class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    abbreviation: Mapped[Optional[str]] = mapped_column(String(30))
    # military_department | defense_agency | combatant_command | field_activity | unrecognized
    agency_type: Mapped[str] = mapped_column(String(40), default="unrecognized")
    parent_agency_id: Mapped[Optional[int]] = mapped_column(ForeignKey("agencies.id"))


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("name", "parent_category_id", "taxonomy_version", name="uq_category_name_parent_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    taxonomy_version: Mapped[str] = mapped_column(String(20), nullable=False)
    # category | subcategory
    level: Mapped[str] = mapped_column(String(20), default="category")


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # technology | secondary_category | flag
    tag_type: Mapped[str] = mapped_column(String(30), default="technology")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    match_key: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    suffix_class: Mapped[Optional[str]] = mapped_column(String(20))
    city: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[Optional[str]] = mapped_column(Text)
    country: Mapped[Optional[str]] = mapped_column(Text)
    is_joint_venture: Mapped[bool] = mapped_column(Boolean, default=False)
    # Grouping for readability. Always one level deep (the parent is a root). parent_method says how
    # the link was made: 'published' ("Parent, Division" in the announcement), 'name_family' (shared
    # distinctive leading name, automatic), or 'manual' (reviewer; NULL parent = keep standalone).
    parent_company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id"))
    parent_evidence: Mapped[Optional[str]] = mapped_column(Text)
    parent_method: Mapped[Optional[str]] = mapped_column(String(20))
    first_seen_date: Mapped[Optional[date]] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    aliases: Mapped[list["CompanyAlias"]] = relationship(back_populates="company")


class CompanyAlias(Base):
    """Published-name -> company mapping. Acts as the company normalization cache."""

    __tablename__ = "company_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    alias: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    normalized_alias: Mapped[str] = mapped_column(Text, index=True)
    # exact_normalized | suffix_equivalent | new_entity | manual
    normalization_method: Mapped[str] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Numeric(4, 3))
    manually_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    company: Mapped[Company] = relationship(back_populates="aliases")


class Contract(Base):
    """An underlying contract, only created when a PIID provides reliable evidence."""

    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    normalized_primary_contract_number: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    display_number: Mapped[str] = mapped_column(Text)
    contract_description: Mapped[Optional[str]] = mapped_column(Text)
    # DoDAAC of the issuing office (first six characters of a PIID).
    contract_family: Mapped[Optional[str]] = mapped_column(String(10), index=True)
    fiscal_year_code: Mapped[Optional[str]] = mapped_column(String(2))
    instrument_type_code: Mapped[Optional[str]] = mapped_column(String(1))
    first_observed_date: Mapped[Optional[date]] = mapped_column(Date)
    last_observed_date: Mapped[Optional[date]] = mapped_column(Date)


# ---------------------------------------------------------------------------
# Interpretation layer
# ---------------------------------------------------------------------------
class AwardAction(Base):
    __tablename__ = "award_actions"
    __table_args__ = (
        UniqueConstraint("article_id", "action_order", name="uq_award_article_order"),
        Index("ix_award_search", "search_vector", postgresql_using="gin"),
        Index("ix_award_date_agency", "announcement_date", "agency_id"),
        Index("ix_award_category_date", "category_id", "announcement_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    segment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("segments.id", ondelete="SET NULL"))
    action_order: Mapped[int] = mapped_column(Integer, nullable=False)
    sub_order: Mapped[int] = mapped_column(Integer, default=0)
    group_key: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    announcement_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    agency_id: Mapped[Optional[int]] = mapped_column(ForeignKey("agencies.id"), index=True)
    original_agency_heading: Mapped[Optional[str]] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    block_hash: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    program_name: Mapped[Optional[str]] = mapped_column(Text, index=True)

    # Financial (semantic types are explicit; see award_amounts for every amount)
    announced_value: Mapped[Optional[Decimal]] = mapped_column(MONEY, index=True)
    # single_award | collective_ceiling | collective_announced | per_contractor_each |
    # modification_amount | option_amount | order_amount | estimated | maximum | unknown
    value_type: Mapped[Optional[str]] = mapped_column(String(40), index=True)
    announced_value_text: Mapped[Optional[str]] = mapped_column(Text)
    obligated_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    ceiling_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    cumulative_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    total_with_options_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    is_value_shared: Mapped[bool] = mapped_column(Boolean, default=False)

    contract_type: Mapped[Optional[str]] = mapped_column(Text, index=True)
    # new_award | modification | option_exercise | task_order | delivery_order | correction | other
    action_type: Mapped[Optional[str]] = mapped_column(String(30), index=True)
    is_modification: Mapped[bool] = mapped_column(Boolean, default=False)
    is_option_exercise: Mapped[bool] = mapped_column(Boolean, default=False)
    is_order: Mapped[bool] = mapped_column(Boolean, default=False)
    is_idiq: Mapped[bool] = mapped_column(Boolean, default=False)
    is_multiple_award: Mapped[bool] = mapped_column(Boolean, default=False)
    is_collective: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_correction: Mapped[bool] = mapped_column(Boolean, default=False)
    company_count: Mapped[int] = mapped_column(Integer, default=0)
    parent_contract_number: Mapped[Optional[str]] = mapped_column(Text)
    modification_number: Mapped[Optional[str]] = mapped_column(Text)

    completion_date: Mapped[Optional[date]] = mapped_column(Date)
    completion_date_precision: Mapped[Optional[str]] = mapped_column(String(10))
    completion_text: Mapped[Optional[str]] = mapped_column(Text)
    bid_count: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    bid_text: Mapped[Optional[str]] = mapped_column(Text)
    is_sole_source: Mapped[Optional[bool]] = mapped_column(Boolean)
    contracting_office: Mapped[Optional[str]] = mapped_column(Text)
    contracting_office_location: Mapped[Optional[str]] = mapped_column(Text)
    funding_fiscal_years: Mapped[Optional[str]] = mapped_column(Text)
    funding_text: Mapped[Optional[str]] = mapped_column(Text)

    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"), index=True)
    subcategory_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    classification_method: Mapped[Optional[str]] = mapped_column(String(40))
    classification_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    classification_evidence: Mapped[Optional[str]] = mapped_column(Text)
    taxonomy_version: Mapped[Optional[str]] = mapped_column(String(20))

    # rules | rules+cache | ai | manual
    extraction_method: Mapped[str] = mapped_column(String(30), default="rules")
    extraction_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    missing_fields: Mapped[Optional[list[str]]] = mapped_column(JSONB)
    ambiguous_fields: Mapped[Optional[list[str]]] = mapped_column(JSONB)
    # ok | needs_review | reviewed | superseded
    review_status: Mapped[str] = mapped_column(String(20), default="ok", index=True)
    corrects_award_action_id: Mapped[Optional[int]] = mapped_column(ForeignKey("award_actions.id", ondelete="SET NULL"))
    # Probable restatement of a ceiling already announced (same value, same issuing office,
    # within 2 years). Kept and visible, but its value is not added to totals again.
    restates_award_action_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("award_actions.id", ondelete="SET NULL"), index=True)
    # The value every aggregate sums: announced value in USD, excluding restated ceilings.
    counted_value: Mapped[Optional[Decimal]] = mapped_column(
        MONEY, Computed("CASE WHEN restates_award_action_id IS NULL AND currency = 'USD' "
                        "THEN announced_value END", persisted=True))
    corrected_reference_text: Mapped[Optional[str]] = mapped_column(Text)
    contract_id: Mapped[Optional[int]] = mapped_column(ForeignKey("contracts.id", ondelete="SET NULL"), index=True)

    parser_version: Mapped[str] = mapped_column(String(20))
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    normalized_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(raw_text,'') || ' ' || coalesce(program_name,''))",
            persisted=True,
        ),
    )

    article: Mapped[Article] = relationship()
    agency: Mapped[Optional[Agency]] = relationship()
    category: Mapped[Optional[Category]] = relationship(foreign_keys=[category_id])
    subcategory: Mapped[Optional[Category]] = relationship(foreign_keys=[subcategory_id])
    contract: Mapped[Optional[Contract]] = relationship()
    companies: Mapped[list["AwardCompany"]] = relationship(
        back_populates="award_action", cascade="all, delete-orphan", order_by="AwardCompany.company_order"
    )
    amounts: Mapped[list["AwardAmount"]] = relationship(cascade="all, delete-orphan", order_by="AwardAmount.position")
    identifiers: Mapped[list["ContractIdentifier"]] = relationship(cascade="all, delete-orphan")
    locations: Mapped[list["AwardLocation"]] = relationship(cascade="all, delete-orphan")
    evidence: Mapped[list["ExtractionEvidence"]] = relationship(cascade="all, delete-orphan")
    tags: Mapped[list["AwardTag"]] = relationship(cascade="all, delete-orphan")


class AwardCompany(Base):
    """Many-to-many award <-> company with the published identity preserved."""

    __tablename__ = "award_companies"
    __table_args__ = (UniqueConstraint("award_action_id", "company_order", name="uq_award_company_order"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    company_order: Mapped[int] = mapped_column(Integer, default=0)
    published_name: Mapped[str] = mapped_column(Text, nullable=False)
    published_location: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[Optional[str]] = mapped_column(Text)
    country: Mapped[Optional[str]] = mapped_column(Text)
    affiliation_text: Mapped[Optional[str]] = mapped_column(Text)
    # sole_awardee | co_awardee
    relationship_type: Mapped[str] = mapped_column(String(30), default="sole_awardee")
    # Only set when the source publishes a company-specific amount.
    allocation_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    is_collective_award: Mapped[bool] = mapped_column(Boolean, default=False)
    company_contract_number: Mapped[Optional[str]] = mapped_column(Text)
    small_business_marker: Mapped[bool] = mapped_column(Boolean, default=False)
    match_method: Mapped[Optional[str]] = mapped_column(String(40))
    match_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))

    award_action: Mapped[AwardAction] = relationship(back_populates="companies")
    company: Mapped[Optional[Company]] = relationship()


class ContractIdentifier(Base):
    __tablename__ = "contract_identifiers"
    __table_args__ = (
        UniqueConstraint("award_action_id", "normalized_identifier", "identifier_type", name="uq_identifier_per_award"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    contract_id: Mapped[Optional[int]] = mapped_column(ForeignKey("contracts.id", ondelete="SET NULL"), index=True)
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    identifier: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_identifier: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    # piid | modification | order | solicitation | other
    identifier_type: Mapped[str] = mapped_column(String(20))
    published_company_name: Mapped[Optional[str]] = mapped_column(Text)
    evidence_text: Mapped[Optional[str]] = mapped_column(Text)


class AwardLocation(Base):
    __tablename__ = "award_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    # work | contractor | contracting_office
    location_type: Mapped[str] = mapped_column(String(30))
    original_text: Mapped[str] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[Optional[str]] = mapped_column(Text, index=True)
    country: Mapped[Optional[str]] = mapped_column(Text)
    work_percentage: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2))


class AwardAmount(Base):
    __tablename__ = "award_amounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    # announced | modification | obligated | ceiling | cumulative | total_with_options |
    # option | order | estimated | funding | allocation | other
    amount_type: Mapped[str] = mapped_column(String(30), index=True)
    fiscal_year: Mapped[Optional[int]] = mapped_column(Integer)
    evidence_text: Mapped[str] = mapped_column(Text)
    raw_phrase: Mapped[str] = mapped_column(Text)


class AwardTag(Base):
    __tablename__ = "award_tags"

    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)
    method: Mapped[str] = mapped_column(String(40), default="rules")
    confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    evidence: Mapped[Optional[str]] = mapped_column(Text)

    tag: Mapped[Tag] = relationship()


class ExtractionEvidence(Base):
    __tablename__ = "extraction_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[int] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    field_name: Mapped[str] = mapped_column(String(60))
    value_text: Mapped[Optional[str]] = mapped_column(Text)
    source_text: Mapped[Optional[str]] = mapped_column(Text)
    # rules | cache | ai | manual
    extraction_method: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))


# ---------------------------------------------------------------------------
# Caching, review and operations
# ---------------------------------------------------------------------------
class NormalizationCache(Base):
    __tablename__ = "normalization_cache"
    __table_args__ = (
        UniqueConstraint(
            "content_hash", "task_name", "parser_or_model_version", "prompt_version", name="uq_norm_cache_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    task_name: Mapped[str] = mapped_column(String(60), nullable=False)
    parser_or_model_version: Mapped[str] = mapped_column(String(80), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), default="none", nullable=False)
    result_json: Mapped[dict] = mapped_column(JSONB)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ManualCorrection(Base):
    """Human-reviewed field values keyed by source block hash (survive re-parsing)."""

    __tablename__ = "manual_corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    field_name: Mapped[str] = mapped_column(String(60), nullable=False)
    corrected_value: Mapped[Any] = mapped_column(JSONB)
    previous_value: Mapped[Any] = mapped_column(JSONB)
    # confirm | correct
    correction_type: Mapped[str] = mapped_column(String(20), default="correct")
    note: Mapped[Optional[str]] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(80), default="local")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReviewItem(Base):
    __tablename__ = "review_queue"
    __table_args__ = (
        UniqueConstraint("award_action_id", "field_name", "reason_code", name="uq_review_item"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_action_id: Mapped[Optional[int]] = mapped_column(ForeignKey("award_actions.id", ondelete="CASCADE"), index=True)
    block_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    field_name: Mapped[str] = mapped_column(String(60))
    current_value: Mapped[Optional[str]] = mapped_column(Text)
    proposed_value: Mapped[Optional[str]] = mapped_column(Text)
    reason_code: Mapped[str] = mapped_column(String(60))
    reason: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10), default="warning")
    confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    # open | confirmed | corrected | unresolved | dismissed
    resolution_status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class CrawlError(Base):
    __tablename__ = "crawl_errors"
    __table_args__ = (UniqueConstraint("source_url", "stage", name="uq_crawl_error_url_stage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_url: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(String(30))
    # access_denied | not_found | rate_limited | server_error | timeout | network | parse | robots_disallowed
    error_type: Mapped[str] = mapped_column(String(40))
    http_status: Mapped[Optional[int]] = mapped_column(Integer)
    message: Mapped[Optional[str]] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    last_attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stage: Mapped[str] = mapped_column(String(30), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # running | success | partial | blocked | failed
    status: Mapped[str] = mapped_column(String(20), default="running")
    stats: Mapped[Optional[dict]] = mapped_column(JSONB)
    message: Mapped[Optional[str]] = mapped_column(Text)
    parser_version: Mapped[Optional[str]] = mapped_column(String(20))


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[Optional[int]] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    before: Mapped[Optional[dict]] = mapped_column(JSONB)
    after: Mapped[Optional[dict]] = mapped_column(JSONB)
    note: Mapped[Optional[str]] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80), default="local")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# External reference layer (federal award data joined by PIID)
# ---------------------------------------------------------------------------
class ContractEnrichment(Base):
    """What a federal award system (USAspending/FPDS) reports for a contract we observed.

    This is a third source, kept apart from both the announcement (published fact) and
    our parse (interpretation). The full API response is preserved in raw_award so
    fields can be re-derived without another request.
    """

    __tablename__ = "contract_enrichments"
    __table_args__ = (UniqueConstraint("contract_id", "source", name="uq_enrichment_contract_source"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("contracts.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20), default="usaspending", nullable=False)
    # matched | not_found | ambiguous | error
    match_status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # exact_piid_contract | exact_piid_idv
    match_method: Mapped[Optional[str]] = mapped_column(String(30))
    match_note: Mapped[Optional[str]] = mapped_column(Text)
    external_award_id: Mapped[Optional[str]] = mapped_column(Text, index=True)
    source_url: Mapped[Optional[str]] = mapped_column(Text)

    award_category: Mapped[Optional[str]] = mapped_column(String(20))      # contract | idv
    award_type_description: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    psc_code: Mapped[Optional[str]] = mapped_column(String(10), index=True)
    psc_description: Mapped[Optional[str]] = mapped_column(Text)
    psc_category: Mapped[Optional[str]] = mapped_column(Text)              # PSC top tier, e.g. RESEARCH AND DEVELOPMENT
    naics_code: Mapped[Optional[str]] = mapped_column(String(10), index=True)
    naics_description: Mapped[Optional[str]] = mapped_column(Text)
    dod_acquisition_program: Mapped[Optional[str]] = mapped_column(Text)
    dod_claimant_program: Mapped[Optional[str]] = mapped_column(Text)
    awarding_subtier: Mapped[Optional[str]] = mapped_column(Text)
    awarding_office: Mapped[Optional[str]] = mapped_column(Text)
    funding_subtier: Mapped[Optional[str]] = mapped_column(Text)
    funding_office: Mapped[Optional[str]] = mapped_column(Text)
    recipient_name: Mapped[Optional[str]] = mapped_column(Text)
    recipient_uei: Mapped[Optional[str]] = mapped_column(String(20))
    # true / false when we could compare against published contractor names; null otherwise
    recipient_matches_announcement: Mapped[Optional[bool]] = mapped_column(Boolean)
    parent_award_piid: Mapped[Optional[str]] = mapped_column(Text)
    solicitation_identifier: Mapped[Optional[str]] = mapped_column(Text)
    extent_competed: Mapped[Optional[str]] = mapped_column(Text)
    number_of_offers: Mapped[Optional[int]] = mapped_column(Integer)
    pricing_type: Mapped[Optional[str]] = mapped_column(Text)
    date_signed: Mapped[Optional[date]] = mapped_column(Date)
    period_start: Mapped[Optional[date]] = mapped_column(Date)
    period_end: Mapped[Optional[date]] = mapped_column(Date)
    place_of_performance: Mapped[Optional[dict]] = mapped_column(JSONB)
    total_obligation: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    base_and_all_options: Mapped[Optional[Decimal]] = mapped_column(MONEY)

    raw_award: Mapped[Optional[dict]] = mapped_column(JSONB)
    error: Mapped[Optional[str]] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    contract: Mapped[Contract] = relationship()
    transactions: Mapped[list[ContractTransaction]] = relationship(
        back_populates="enrichment", cascade="all, delete-orphan", order_by="ContractTransaction.action_date")


class ContractTransaction(Base):
    """One reported contract action (base award or modification) with its own description."""

    __tablename__ = "contract_transactions"
    __table_args__ = (UniqueConstraint("enrichment_id", "external_transaction_id", name="uq_enrichment_transaction"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enrichment_id: Mapped[int] = mapped_column(ForeignKey("contract_enrichments.id", ondelete="CASCADE"), index=True)
    external_transaction_id: Mapped[str] = mapped_column(Text, nullable=False)
    modification_number: Mapped[Optional[str]] = mapped_column(String(30), index=True)
    action_date: Mapped[Optional[date]] = mapped_column(Date)
    action_type: Mapped[Optional[str]] = mapped_column(String(5))
    action_type_description: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    federal_action_obligation: Mapped[Optional[Decimal]] = mapped_column(MONEY)

    enrichment: Mapped[ContractEnrichment] = relationship(back_populates="transactions")


class FpdsOtTransaction(Base):
    """One Other Transaction action (base or modification) as reported to FPDS.

    A separate source from the announcements: these records were harvested from FPDS by
    contract type, not found through an announcement. Values are what FPDS reports and are
    never added into announced values. raw_xml keeps the original ATOM entry.
    """

    __tablename__ = "fpds_ot_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    natural_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)   # agency|piid|mod|ref_idv
    record_kind: Mapped[str] = mapped_column(String(12), index=True)               # agreement | order | idv
    agency_id: Mapped[Optional[str]] = mapped_column(String(8))
    piid: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    mod_number: Mapped[str] = mapped_column(String(30), nullable=False)
    referenced_idv_agency_id: Mapped[Optional[str]] = mapped_column(String(8))
    referenced_idv_piid: Mapped[Optional[str]] = mapped_column(Text, index=True)
    action_type_code: Mapped[Optional[str]] = mapped_column(String(5))
    action_type_description: Mapped[Optional[str]] = mapped_column(Text)
    type_of_agreement: Mapped[Optional[str]] = mapped_column(Text)                # PROTOTYPE | PRODUCTION | RESEARCH
    reason_for_modification: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    nontraditional_participation: Mapped[Optional[str]] = mapped_column(Text)
    signed_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    effective_date: Mapped[Optional[date]] = mapped_column(Date)
    current_completion_date: Mapped[Optional[date]] = mapped_column(Date)
    ultimate_completion_date: Mapped[Optional[date]] = mapped_column(Date)
    fiscal_year: Mapped[Optional[int]] = mapped_column(Integer)
    obligated_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    base_and_exercised_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    base_and_all_options_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    non_government_dollars: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    total_obligated_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    total_base_and_exercised_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    total_base_and_all_options_value: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    contracting_agency_code: Mapped[Optional[str]] = mapped_column(String(8))
    contracting_agency_name: Mapped[Optional[str]] = mapped_column(Text)
    contracting_office_code: Mapped[Optional[str]] = mapped_column(String(10))
    contracting_office_name: Mapped[Optional[str]] = mapped_column(Text)
    funding_agency_name: Mapped[Optional[str]] = mapped_column(Text)
    funding_office_name: Mapped[Optional[str]] = mapped_column(Text)
    psc_code: Mapped[Optional[str]] = mapped_column(String(10))
    psc_description: Mapped[Optional[str]] = mapped_column(Text)
    vendor_name: Mapped[Optional[str]] = mapped_column(Text)
    uei: Mapped[Optional[str]] = mapped_column(String(20), index=True)
    uei_legal_name: Mapped[Optional[str]] = mapped_column(Text)
    parent_uei: Mapped[Optional[str]] = mapped_column(String(20))
    parent_uei_name: Mapped[Optional[str]] = mapped_column(Text)
    cage_code: Mapped[Optional[str]] = mapped_column(String(10))
    vendor_city: Mapped[Optional[str]] = mapped_column(Text)
    vendor_state: Mapped[Optional[str]] = mapped_column(Text)
    vendor_country: Mapped[Optional[str]] = mapped_column(Text)
    is_consortium: Mapped[Optional[bool]] = mapped_column(Boolean)
    extent_competed: Mapped[Optional[str]] = mapped_column(Text)
    solicitation_procedures: Mapped[Optional[str]] = mapped_column(Text)
    fpds_status: Mapped[Optional[str]] = mapped_column(String(20))
    fpds_last_modified: Mapped[Optional[str]] = mapped_column(String(30))
    fpds_url: Mapped[Optional[str]] = mapped_column(Text)
    # uei | exact_normalized | suffix_equivalent | alias:* | new_entity
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    match_method: Mapped[Optional[str]] = mapped_column(String(40))
    raw_xml: Mapped[Optional[str]] = mapped_column(Text)
    harvested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FpdsHarvestWindow(Base):
    """Progress of one FPDS query window, so an interrupted harvest resumes where it stopped."""

    __tablename__ = "fpds_harvest_windows"
    __table_args__ = (UniqueConstraint("query", name="uq_fpds_window_query"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    window_start: Mapped[date] = mapped_column(Date, nullable=False)
    window_end: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)       # running | complete | error
    last_start_offset: Mapped[Optional[int]] = mapped_column(Integer)     # FPDS 'last' offset (page count * 10)
    next_offset: Mapped[int] = mapped_column(Integer, default=0)
    entries: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


__all__ = [
    "Base", "ArchivePage", "Article", "ArticleUrl", "Segment", "Agency", "Category", "Tag",
    "Company", "CompanyAlias", "Contract", "AwardAction", "AwardCompany", "ContractIdentifier",
    "AwardLocation", "AwardAmount", "AwardTag", "ExtractionEvidence", "NormalizationCache",
    "ManualCorrection", "ReviewItem", "CrawlError", "PipelineRun", "AuditLog",
    "ContractEnrichment", "ContractTransaction", "FpdsOtTransaction", "FpdsHarvestWindow",
]
