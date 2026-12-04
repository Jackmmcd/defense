"""Aggregation queries with an explicit, documented counting policy.

COUNTING POLICY (applies to every value metric)
  * Unit of analysis: the award action (one published announcement of one award,
    modification, option exercise or order).
  * Counted actions: published, not a correction notice, not superseded by review.
  * "Announced value" = sum of award_actions.counted_value (announced value in USD,
    excluding probable restatements of an already-announced ceiling). A collective
    (multi-company) ceiling is counted ONCE. Cumulative contract values,
    total-with-options values and obligations are never added into it.
  * Company "direct" value = announced value of actions where the company is the
    sole awardee, plus any company-specific allocation the source publishes.
    Participation in shared vehicles is reported separately and never split.
  * Announced values are NOT expenditures; they are ceilings/face values as
    published. Missing bid disclosures are unknown, not zero.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

COUNTED = ("a.published_at IS NOT NULL AND a.action_type <> 'correction' AND a.review_status <> 'superseded' "
           "AND a.currency = 'USD'")

METHODOLOGY = {
    "unit": "award action (one published award / modification / option / order announcement)",
    "counted_actions": "published, excluding correction notices and records superseded through review",
    "restated_ceilings": "a multi-award or maximum ceiling restated in a later announcement (same value, same "
                         "issuing office, within 2 years) is linked to the first announcement and its value is "
                         "not added again; the record stays visible and is flagged for review",
    "announced_value": "sum of announced_value; collective ceilings counted once; cumulative, "
                       "total-with-options and obligated amounts are never added",
    "company_direct_value": "sole-awardee announced value + published company-specific allocations",
    "company_shared_value": "announced value of collective vehicles the company participates in "
                            "(not attributable to the company, never divided)",
    "currency": "only USD awards are counted; awards published in other currencies (e.g. EUR) are kept "
                "and searchable but never converted or added to dollar totals",
    "corrections": "stored as separate actions linked to the original; originals are not overwritten "
                   "and remain counted unless a reviewer marks them superseded",
    "warnings": [
        "Announced values are contract ceilings / face values as published, not actual expenditures.",
        "Daily announcements cover only contracts above the publication threshold; counts are not the full "
        "universe of defense contracts.",
        "A missing bid disclosure means unknown, not zero bids.",
        "Coverage is limited to the ingested archive period; publication practices change over time.",
    ],
}


def _exact(d: dict) -> dict:
    """Serialize money as exact strings (FastAPI would otherwise turn Decimal into float)."""
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in d.items()}


def _rows(session: Session, sql: str, **params) -> list[dict]:
    return [_exact(dict(r._mapping)) for r in session.execute(text(sql), params)]


def overview(session: Session) -> dict:
    r = session.execute(text(f"""
        SELECT count(*) FILTER (WHERE {COUNTED}) AS award_actions,
               count(*) AS all_actions,
               coalesce(sum(a.counted_value) FILTER (WHERE {COUNTED}), 0) AS total_announced_value,
               coalesce(sum(a.obligated_value) FILTER (WHERE {COUNTED}), 0) AS total_obligated_at_award,
               count(*) FILTER (WHERE {COUNTED} AND a.is_collective) AS collective_awards,
               count(*) FILTER (WHERE {COUNTED} AND a.action_type IN ('modification','option_exercise')) AS modifications,
               count(*) FILTER (WHERE a.action_type = 'correction') AS corrections,
               count(*) FILTER (WHERE a.review_status = 'needs_review') AS needs_review,
               count(*) FILTER (WHERE a.published_at IS NULL) AS withheld,
               count(*) FILTER (WHERE {COUNTED} AND a.announced_value IS NULL) AS without_value,
               min(a.announcement_date) AS earliest_date, max(a.announcement_date) AS latest_date,
               count(DISTINCT a.agency_id) AS agencies
        FROM award_actions a""")).one()._mapping
    companies = session.execute(text(f"""SELECT count(DISTINCT ac.company_id) FROM award_companies ac
        JOIN award_actions a ON a.id = ac.award_action_id WHERE {COUNTED}""")).scalar()
    arts = session.execute(text("""SELECT count(*) FILTER (WHERE crawl_status='fetched') AS downloaded,
        count(*) AS discovered, count(*) FILTER (WHERE is_synthetic) AS synthetic,
        count(*) FILTER (WHERE parse_status='published') AS published FROM articles""")).one()._mapping
    pages = session.execute(text("""SELECT count(*) AS attempted, count(*) FILTER (WHERE crawl_status='fetched') AS ok,
        count(*) FILTER (WHERE crawl_status='blocked') AS blocked FROM archive_pages""")).one()._mapping
    return {**_exact(dict(r)), "unique_contractors": companies or 0, "articles": dict(arts), "archive_pages": dict(pages),
            "methodology": METHODOLOGY}


def timeseries(session: Session, interval: str = "year", group_by: str | None = None, agency_id: int | None = None,
               category_id: int | None = None) -> list[dict]:
    trunc = {"year": "year", "quarter": "quarter", "month": "month"}.get(interval, "year")
    group_sql = {"agency": "ag.canonical_name", "category": "c.name", "action_type": "a.action_type",
                 "contract_type": "a.contract_type"}.get(group_by or "", "NULL")
    where = [COUNTED]
    if agency_id:
        where.append("a.agency_id = :agency_id")
    if category_id:
        where.append("a.category_id = :category_id")
    return _rows(session, f"""
        SELECT date_trunc('{trunc}', a.announcement_date)::date AS period, {group_sql} AS grp,
               count(*) AS award_count, coalesce(sum(a.counted_value), 0) AS announced_value,
               count(*) FILTER (WHERE a.bid_count IS NOT NULL) AS bids_disclosed,
               count(*) FILTER (WHERE a.bid_count = 1) AS single_bid
        FROM award_actions a LEFT JOIN agencies ag ON ag.id = a.agency_id
        LEFT JOIN categories c ON c.id = a.category_id
        WHERE {' AND '.join(where)} AND a.announcement_date IS NOT NULL
        GROUP BY 1, 2 ORDER BY 1, 2""", agency_id=agency_id, category_id=category_id)


def breakdown(session: Session, dimension: str) -> list[dict]:
    col = {"agency": "ag.canonical_name", "category": "c.name", "contract_type": "a.contract_type",
           "action_type": "a.action_type", "value_type": "a.value_type",
           "bid_count": "CASE WHEN a.bid_count IS NULL THEN 'not disclosed' WHEN a.bid_count >= 10 THEN '10+' "
                        "ELSE a.bid_count::text END"}[dimension]
    return _rows(session, f"""
        SELECT coalesce({col}, '(none)') AS label, count(*) AS award_count,
               coalesce(sum(a.counted_value), 0) AS announced_value,
               count(*) FILTER (WHERE a.announced_value IS NULL) AS without_value
        FROM award_actions a LEFT JOIN agencies ag ON ag.id = a.agency_id
        LEFT JOIN categories c ON c.id = a.category_id
        WHERE {COUNTED} GROUP BY 1 ORDER BY announced_value DESC, award_count DESC""")


COMPANY_METRICS_SQL = f"""
    SELECT co.id AS company_id, co.canonical_name,
           count(DISTINCT a.id) AS award_count,
           coalesce(sum(CASE WHEN a.company_count = 1 THEN a.counted_value
                             WHEN ac.allocation_amount IS NOT NULL THEN ac.allocation_amount END), 0) AS direct_announced_value,
           count(DISTINCT a.id) FILTER (WHERE a.company_count = 1) AS sole_award_count,
           count(DISTINCT a.id) FILTER (WHERE a.company_count > 1) AS shared_award_count,
           coalesce(sum(a.counted_value) FILTER (WHERE a.company_count > 1), 0) AS shared_vehicle_value,
           coalesce(sum(a.counted_value), 0) AS total_vehicle_value,
           count(DISTINCT a.agency_id) AS agency_count, count(DISTINCT a.category_id) AS category_count,
           min(a.announcement_date) AS first_date, max(a.announcement_date) AS last_date
    FROM companies co
    JOIN award_companies ac ON ac.company_id = co.id
    JOIN award_actions a ON a.id = ac.award_action_id
    WHERE {COUNTED} {{extra}}
    GROUP BY co.id, co.canonical_name
"""


# Same metrics with divisions combined under their published parent ("Parent, Division").
# Each (parent, award) pair is counted once; an award whose awardees all belong to one parent
# counts as that parent's direct value.
COMPANY_ROLLUP_SQL = f"""
    WITH x AS (
        SELECT coalesce(c0.parent_company_id, c0.id) AS cid, a.id AS aid, a.company_count, a.counted_value,
               a.agency_id, a.category_id, a.announcement_date,
               count(*) AS members, sum(ac.allocation_amount) AS alloc
        FROM award_companies ac
        JOIN companies c0 ON c0.id = ac.company_id
        JOIN award_actions a ON a.id = ac.award_action_id
        WHERE {COUNTED}
        GROUP BY 1, 2, 3, 4, 5, 6, 7)
    SELECT co.id AS company_id, co.canonical_name,
           count(*) AS award_count,
           coalesce(sum(CASE WHEN x.members = x.company_count THEN x.counted_value
                             WHEN x.alloc IS NOT NULL THEN x.alloc END), 0) AS direct_announced_value,
           count(*) FILTER (WHERE x.members = x.company_count) AS sole_award_count,
           count(*) FILTER (WHERE x.members < x.company_count) AS shared_award_count,
           coalesce(sum(x.counted_value) FILTER (WHERE x.members < x.company_count), 0) AS shared_vehicle_value,
           coalesce(sum(x.counted_value), 0) AS total_vehicle_value,
           count(DISTINCT x.agency_id) AS agency_count, count(DISTINCT x.category_id) AS category_count,
           min(x.announcement_date) AS first_date, max(x.announcement_date) AS last_date
    FROM x JOIN companies co ON co.id = x.cid
    WHERE true {{extra}}
    GROUP BY co.id, co.canonical_name
"""


def company_sql(rollup: bool, extra: str = "") -> str:
    """Company metrics SQL, per entity or with divisions combined under their parent."""
    if rollup:
        return COMPANY_ROLLUP_SQL.format(extra=extra.replace("a.category_id", "x.category_id")
                                         .replace("a.agency_id", "x.agency_id"))
    return COMPANY_METRICS_SQL.format(extra=extra)


def company_metrics(session: Session, company_id: int) -> dict:
    rows = _rows(session, COMPANY_METRICS_SQL.format(extra="AND co.id = :cid"), cid=company_id)
    if rows:
        return rows[0]
    return {"company_id": company_id, "award_count": 0, "direct_announced_value": Decimal(0), "sole_award_count": 0,
            "shared_award_count": 0, "shared_vehicle_value": Decimal(0), "total_vehicle_value": Decimal(0),
            "agency_count": 0, "category_count": 0, "first_date": None, "last_date": None}


def top_contractors(session: Session, measure: str = "direct_announced_value", limit: int = 25,
                    category_id: int | None = None, agency_id: int | None = None, rollup: bool = False) -> list[dict]:
    order = {"direct_announced_value": "direct_announced_value", "award_count": "award_count",
             "shared_vehicle_value": "shared_vehicle_value", "agency_count": "agency_count",
             "category_count": "category_count"}.get(measure, "direct_announced_value")
    extra = ""
    if category_id:
        extra += " AND a.category_id = :category_id"
    if agency_id:
        extra += " AND a.agency_id = :agency_id"
    return _rows(session, company_sql(rollup, extra) + f" ORDER BY {order} DESC, award_count DESC LIMIT :lim",
                 lim=limit, category_id=category_id, agency_id=agency_id)


def category_concentration(session: Session) -> list[dict]:
    """Share of sole-awardee announced value held by the top 4 companies within each category (CR4)."""
    return _rows(session, f"""
        WITH v AS (
            SELECT c.name AS category, ac.company_id, sum(a.counted_value) AS val
            FROM award_actions a JOIN award_companies ac ON ac.award_action_id = a.id
            JOIN categories c ON c.id = a.category_id
            WHERE {COUNTED} AND a.company_count = 1 AND a.counted_value IS NOT NULL
            GROUP BY 1, 2),
        r AS (SELECT *, row_number() OVER (PARTITION BY category ORDER BY val DESC) rn,
                     sum(val) OVER (PARTITION BY category) tot, count(*) OVER (PARTITION BY category) n FROM v)
        SELECT category, max(n) AS companies, max(tot) AS sole_award_value,
               round(sum(val) FILTER (WHERE rn <= 4) / nullif(max(tot), 0), 4) AS cr4
        FROM r GROUP BY category ORDER BY sole_award_value DESC""")


# ---------------------------------------------------------------------------
# Other Transactions (FPDS) - a separate source, never added into announced values
# ---------------------------------------------------------------------------
OT_METHODOLOGY = {
    "source": "FPDS public ATOM feed, DoD Other Transaction records (agreements, orders, OT IDVs), "
              "harvested by contract type and signature-date window - not found through announcements",
    "value": "total base and all options value from the latest reported transaction of each agreement or order "
             "(FPDS totals are cumulative); obligations shown separately",
    "idvs": "OT IDVs (ordering vehicles) are counted separately; their orders carry the spending, so IDV values "
            "are never added to agreement/order values",
    "announcements": "an agreement whose number also appears in a daily announcement is flagged "
                     "(also_announced) so the two sources are never summed",
    "consortia": "consortium-managed OTs list the consortium manager (e.g. ATI, NSTXL), not the performing "
                 "company; they are flagged and reported separately",
    "warnings": [
        "Classified OTs and agreements not yet reported to FPDS are missing.",
        "Coverage starts at the earliest harvested signature date; older agreements appear only through "
        "later modifications.",
    ],
}

OT_COMPANY_SQL = """
    SELECT {cid} AS company_id,
           count(*) FILTER (WHERE g.record_kind <> 'idv') AS ot_agreement_count,
           coalesce(sum(g.total_base_and_all_options_value) FILTER (WHERE g.record_kind <> 'idv'), 0) AS ot_value,
           coalesce(sum(g.total_obligated_amount) FILTER (WHERE g.record_kind <> 'idv'), 0) AS ot_obligated,
           count(*) FILTER (WHERE g.record_kind <> 'idv' AND g.announced_contract_id IS NOT NULL) AS ot_also_announced,
           coalesce(sum(g.total_base_and_all_options_value)
                    FILTER (WHERE g.record_kind <> 'idv' AND g.is_consortium), 0) AS ot_consortium_value,
           count(*) FILTER (WHERE g.record_kind = 'idv') AS ot_idv_count,
           coalesce(sum(g.total_base_and_all_options_value) FILTER (WHERE g.record_kind = 'idv'), 0) AS ot_idv_value,
           max(g.last_signed_date) AS ot_last_date
    FROM fpds_ot_agreements g JOIN companies c0 ON c0.id = g.company_id
    GROUP BY 1
"""


def ot_company_sql(rollup: bool) -> str:
    return OT_COMPANY_SQL.format(cid="coalesce(c0.parent_company_id, c0.id)" if rollup else "c0.id")


OT_EMPTY = {"ot_agreement_count": 0, "ot_value": "0", "ot_obligated": "0", "ot_also_announced": 0,
            "ot_consortium_value": "0", "ot_idv_count": 0, "ot_idv_value": "0", "ot_last_date": None}


def ot_company_metrics(session: Session, company_id: int) -> dict:
    rows = _rows(session, f"SELECT * FROM ({ot_company_sql(False)}) o WHERE o.company_id = :cid", cid=company_id)
    return rows[0] if rows else {"company_id": company_id, **OT_EMPTY}
