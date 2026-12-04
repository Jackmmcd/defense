"""Fill date gaps left by stitched archive listing pages.

Listing pages ("?Page=N") were archived on different dates and the site's pagination shifts as new
announcements appear, so stitching snapshots together can skip whole months. The main contracts
listing (which always shows the newest announcements) was archived frequently, though. For each
gap this:

1. asks the Internet Archive capture index (CDX) for the capture dates of ONE listing URL in the
   gap window - an exact-URL lookup, which is fast (a prefix scan over all articles times out);
2. downloads roughly one archived snapshot per week across the gap (each lists ~2 weeks of
   announcements) and records every verified daily announcement dated inside the gap;
3. repeats with page 2 and page 3 snapshots for whatever holes remain.

Articles are queued for the normal `fetch` stage. All requests use the polite client
(honest User-Agent, robots.txt, <= 1 request/second, backoff).
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.crawler.discovery import upsert_article_link
from backend.crawler.http import FetchError, NotFound, PoliteClient
from backend.crawler.wayback import WaybackClient
from backend.models import Article
from backend.parsers.archive import parse_archive_page
from backend.services.runs import record_error, tracked_run

log = logging.getLogger("backfill")

CDX_URL = "https://web.archive.org/cdx/search/cdx"
LISTING_HOSTS = ("www.war.gov", "www.defense.gov")
PAGE_SUFFIXES = ("", "?Page=2", "?Page=3")
DAYS_PER_PAGE = 14          # ~10 announcements per listing page
SNAPSHOT_SPACING_DAYS = 7   # half a page: consecutive snapshots overlap


def find_gaps(session: Session, min_days: int = 5, since: date | None = None, until: date | None = None,
              include_tail: bool = False) -> list[tuple[date, date]]:
    """Runs of more than `min_days` calendar days with no announcement (weekends/holidays are shorter).
    With include_tail, the period from the newest announcement up to yesterday also counts as a gap."""
    q = select(Article.announcement_date).where(Article.announcement_date.is_not(None)).distinct()
    dates = sorted(d for (d,) in session.execute(q))
    if since:
        dates = [d for d in dates if d >= since]
    if until:
        dates = [d for d in dates if d <= until]
    gaps = [(a + timedelta(days=1), b - timedelta(days=1)) for a, b in zip(dates, dates[1:]) if (b - a).days > min_days]
    yesterday = date.today() - timedelta(days=1)
    if include_tail and dates and (yesterday - dates[-1]).days > 3:
        gaps.append((dates[-1] + timedelta(days=1), yesterday))
    return gaps


def cdx_capture_url(listing: str, start: date, end: date) -> str:
    params = {"url": listing, "output": "json", "fl": "timestamp,statuscode", "filter": "statuscode:200",
              "collapse": "timestamp:8",   # at most one capture per day
              "from": start.strftime("%Y%m%d"), "to": end.strftime("%Y%m%d")}
    return f"{CDX_URL}?{urlencode(params)}"


def parse_timestamps(text: str) -> list[str]:
    """Capture timestamps from a CDX JSON response; ValueError on a non-JSON page (archive overloaded)."""
    data = json.loads(text) if text.strip() else []
    if not data:
        return []
    i = data[0].index("timestamp")
    return [row[i] for row in data[1:]]


def choose_spaced(timestamps: list[str], spacing_days: int) -> list[str]:
    chosen: list[str] = []
    last: datetime | None = None
    for ts in sorted(timestamps):
        t = datetime.strptime(ts[:8], "%Y%m%d")
        if last is None or (t - last).days >= spacing_days:
            chosen.append(ts)
            last = t
    if timestamps and sorted(timestamps)[-1] not in chosen:
        chosen.append(sorted(timestamps)[-1])
    return chosen


def backfill(session: Session, min_days: int = 5, since: date | None = None,
             client: PoliteClient | None = None) -> dict:
    s = get_settings()
    inner = client or PoliteClient(s)
    wb = WaybackClient(s, inner=inner)
    with tracked_run(session, "backfill") as (run, stats):
        gaps = find_gaps(session, min_days, since, include_tail=True)
        stats.update(gaps=len(gaps), index_queries=0, snapshots=0, links_in_gap=0, new_articles=0, errors=0)
        log.info("found %d date gaps", len(gaps))
        try:
            for g_start, g_end in gaps:
                for page_no, suffix in enumerate(PAGE_SUFFIXES, start=1):
                    # holes still open inside this gap after earlier passes
                    holes = find_gaps(session, min_days, g_start - timedelta(days=1), g_end + timedelta(days=1),
                                      include_tail=True)
                    holes = [(max(a, g_start), min(b, g_end)) for a, b in holes if b >= g_start and a <= g_end]
                    if not holes:
                        break
                    for h_start, h_end in holes:
                        # page N shows announcements ~ (N-1)*14 .. N*14 days before the capture date
                        w_start = h_start + timedelta(days=(page_no - 1) * DAYS_PER_PAGE)
                        w_end = min(h_end + timedelta(days=page_no * DAYS_PER_PAGE + 7), date.today())
                        for host in LISTING_HOSTS:
                            listing = f"{host}/News/Contracts/{suffix}"
                            q = cdx_capture_url(listing, w_start, w_end)
                            stats["index_queries"] += 1
                            try:
                                stamps = parse_timestamps(inner.get(q).text)
                            except (FetchError, ValueError) as e:
                                stats["errors"] += 1
                                record_error(session, q, "backfill", getattr(e, "error_type", "parse"), str(e)[:500])
                                session.commit()
                                continue
                            for ts in choose_spaced(stamps, SNAPSHOT_SPACING_DAYS):
                                original = f"https://{listing}"
                                try:
                                    res = wb.get(original, timestamp=ts)
                                except NotFound:
                                    continue
                                except FetchError as e:
                                    stats["errors"] += 1
                                    record_error(session, wb.mirror_url(original, ts), "backfill", e.error_type, str(e)[:500])
                                    session.commit()
                                    continue
                                stats["snapshots"] += 1
                                for link in parse_archive_page(res.text, original).links:
                                    if link.announcement_date and h_start <= link.announcement_date <= h_end:
                                        stats["links_in_gap"] += 1
                                        _, created = upsert_article_link(session, link, None)
                                        stats["new_articles"] += int(created)
                                session.commit()
                            log.info("gap %s..%s page %d %s: %d captures, %d new articles so far",
                                     h_start, h_end, page_no, host, len(stamps), stats["new_articles"])
        finally:
            if client is None:
                inner.close()
        if stats["errors"]:
            run.status = "partial"
    return stats


LISTING_VARIANTS = (
    "www.war.gov/News/Contracts/", "war.gov/News/Contracts/", "www.war.gov/News/Contracts/?Page=1",
    "www.war.gov/News/Contracts/?Page=2", "www.defense.gov/News/Contracts/", "defense.gov/News/Contracts/",
    "www.defense.gov/News/Contracts/?Page=2", "www.war.gov/News/Contracts", "www.defense.gov/News/Contracts",
)


def capture_counts(start: date, end: date, client: PoliteClient | None = None) -> list[tuple[str, int, str | None, str | None]]:
    """How many 200-status captures of each listing-URL variant exist between start and end (one per day).
    Diagnostic only: exact-URL index lookups, no snapshots downloaded."""
    inner = client or PoliteClient(get_settings())
    out = []
    try:
        for v in LISTING_VARIANTS:
            try:
                stamps = parse_timestamps(inner.get(cdx_capture_url(v, start, end)).text)
            except (FetchError, ValueError) as e:
                out.append((f"{v}  (lookup failed: {type(e).__name__})", 0, None, None))
                continue
            out.append((v, len(stamps), stamps[0][:8] if stamps else None, stamps[-1][:8] if stamps else None))
    finally:
        if client is None:
            inner.close()
    return out
