"""CSV/JSON export of normalized data (pandas)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import get_settings

AWARDS_SQL = """
SELECT a.id AS award_action_id, a.announcement_date, ar.external_article_id, ar.canonical_url AS source_url,
       a.action_order, a.original_agency_heading, ag.canonical_name AS agency, a.action_type, a.contract_type,
       a.announced_value, a.value_type, a.announced_value_text, a.obligated_value, a.ceiling_value,
       a.cumulative_value, a.total_with_options_value, a.is_collective, a.company_count,
       a.parent_contract_number, a.modification_number, a.program_name, a.description,
       c.name AS category, sc.name AS subcategory, a.classification_method, a.classification_confidence,
       a.completion_date, a.completion_date_precision, a.bid_count, a.is_sole_source, a.contracting_office,
       a.contracting_office_location, a.funding_fiscal_years, a.extraction_method, a.extraction_confidence,
       a.review_status, a.parser_version, a.taxonomy_version, ar.is_synthetic, a.published_at,
       (SELECT string_agg(ci.identifier, '; ' ORDER BY ci.id) FROM contract_identifiers ci
         WHERE ci.award_action_id = a.id AND ci.identifier_type IN ('piid','order')) AS contract_numbers,
       (SELECT string_agg(ac.published_name, '; ' ORDER BY ac.company_order) FROM award_companies ac
         WHERE ac.award_action_id = a.id) AS contractors,
       a.raw_text
FROM award_actions a
JOIN articles ar ON ar.id = a.article_id
LEFT JOIN agencies ag ON ag.id = a.agency_id
LEFT JOIN categories c ON c.id = a.category_id
LEFT JOIN categories sc ON sc.id = a.subcategory_id
{where}
ORDER BY a.announcement_date, ar.id, a.action_order
"""

COMPANIES_SQL = """
SELECT ac.award_action_id, ac.company_order, ac.published_name, co.id AS company_id, co.canonical_name,
       co.normalized_name, ac.city, ac.state, ac.country, ac.relationship_type, ac.is_collective_award,
       ac.allocation_amount, ac.company_contract_number, ac.small_business_marker, ac.match_method,
       ac.match_confidence
FROM award_companies ac LEFT JOIN companies co ON co.id = ac.company_id
ORDER BY ac.award_action_id, ac.company_order
"""

AMOUNTS_SQL = """
SELECT award_action_id, position, amount, currency, amount_type, fiscal_year, raw_phrase, evidence_text
FROM award_amounts ORDER BY award_action_id, position
"""


def export(session: Session, fmt: str = "csv", out_dir: Path | None = None, where: str = "",
           params: dict | None = None) -> list[Path]:
    out_dir = out_dir or get_settings().export_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    conn = session.connection()
    frames = {
        "awards": pd.read_sql(text(AWARDS_SQL.format(where=where)), conn, params=params or {}),
        "award_companies": pd.read_sql(text(COMPANIES_SQL), conn),
        "award_amounts": pd.read_sql(text(AMOUNTS_SQL), conn),
    }
    paths = []
    for name, df in frames.items():
        p = out_dir / f"{name}_{stamp}.{ 'json' if fmt == 'json' else 'csv'}"
        if fmt == "json":
            df.to_json(p, orient="records", date_format="iso", indent=1)
        else:
            df.to_csv(p, index=False)
        paths.append(p)
    return paths


def awards_dataframe(session: Session, where: str = "", params: dict | None = None) -> pd.DataFrame:
    return pd.read_sql(text(AWARDS_SQL.format(where=where)), session.connection(), params=params or {})
