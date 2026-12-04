"""Read-only integrity checks against the PRODUCTION database (audit 2026-11-19).

Skipped unless AUDIT_DB=1 (so normal test runs never touch production):
    $env:AUDIT_DB=1; .venv\\Scripts\\python -m pytest tests/test_integrity_production.py -q
Every query is a SELECT. See also sql/audit_integrity.sql.
"""
from __future__ import annotations

import os
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from backend.config import get_settings

pytestmark = pytest.mark.skipif(os.environ.get("AUDIT_DB") != "1", reason="set AUDIT_DB=1 to run against production")


@pytest.fixture(scope="module")
def conn():
    eng = create_engine(get_settings().database_url)
    with eng.connect() as c:
        yield c


def scalar(conn, sql):
    return conn.execute(text(sql)).scalar()


def test_no_duplicate_source_articles(conn):
    assert scalar(conn, "select count(*) from (select external_article_id from articles where external_article_id "
                        "is not null group by 1 having count(*) > 1) x") == 0
    assert scalar(conn, "select count(*) from (select canonical_url from articles group by 1 having count(*) > 1) x") == 0


def test_no_orphans_or_dangling_links(conn):
    assert scalar(conn, "select count(*) from award_actions a where not exists (select 1 from articles r where r.id=a.article_id)") == 0
    assert scalar(conn, "select count(*) from award_actions a where a.restates_award_action_id is not null and not exists "
                        "(select 1 from award_actions b where b.id=a.restates_award_action_id)") == 0
    assert scalar(conn, "select count(*) from award_actions where restates_award_action_id = id") == 0


def test_corrections_never_counted(conn):
    assert scalar(conn, "select count(*) from award_actions where action_type='correction' and counted_value is not null") == 0


def test_non_usd_never_counted(conn):
    assert scalar(conn, "select count(*) from award_actions where currency <> 'USD' and counted_value is not null") == 0


def test_no_published_record_with_open_error(conn):
    assert scalar(conn, "select count(distinct a.id) from award_actions a join review_queue r on r.award_action_id=a.id "
                        "where a.published_at is not null and r.severity='error' and r.resolution_status in ('open','unresolved')") == 0


def test_every_published_record_has_source_text_and_url(conn):
    assert scalar(conn, "select count(*) from award_actions a join articles r on r.id=a.article_id where a.published_at "
                        "is not null and (r.canonical_url is null or a.raw_text is null or length(a.raw_text) < 20)") == 0


def test_dates_in_range(conn):
    assert scalar(conn, "select count(*) from award_actions where announcement_date < '2015-01-01' or announcement_date > current_date") == 0


def test_no_implausible_amounts(conn):
    # Largest legitimate announced values are in the tens of billions (e.g. TRICARE, F-35 IDIQs).
    assert scalar(conn, "select count(*) from award_actions where counted_value > 100000000000") == 0
    assert scalar(conn, "select count(*) from award_actions where announced_value <= 0") == 0


def test_api_total_matches_direct_sql(conn):
    from backend.api.analytics_service import overview
    from backend.db import SessionLocal
    direct = scalar(conn, "select coalesce(sum(counted_value),0) from award_actions where published_at is not null "
                          "and action_type <> 'correction' and review_status <> 'superseded' and currency = 'USD'")
    s = SessionLocal()
    try:
        assert Decimal(overview(s)["total_announced_value"]) == Decimal(direct)
    finally:
        s.close()


def test_restatements_are_evidence_based(conn):
    # Under the audited rule a single-vendor 'maximum' is linked only when it shares a contract number.
    assert scalar(conn, """
        select count(*) from award_actions l join award_actions f on f.id = l.restates_award_action_id
        where l.value_type = 'maximum' and not exists (
            select 1 from contract_identifiers a join contract_identifiers b on a.normalized_identifier = b.normalized_identifier
            where a.award_action_id = l.id and b.award_action_id = f.id and a.identifier_type = 'piid')""") == 0
