"""Database views (created by migrations; tests create them after metadata.create_all)."""

# One row per agreement / order / OT IDV. FPDS "total" values are cumulative, so the latest
# transaction carries the current totals. is_consortium falls back to the parent OT IDV's flag
# because orders do not carry it. announced_contract_id links to an agreement number that also
# appeared in a daily announcement (so the two sources are never added together).
FPDS_OT_AGREEMENTS_VIEW = """
CREATE VIEW fpds_ot_agreements AS
WITH keyed AS (
    SELECT t.*, coalesce(t.referenced_idv_piid, '') AS ref_key FROM fpds_ot_transactions t
), latest AS (
    SELECT DISTINCT ON (agency_id, piid, ref_key) *
    FROM keyed
    ORDER BY agency_id, piid, ref_key, signed_date DESC NULLS LAST, (mod_number = '0'), mod_number DESC, id DESC
), agg AS (
    SELECT agency_id, piid, ref_key,
           count(*) AS transaction_count,
           min(effective_date) AS effective_date,
           min(signed_date) FILTER (WHERE mod_number = '0') AS award_signed_date,
           min(signed_date) AS first_signed_date,
           max(signed_date) AS last_signed_date,
           sum(obligated_amount) AS harvested_obligations,
           bool_or(is_consortium) AS any_consortium,
           (array_agg(description ORDER BY (mod_number <> '0'), signed_date) FILTER (WHERE description IS NOT NULL))[1]
               AS base_description,
           (array_agg(company_id ORDER BY signed_date DESC) FILTER (WHERE company_id IS NOT NULL))[1] AS company_id
    FROM keyed GROUP BY agency_id, piid, ref_key
), idv AS (
    SELECT piid, bool_or(is_consortium) AS idv_consortium,
           (array_agg(description ORDER BY (mod_number <> '0'), signed_date) FILTER (WHERE description IS NOT NULL))[1]
               AS idv_description,
           (array_agg(vendor_name ORDER BY signed_date DESC))[1] AS idv_vendor_name
    FROM fpds_ot_transactions WHERE record_kind = 'idv' GROUP BY piid
)
SELECT l.agency_id || '|' || l.piid || '|' || l.ref_key AS agreement_key,
       l.agency_id, l.piid, nullif(l.ref_key, '') AS referenced_idv_piid, l.record_kind,
       l.type_of_agreement, coalesce(a.base_description, l.description) AS description,
       a.effective_date, a.award_signed_date, a.first_signed_date, a.last_signed_date,
       l.ultimate_completion_date, a.transaction_count,
       l.total_obligated_amount, l.total_base_and_exercised_value, l.total_base_and_all_options_value,
       a.harvested_obligations,
       l.vendor_name, l.uei, l.parent_uei, l.parent_uei_name, l.vendor_city, l.vendor_state,
       a.company_id,
       coalesce(a.any_consortium, i.idv_consortium) AS is_consortium,
       i.idv_description AS parent_idv_description, i.idv_vendor_name AS parent_idv_vendor_name,
       l.contracting_agency_name, l.contracting_office_code, l.contracting_office_name,
       l.funding_agency_name, l.psc_code, l.psc_description, l.nontraditional_participation,
       l.extent_competed, l.fpds_url,
       c.id AS announced_contract_id
FROM latest l
JOIN agg a ON a.agency_id IS NOT DISTINCT FROM l.agency_id AND a.piid = l.piid AND a.ref_key = l.ref_key
LEFT JOIN idv i ON i.piid = nullif(l.ref_key, '')
LEFT JOIN contracts c ON c.normalized_primary_contract_number = l.piid
"""

VIEWS = {"fpds_ot_agreements": FPDS_OT_AGREEMENTS_VIEW}
