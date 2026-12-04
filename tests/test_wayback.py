"""Internet Archive mode (mock transport; no real requests)."""
from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from backend.config import get_settings
from backend.crawler.discovery import discover
from backend.crawler.fetch import fetch
from backend.crawler.wayback import WaybackClient, host_variants
from backend.models import ArchivePage, Article, CrawlError

pytestmark = pytest.mark.db
TS = "20260127052332"


def _client(handler) -> WaybackClient:
    s = get_settings()
    s.request_min_interval_seconds = 0
    s.backoff_base_seconds = 0
    return WaybackClient(s, transport=httpx.MockTransport(handler))


def _router(archive_html, sep26_html, calls):
    def handler(req: httpx.Request):
        u = str(req.url)
        calls.append(u)
        if u == "https://web.archive.org/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /cdx-private/\n")
        if "/web/2026id_/" in u:
            # Wayback redirects to the concrete snapshot
            return httpx.Response(302, headers={"Location": u.replace("/web/2026id_/", f"/web/{TS}id_/")})
        if f"/web/{TS}id_/https://www.war.gov/News/Contracts/?Page=300" in u:
            return httpx.Response(200, text=archive_html)
        if "Article/606695" in u and "www.defense.gov" in u:
            return httpx.Response(200, text=sep26_html)
        if "Article/606694" in u and "www.war.gov" in u:
            # the archive happened to capture an origin error page
            return httpx.Response(403, text="<H1>Access Denied</H1> errors.edgesuite.net")
        return httpx.Response(404, text="Not in archive")
    return handler


def test_host_variants():
    assert host_variants("https://www.war.gov/a/") == ["https://www.war.gov/a/", "https://www.defense.gov/a/"]


def test_wayback_discover_and_fetch_with_provenance(db, archive_html, sep26_html):
    calls: list[str] = []
    client = _client(_router(archive_html, sep26_html, calls))
    stats = discover(db, 300, 300, client=client)
    assert stats["fetched"] == 1 and stats["links"] == 4
    page = db.scalar(select(ArchivePage).where(ArchivePage.page_number == 300))
    assert page.retrieved_via == "wayback" and page.snapshot_timestamp == TS
    assert page.mirror_url.startswith(f"https://web.archive.org/web/{TS}id_/")

    fstats = fetch(db, client=client)
    assert fstats["fetched"] == 1  # 606695 via the defense.gov host variant
    art = db.scalar(select(Article).where(Article.external_article_id == 606695))
    assert art.crawl_status == "fetched" and art.retrieved_via == "wayback"
    assert "www.defense.gov" in art.mirror_url and art.snapshot_timestamp == TS
    # an archived access-denied capture is not parsed and does not stop the stage
    bad = db.scalar(select(Article).where(Article.external_article_id == 606694))
    assert bad.crawl_status in ("failed", "not_found")
    assert fstats["blocked"] == 0
    # nothing was requested from the origin directly
    assert not any(c.startswith("https://www.war.gov") for c in calls)


def test_archive_org_denial_stops_stage(db):
    def handler(req):
        return httpx.Response(403, text="<H1>Access Denied</H1> errors.edgesuite.net")
    stats = discover(db, 1, 5, client=_client(handler))
    assert stats["blocked"] == 1 and stats["attempted"] == 1
    assert db.scalar(select(CrawlError)).error_type == "access_denied"


def test_mismatched_content_encoding_recovers(db, archive_html):
    """Reproduces the page-2 crash: body labelled gzip but stored uncompressed."""
    seen = []

    def handler(req: httpx.Request):
        u = str(req.url)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\n")
        seen.append(req.headers.get("accept-encoding"))
        if req.headers.get("accept-encoding") == "identity":
            return httpx.Response(200, text=archive_html)
        return httpx.Response(200, content=b"<html>not really gzip</html>", headers={"Content-Encoding": "gzip"})
    stats = discover(db, 300, 300, client=_client(handler))
    assert stats["fetched"] == 1 and stats["links"] == 4
    assert seen[-1] == "identity"


def test_persistent_unexpected_error_is_recorded_not_raised(db):
    def handler(req: httpx.Request):
        if str(req.url).endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\n")
        return httpx.Response(200, content=b"garbage", headers={"Content-Encoding": "gzip"})
    stats = discover(db, 1, 2, client=_client(handler))  # must not raise
    assert stats["failed"] == 2
    assert db.scalar(select(CrawlError)).error_type == "decoding"


def test_slow_trickling_response_times_out_instead_of_hanging(db):
    import time as _t

    class Trickle(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(1000):
                _t.sleep(0.01)
                yield b"x"

    def handler(req: httpx.Request):
        if str(req.url).endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\n")
        return httpx.Response(200, stream=Trickle())
    s = get_settings()
    old = s.request_total_timeout_seconds
    s.request_total_timeout_seconds = 0.05
    s.max_retries = 1
    try:
        t0 = _t.monotonic()
        stats = discover(db, 7, 7, client=_client(handler))
        assert stats["failed"] == 1 and _t.monotonic() - t0 < 5
        assert db.scalar(select(CrawlError)).error_type == "timeout"
    finally:
        s.request_total_timeout_seconds, s.max_retries = old, 4


def test_backfill_fills_date_gap_from_listing_snapshots(db):
    """Two announcements 3 weeks apart -> one gap. The capture index lists snapshots of the main listing page;
    the snapshot lists announcements inside and outside the gap plus a non-announcement. Only verified
    announcements dated inside the gap are queued, and no article-prefix scan is issued."""
    import json as _json
    from datetime import date as _d
    from backend.crawler.backfill import backfill, find_gaps
    from backend.crawler.discovery import upsert_article_link
    from backend.parsers.archive import DiscoveredLink
    for ext, slug, d in ((5001, "contracts-for-sept-2-2025", _d(2025, 9, 2)), (5100, "contracts-for-sept-24-2025", _d(2025, 9, 24))):
        upsert_article_link(db, DiscoveredLink(f"https://www.war.gov/News/Contracts/Contract/Article/{ext}/{slug}/",
                                               ext, slug, None, d, True, "test"), 1)
    db.commit()
    assert find_gaps(db) == [(_d(2025, 9, 3), _d(2025, 9, 23))]
    listing = """<html><body>
      <a href="/News/Contracts/Contract/Article/5050/contracts-for-sept-10-2025/">Contracts for Sept. 10, 2025</a>
      <a href="/News/Contracts/Contract/Article/5060/contracts-for-sept-11-2025/">Contracts for Sept. 11, 2025</a>
      <a href="/News/Contracts/Contract/Article/5070/statement-on-contracts/">Statement on contracts</a>
      <a href="/News/Contracts/Contract/Article/5100/contracts-for-sept-24-2025/">Contracts for Sept. 24, 2025</a>
    </body></html>"""
    calls = []

    def handler(req: httpx.Request):
        u = str(req.url)
        calls.append(u)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\n")
        if "/cdx/search/cdx" in u:
            assert "matchType=prefix" not in u
            if "www.war.gov" in u and "Page" not in u:
                return httpx.Response(200, text=_json.dumps([["timestamp", "statuscode"], ["20250925120000", "200"]]))
            return httpx.Response(200, text="[]")
        if "/web/20250925120000id_/https://www.war.gov/News/Contracts/" in u:
            return httpx.Response(200, text=listing)
        return httpx.Response(404, text="nope")
    stats = backfill(db, client=_client(handler).inner)
    # one interior gap plus the tail (newest announcement -> yesterday)
    assert stats["gaps"] == 2 and stats["snapshots"] >= 1 and stats["new_articles"] == 2
    ids = set(db.scalars(select(Article.external_article_id)))
    assert {5050, 5060} <= ids and 5070 not in ids


def test_empty_archived_copy_is_retried_by_publication_date_not_accepted(db, sep26_html):
    """Audit 2026-11-19: two archived copies were empty page frames yet stored as fetched.
    An empty copy now triggers a retry with the copy nearest the publication date; if that is also empty
    the article is marked 'incomplete' and logged, never stored as complete."""
    from datetime import date as _d
    from backend.crawler.discovery import upsert_article_link
    from backend.parsers.archive import DiscoveredLink
    empty = '<html><body><div class="body"></div></body></html>'
    for ext, d in ((606695, _d(2014, 9, 26)), (606696, _d(2014, 9, 29))):
        upsert_article_link(db, DiscoveredLink(f"https://www.war.gov/News/Contracts/Contract/Article/{ext}/contracts-for-x/",
                                               ext, "contracts-for-x", None, d, True, "test"), 1)
    db.commit()
    seen = []

    def handler(req: httpx.Request):
        u = str(req.url)
        seen.append(u)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\n")
        if "/web/20140926id_/" in u and "606695" in u:
            return httpx.Response(200, text=sep26_html)       # good copy near publication
        if "606695" in u or "606696" in u:
            return httpx.Response(200, text=empty)            # default copy is empty
        return httpx.Response(404, text="nope")
    stats = fetch(db, client=_client(handler))
    good = db.scalar(select(Article).where(Article.external_article_id == 606695))
    bad = db.scalar(select(Article).where(Article.external_article_id == 606696))
    assert good.crawl_status == "fetched" and good.raw_html_path
    assert bad.crawl_status == "incomplete" and bad.raw_html_path is None
    assert stats["fetched"] == 1 and stats["incomplete"] == 1
    assert db.scalar(select(CrawlError).where(CrawlError.error_type == "incomplete_capture")) is not None
