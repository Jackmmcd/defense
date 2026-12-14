// Shapes returned by the FastAPI backend (see backend/schemas/api.py).
// Decimal values are serialized as strings to preserve exactness.

export type Money = string | null

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface AwardListItem {
  id: number
  announcement_date: string | null
  article_id: number
  external_article_id: number | null
  agency: string | null
  original_agency_heading: string | null
  contractors: string[]
  company_ids: (number | null)[]
  company_count: number
  announced_value: Money
  value_type: string | null
  action_type: string | null
  contract_type: string | null
  category: string | null
  subcategory: string | null
  program_name: string | null
  contract_numbers: string[]
  bid_count: number | null
  review_status: string
  extraction_confidence: number | null
  is_synthetic: boolean
  description: string | null
}

export interface ReviewItem {
  id: number
  award_action_id: number | null
  field_name: string
  current_value: string | null
  proposed_value: string | null
  reason_code: string
  reason: string
  severity: 'error' | 'warning' | 'info'
  confidence: number | null
  resolution_status: string
  resolution_note: string | null
  created_at: string
  resolved_at: string | null
  award?: {
    id: number
    announcement_date: string | null
    raw_text: string
    agency_heading: string | null
    action_type: string | null
    announced_value: Money
    value_type: string | null
    contractors: string[]
    company_ids: (number | null)[]
  }
}

export interface Evidence {
  field_name: string
  value_text: string | null
  source_text: string | null
  extraction_method: string
  confidence: number | null
}

export interface AwardDetail {
  award: Record<string, unknown> & {
    id: number
    raw_text: string
    announcement_date: string | null
    announced_value: Money
    value_type: string | null
    action_type: string | null
    agency: string | null
    category: string | null
    subcategory: string | null
    review_status: string
    extraction_confidence: string | number | null
    extraction_method: string
    classification_method: string | null
    classification_confidence: string | number | null
    classification_evidence: string | null
    taxonomy_version: string | null
    parser_version: string
    missing_fields: string[] | null
    ambiguous_fields: string[] | null
  }
  article: {
    id: number
    external_article_id: number | null
    title: string | null
    canonical_url: string
    announcement_date: string | null
    is_synthetic: boolean
    source_kind: string
    fetched_at: string | null
    content_hash: string | null
    raw_html_path: string | null
    aliases: string[]
    retrieved_via: string | null
    mirror_url: string | null
    snapshot_timestamp: string | null
  }
  companies: {
    company_id: number | null
    company_order: number
    published_name: string
    canonical_name: string | null
    published_location: string | null
    affiliation_text: string | null
    relationship_type: string
    allocation_amount: Money
    is_collective_award: boolean
    company_contract_number: string | null
    small_business_marker: boolean
    match_method: string | null
    match_confidence: number | null
  }[]
  amounts: { position: number; amount: string; amount_type: string; fiscal_year: number | null; raw_phrase: string; evidence_text: string }[]
  identifiers: { identifier: string; identifier_type: string; contract_id: number | null; published_company_name: string | null; evidence_text: string | null }[]
  locations: { location_type: string; original_text: string; city: string | null; state: string | null; country: string | null; work_percentage: string | null }[]
  evidence: Evidence[]
  tags: { name: string; type: string; method: string; evidence: string | null }[]
  review_items: ReviewItem[]
  related: { id: number; announcement_date: string | null; action_type: string | null; announced_value: Money; value_type: string | null; relation: string; contractors: string[] }[]
  segment: { id: number; raw_text: string; paragraph_count: number; confidence: string; segment_type: string; notes: string | null; block_hash: string } | null
  manual_corrections: { id: number; field_name: string; corrected_value: unknown; previous_value: unknown; type: string; note: string | null; active: boolean; created_at: string }[]
}

export interface CompanyRow {
  company_id: number
  canonical_name: string
  award_count: number
  direct_announced_value: string
  sole_award_count: number
  shared_award_count: number
  shared_vehicle_value: string
  total_vehicle_value: string
  agency_count: number
  category_count: number
  first_date: string | null
  last_date: string | null
  // FPDS Other Transactions (separate source; never added to announced values)
  ot_agreement_count?: number
  ot_value?: string
  ot_obligated?: string
  ot_consortium_value?: string
  ot_idv_count?: number
  patent_count?: number
}

export interface OtAgreement {
  agreement_key: string
  piid: string
  referenced_idv_piid: string | null
  record_kind: 'agreement' | 'order' | 'idv'
  type_of_agreement: string | null
  description: string | null
  effective_date: string | null
  award_signed_date: string | null
  first_signed_date?: string | null
  last_signed_date: string | null
  ultimate_completion_date: string | null
  transaction_count: number
  total_obligated_amount: string | null
  total_base_and_all_options_value: string | null
  vendor_name: string | null
  company_id?: number | null
  company_name?: string | null
  is_consortium: boolean | null
  parent_idv_description?: string | null
  parent_idv_vendor_name?: string | null
  contracting_agency_name: string | null
  contracting_office_name: string | null
  psc_description: string | null
  announced_contract_id: number | null
  fpds_url: string | null
}

export interface OtMethodology { source: string; value: string; idvs: string; announcements: string; consortia: string; warnings: string[] }

export interface OtCompanyMetrics {
  ot_agreement_count: number; ot_value: string; ot_obligated: string; ot_also_announced: number
  ot_consortium_value: string; ot_idv_count: number; ot_idv_value: string; ot_last_date: string | null
}

export interface OtList extends Page<OtAgreement> {
  summary: { value: string; obligated: string; agreements_and_orders: number; idvs: number; companies: number }
  coverage: { harvested_from: string | null; harvested_to: string | null; incomplete_windows: number }
  methodology: OtMethodology
}

export interface OtTransaction {
  mod_number: string; signed_date: string | null; action_type_description: string | null; reason_for_modification: string | null
  description: string | null; obligated_amount: string | null; base_and_all_options_value: string | null
  total_obligated_amount: string | null; total_base_and_all_options_value: string | null; fpds_url: string | null
}

export interface GroupRow { label: string | number; award_count: number; direct_value: string; shared_vehicle_value: string }

export interface CompanyDetail {
  company: { id: number; canonical_name: string; normalized_name: string; match_key: string; city: string | null; state: string | null; country: string | null; is_joint_venture: boolean; first_seen_date: string | null; parent_company: { id: number; name: string } | null; parent_evidence: string | null; parent_method: 'published' | 'name_family' | 'manual' | null; divisions: { id: number; name: string; evidence: string | null; method: string | null }[] }
  aliases: { alias: string; method: string; confidence: string; manually_verified: boolean }[]
  metrics: CompanyRow
  by_agency: GroupRow[]
  by_category: GroupRow[]
  by_year: GroupRow[]
  largest_awards: AwardListItem[]
  published_locations: { published_name: string; published_location: string | null; n: number; first_seen: string | null }[]
  other_transactions?: { metrics: OtCompanyMetrics; agreements: OtAgreement[]; methodology: OtMethodology } | null
  patents?: { total: number; defense_core?: number; dod_funded: number; by_year: { year: number; n: number; defense_core?: number; dod_funded: number }[];
    recent: { doc_id: string; title: string; year: number | null; dod_funded: boolean; defense_core?: boolean }[]; definition: string } | null
}

export interface Methodology {
  unit: string
  counted_actions: string
  announced_value: string
  company_direct_value: string
  company_shared_value: string
  corrections: string
  currency: string
  warnings: string[]
}

export interface Overview {
  award_actions: number
  all_actions: number
  total_announced_value: string
  total_obligated_at_award: string
  collective_awards: number
  modifications: number
  corrections: number
  needs_review: number
  withheld: number
  without_value: number
  earliest_date: string | null
  latest_date: string | null
  agencies: number
  unique_contractors: number
  articles: { downloaded: number; discovered: number; synthetic: number; published: number }
  archive_pages: { attempted: number; ok: number; blocked: number }
  methodology: Methodology
}

export interface Agency { id: number; canonical_name: string; abbreviation: string | null; agency_type: string; award_count: number }
export interface Category { id: number; name: string; parent_category_id: number | null; taxonomy_version: string; level: string; award_count: number }

export interface TimeRow { period: string; grp: string | null; award_count: number; announced_value: string; bids_disclosed: number; single_bid: number }
export interface BreakdownRow { label: string; award_count: number; announced_value: string; without_value: number }
