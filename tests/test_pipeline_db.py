"""PostgreSQL integration tests: full pipeline, idempotency, aggregation, crawler etiquette."""
from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select

from backend.cli import post_fetch_stages
from backend.config import get_settings
from backend.crawler.discovery import discover
from backend.crawler.fetch import fetch, import_html_file
from backend.crawler.http import PoliteClient
from backend.models import (
    ArchivePage, Article, ArticleUrl, AwardAction, AwardCompany, Company, CrawlError, ManualCorrection,
    NormalizationCache, ReviewItem,
)
from tests.conftest import FIXTURES, load

pytestmark = pytest.mark.db


def _ingest_fixtures(db):
    ids = []
    for name in ("contracts_sep_26_2014.html", "contracts_sep_29_2014.html"):
        art = import_html_file(db, FIXTURES / name, "synthetic_fixture")
        db.commit()
        ids.append(art.id)
    return ids, post_fetch_stages(db, ids, force=True)


def test_full_pipeline_and_rerun_idempotent(db):
    ids, out = _ingest_fixtures(db)
    assert out["extract"]["awards"] == 12
    n1 = db.scalar(select(func.count()).select_from(AwardAction))
    c1 = db.scalar(select(func.count()).select_from(Company))
    r1 = db.scalar(select(func.count()).select_from(ReviewItem))
    out2 = post_fetch_stages(db, ids, force=True)
    assert out2["extract"]["cache_hits"] == out2["extract"]["awards"] == 12
    assert db.scalar(select(func.count()).select_from(AwardAction)) == n1
    assert db.scalar(select(func.count()).select_from(Company)) == c1
    assert db.scalar(select(func.count()).select_from(ReviewItem)) == r1
    arts = db.scalars(select(Article)).all()
    assert all(a.is_synthetic for a in arts)
    assert all(a.parse_status == "published" for a in arts)


def test_offline_reparse_without_web(db, monkeypatch):
    ids, _ = _ingest_fixtures(db)

    def boom(*a, **k):
        raise AssertionError("network used during reparse")
    monkeypatch.setattr(httpx.Client, "get", boom)
    out = post_fetch_stages(db, ids, force=True)
    assert out["segment"]["articles"] == 2


def test_collective_award_not_double_counted(db):
    _ingest_fixtures(db)
    from backend.api.analytics_service import company_metrics
    alpha = db.scalar(select(Company).where(Company.canonical_name == "Alpha Construction Group LLC"))
    m = company_metrics(db, alpha.id)
    assert Decimal(m["direct_announced_value"]) == Decimal("0")
    assert m["shared_award_count"] == 1
    assert Decimal(m["shared_vehicle_value"]) == Decimal("250000000.00")
    # allocations are never fabricated
    assert all(ac.allocation_amount is None for ac in db.scalars(select(AwardCompany)))
    # total announced value counts the collective ceiling once
    total = db.scalar(select(func.sum(AwardAction.announced_value)).where(AwardAction.action_type != "correction"))
    assert total == Decimal("1644844082.00")


def test_correction_linked_not_overwritten(db):
    _ingest_fixtures(db)
    corr = db.scalar(select(AwardAction).where(AwardAction.action_type == "correction"))
    orig = db.get(AwardAction, corr.corrects_award_action_id)
    assert orig.announced_value == Decimal("25000000.00")  # original preserved
    assert db.scalar(select(ReviewItem).where(ReviewItem.award_action_id == orig.id,
                                              ReviewItem.reason_code == "corrected_by_later_notice"))


def test_company_alias_reused_and_manual_correction_survives_reparse(db):
    ids, _ = _ingest_fixtures(db)
    boeing = db.scalar(select(AwardAction).where(AwardAction.announced_value == Decimal("499144082")))
    db.add(ManualCorrection(block_hash=boeing.block_hash, field_name="program_name", corrected_value="CH-47F Chinook",
                            previous_value=boeing.program_name, note="test"))
    db.commit()
    post_fetch_stages(db, ids, force=True)
    boeing = db.scalar(select(AwardAction).where(AwardAction.announced_value == Decimal("499144082")))
    assert boeing.program_name == "CH-47F Chinook"
    assert boeing.extraction_method == "rules+manual"


def test_duplicate_content_under_alternate_url(db, tmp_path):
    html = load("contracts_sep_26_2014.html")
    alt = tmp_path / "alias.html"
    alt.write_text(html.replace("Article/606695/contracts-for-sep-26-2014/", "Article/999001/contracts-for-sep-26-2014/"),
                   encoding="utf-8")
    a1 = import_html_file(db, FIXTURES / "contracts_sep_26_2014.html", "synthetic_fixture")
    db.commit()
    a2 = import_html_file(db, alt, "synthetic_fixture")
    db.commit()
    assert a2.duplicate_of_article_id == a1.id


# ------------------------------------------------------------ crawler -------
def _client(handler) -> PoliteClient:
    s = get_settings()
    s.request_min_interval_seconds = 0
    s.backoff_base_seconds = 0
    return PoliteClient(s, transport=httpx.MockTransport(handler))


def test_discover_stops_when_access_denied(db):
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(403, text="<H1>Access Denied</H1> errors.edgesuite.net")
    stats = discover(db, 250, 300, client=_client(handler))
    assert stats["blocked"] == 1 and len(calls) == 1  # robots.txt denied -> stop immediately
    page = db.scalar(select(ArchivePage).where(ArchivePage.page_number == 250))
    assert page.crawl_status == "blocked"
    assert db.scalar(select(CrawlError)).error_type == "access_denied"


def test_discover_fetch_resume_and_retry(db, archive_html, sep26_html):
    state = {"n429": 0}

    def handler(req):
        u = str(req.url)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if "Page=300" in u:
            return httpx.Response(200, text=archive_html)
        if "Page=" in u:
            return httpx.Response(200, text="<html><body>no links</body></html>")
        if "606695" in u:
            if state["n429"] == 0:
                state["n429"] += 1
                return httpx.Response(429, headers={"Retry-After": "0"}, text="slow down")
            return httpx.Response(200, text=sep26_html)
        return httpx.Response(404, text="nope")
    client = _client(handler)
    stats = discover(db, 299, 300, client=client)
    assert stats["fetched"] == 1 and stats["empty"] == 1
    assert db.scalar(select(ArchivePage).where(ArchivePage.page_number == 299)).needs_investigation
    assert db.scalar(select(func.count()).select_from(Article)) == 4
    assert db.scalar(select(func.count()).select_from(ArticleUrl)) == 5  # alias URL tracked
    # resume: fetched page not re-requested
    assert discover(db, 299, 300, client=client)["skipped"] == 1
    fstats = fetch(db, client=client)
    assert fstats["fetched"] == 1 and fstats["not_found"] == 3
    art = db.scalar(select(Article).where(Article.external_article_id == 606695))
    assert art.crawl_status == "fetched" and art.raw_html_path and art.content_hash
    # second fetch run only retries failures; fetched article not refetched
    again = fetch(db, client=client)
    assert again["fetched"] == 0


def test_robots_disallow_respected(db):
    def handler(req):
        if str(req.url).endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /News/\n")
        raise AssertionError("disallowed URL requested")
    stats = discover(db, 300, 300, client=_client(handler))
    assert stats["failed"] == 1
    assert db.scalar(select(CrawlError)).error_type == "robots_disallowed"


def test_cache_rows_written(db):
    _ingest_fixtures(db)
    assert db.scalar(select(func.count()).select_from(NormalizationCache)) >= 11


def test_restated_ceiling_counted_once(db, tmp_path):
    """The same $250M multi-award ceiling re-announced a month later (new awardees, same office) is linked,
    kept visible, and excluded from totals via counted_value."""
    html = load("contracts_sep_26_2014.html")
    later = (html.replace("Article/606695/contracts-for-sep-26-2014/", "Article/606800/contracts-for-oct-27-2014/")
                 .replace("Contracts For Sept. 26, 2014", "Contracts For Oct. 27, 2014")
                 .replace("W9126G-14-D-0101", "W9126G-14-D-0201").replace("W9126G-14-D-0102", "W9126G-14-D-0202")
                 .replace("W9126G-14-D-0103", "W9126G-14-D-0203"))
    p = tmp_path / "later.html"
    p.write_text(later, encoding="utf-8")
    ids = [import_html_file(db, FIXTURES / "contracts_sep_26_2014.html", "synthetic_fixture").id]
    db.commit()
    ids.append(import_html_file(db, p, "synthetic_fixture").id)
    db.commit()
    post_fetch_stages(db, ids, force=True)
    ceilings = db.scalars(select(AwardAction).where(AwardAction.announced_value == Decimal("250000000"))
                          .order_by(AwardAction.announcement_date)).all()
    assert len(ceilings) == 2
    first, second = ceilings
    db.refresh(first); db.refresh(second)
    assert first.restates_award_action_id is None and first.counted_value == Decimal("250000000.00")
    assert second.restates_award_action_id == first.id and second.counted_value is None
    from backend.api.analytics_service import overview
    o = overview(db)
    # Evidence-based rule (audit 2026-11-19): every award re-announced with the same contract number and value
    # is counted once; the only repeat still counted is the numbered Raytheon modification (P00012), which adds
    # value. $977,444,082 day total + $25,000,000.
    assert Decimal(o["total_announced_value"]) == Decimal("1002444082.00")


def test_divisions_linked_to_published_parent_and_rolled_up(db):
    """'Raytheon Co., Integrated Defense Systems' stays its own entity, linked to 'Raytheon Co.' as parent
    because the published name says so; the combined view groups it without double counting."""
    _ingest_fixtures(db)
    div = db.scalar(select(Company).where(Company.canonical_name == "Raytheon Co., Integrated Defense Systems"))
    parent = db.scalar(select(Company).where(Company.canonical_name == "Raytheon Co."))
    assert div is not None and parent is not None and div.parent_company_id == parent.id
    assert "Published as" in div.parent_evidence
    # 'L-3 Communications Corp., Integrated Systems L.P.' -> parent 'L-3 Communications Corp.'
    l3 = db.scalar(select(Company).where(Company.canonical_name.like("L-3 Communications Corp., %")))
    assert l3.parent_company_id is not None
    # a 'doing business as' name is the same entity, never a division
    from backend.services.normalizer import _DIVISION_RE, _NOT_DIVISION_RE
    m = _DIVISION_RE.match("PepsiCo Beverage Sales LLC, doing business as Pepsi Bottling Group")
    assert m and _NOT_DIVISION_RE.match(m.group("division"))
    from backend.api.analytics_service import top_contractors
    rolled = {r["canonical_name"]: r for r in top_contractors(db, limit=50, rollup=True)}
    assert "Raytheon Co." in rolled and "Raytheon Co., Integrated Defense Systems" not in rolled
    assert Decimal(rolled["Raytheon Co."]["direct_announced_value"]) == Decimal("25000000.00")
