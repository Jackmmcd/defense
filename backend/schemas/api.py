"""Pydantic response/request models for the public API."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AgencyOut(ORM):
    id: int
    canonical_name: str
    abbreviation: str | None = None
    agency_type: str
    award_count: int = 0


class CategoryOut(ORM):
    id: int
    name: str
    parent_category_id: int | None = None
    taxonomy_version: str
    level: str
    award_count: int = 0


class AwardCompanyOut(ORM):
    company_id: int | None
    company_order: int
    published_name: str
    canonical_name: str | None = None
    published_location: str | None
    city: str | None
    state: str | None
    country: str | None
    affiliation_text: str | None
    relationship_type: str
    allocation_amount: Decimal | None
    is_collective_award: bool
    company_contract_number: str | None
    small_business_marker: bool
    match_method: str | None
    match_confidence: float | None


class AwardListItem(BaseModel):
    id: int
    announcement_date: date | None
    article_id: int
    external_article_id: int | None
    agency: str | None
    original_agency_heading: str | None
    contractors: list[str]
    company_ids: list[int | None]
    company_count: int
    announced_value: Decimal | None
    value_type: str | None
    action_type: str | None
    contract_type: str | None
    category: str | None
    subcategory: str | None
    program_name: str | None
    contract_numbers: list[str]
    bid_count: int | None
    review_status: str
    extraction_confidence: float | None
    is_synthetic: bool
    description: str | None


class AmountOut(ORM):
    position: int
    amount: Decimal
    currency: str
    amount_type: str
    fiscal_year: int | None
    raw_phrase: str
    evidence_text: str


class IdentifierOut(ORM):
    identifier: str
    normalized_identifier: str
    identifier_type: str
    contract_id: int | None
    company_id: int | None
    published_company_name: str | None
    evidence_text: str | None


class LocationOut(ORM):
    location_type: str
    original_text: str
    city: str | None
    state: str | None
    country: str | None
    work_percentage: Decimal | None


class EvidenceOut(ORM):
    field_name: str
    value_text: str | None
    source_text: str | None
    extraction_method: str
    confidence: float | None


class ReviewItemOut(ORM):
    id: int
    award_action_id: int | None
    field_name: str
    current_value: str | None
    proposed_value: str | None
    reason_code: str
    reason: str
    severity: str
    confidence: float | None
    resolution_status: str
    resolution_note: str | None
    created_at: datetime
    resolved_at: datetime | None


class RelatedAction(BaseModel):
    id: int
    announcement_date: date | None
    action_type: str | None
    announced_value: Decimal | None
    value_type: str | None
    relation: str
    contractors: list[str]


class AwardDetail(BaseModel):
    award: dict[str, Any]
    article: dict[str, Any]
    companies: list[AwardCompanyOut]
    amounts: list[AmountOut]
    identifiers: list[IdentifierOut]
    locations: list[LocationOut]
    evidence: list[EvidenceOut]
    tags: list[dict[str, Any]]
    review_items: list[ReviewItemOut]
    related: list[RelatedAction]
    segment: dict[str, Any] | None
    manual_corrections: list[dict[str, Any]]
    # USAspending/FPDS record for the underlying contract (null until `enrich` has run)
    federal_record: dict[str, Any] | None = None


class CompanyListItem(BaseModel):
    company_id: int
    canonical_name: str
    award_count: int
    direct_announced_value: Decimal
    sole_award_count: int
    shared_award_count: int
    shared_vehicle_value: Decimal
    total_vehicle_value: Decimal
    agency_count: int
    category_count: int
    first_date: date | None
    last_date: date | None
    # FPDS Other Transactions (separate source; never added to announced values)
    ot_agreement_count: int = 0
    ot_value: Decimal = Decimal(0)
    ot_obligated: Decimal = Decimal(0)
    ot_consortium_value: Decimal = Decimal(0)
    ot_idv_count: int = 0
    patent_count: int = 0


class CompanyDetail(BaseModel):
    company: dict[str, Any]
    aliases: list[dict[str, Any]]
    metrics: dict[str, Any]
    by_agency: list[dict[str, Any]]
    by_category: list[dict[str, Any]]
    by_year: list[dict[str, Any]]
    largest_awards: list[AwardListItem]
    published_locations: list[dict[str, Any]]
    other_transactions: dict[str, Any] | None = None
    patents: dict[str, Any] | None = None


class ResolveRequest(BaseModel):
    action: Literal["confirm", "correct", "unresolved", "dismiss"]
    value: Any | None = None
    field_name: str | None = Field(default=None, description="defaults to the review item's field")
    note: str | None = None


class ReclassifyRequest(BaseModel):
    category: str
    subcategory: str | None = None
    note: str | None = None


class MergeCompaniesRequest(BaseModel):
    source_company_id: int
    target_company_id: int
    note: str | None = None


class SetParentRequest(BaseModel):
    # None = keep this company standalone (automatic grouping will not regroup it)
    parent_company_id: int | None = None
    note: str | None = None


class ClearParentRequest(BaseModel):
    note: str | None = None


class FieldCorrectionRequest(BaseModel):
    field_name: str
    value: Any
    note: str | None = None
