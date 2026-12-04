"""JOB A - DISCOVER: archive pages -> article URLs (persisted before fetching)."""
from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.crawler.http import AccessBlocked, FetchError, NotFound, PoliteClient
from backend.crawler.wayback import make_client
from backend.models import ArchivePage, Article, ArticleUrl
from backend.parsers.archive import DiscoveredLink, canonical_article_url, parse_archive_page
from backend.services.runs import now, record_error, resolve_error, tracked_run
from backend.services.storage import save_html

log = logging.getLogger("discover")


def upsert_article_link(session: Session, link: DiscoveredLink, page_number: int | None,
                        source_kind: str = "live") -> tuple[Article, bool]:
    """Create or find the article for a discovered link; record the URL alias. Returns (article, created)."""
    s = get_settings()
    art = session.scalar(select(Article).where(Article.external_article_id == link.external_article_id))
    created = False
    if art is None:
        canon = canonical_article_url(s.source_base_url, link.external_article_id, link.slug)
        art = session.scalar(select(Article).where(Article.canonical_url == canon))
    if art is None:
        art = Article(
            external_article_id=link.external_article_id,
            canonical_url=canonical_article_url(s.source_base_url, link.external_article_id, link.slug),
            title=link.title, announcement_date=link.announcement_date, crawl_status="discovered",
            parse_status="pending", source_kind=source_kind, is_synthetic=source_kind == "synthetic_fixture",
        )
        session.add(art)
        session.flush()
        created = True
    else:
        if not art.title and link.title:
            art.title = link.title
        if not art.announcement_date and link.announcement_date:
            art.announcement_date = link.announcement_date
    for u in [link.url, *link.alias_urls]:
        if not session.scalar(select(ArticleUrl).where(ArticleUrl.discovered_url == u)):
            session.add(ArticleUrl(article_id=art.id, discovered_url=u, source_page_number=page_number,
                                   listed_title=link.title, listed_date=link.announcement_date))
            session.flush()
    return art, created


def record_provenance(row, res) -> None:
    """Store how a page/article was retrieved (live origin vs. Internet Archive snapshot)."""
    row.retrieved_via = getattr(res, "retrieved_via", "live")
    row.mirror_url = getattr(res, "mirror_url", None)
    row.snapshot_timestamp = getattr(res, "snapshot_timestamp", None)


def process_archive_html(session: Session, page: ArchivePage, html: str, status: int | None = 200) -> dict:
    path, h = save_html("archive", f"page_{page.page_number:05d}", html)
    result = parse_archive_page(html, page.source_url)
    new = 0
    for link in result.links:
        _, created = upsert_article_link(session, link, page.page_number)
        new += int(created)
    page.fetched_at = now()
    page.http_status = status
    page.raw_html_path, page.content_hash = path, h
    page.discovered_article_count = len(result.links)
    page.earliest_date, page.latest_date = result.earliest, result.latest
    if not result.links:
        page.crawl_status = "empty"
        page.needs_investigation = True
        page.error_message = "No contract announcement links found; structure may have changed. Investigate."
    else:
        page.crawl_status = "fetched"
        page.needs_investigation = False
        page.error_message = None
    return {"links": len(result.links), "new_articles": new, "rejected": len(result.rejected)}


def discover(session: Session, start: int, end: int, resume: bool = True, client: PoliteClient | None = None,
             source: str | None = None) -> dict:
    s = get_settings()
    own = client is None
    client = client or make_client(source, s)
    with tracked_run(session, "discover") as (run, stats):
        stats.update(attempted=0, fetched=0, empty=0, failed=0, blocked=0, skipped=0, links=0, new_articles=0)
        consecutive_blocks = 0
        # Register every page in scope up front so coverage reporting shows what is still pending.
        existing = set(session.scalars(select(ArchivePage.page_number).where(ArchivePage.page_number.between(start, end))))
        for n in range(start, end + 1):
            if n not in existing:
                session.add(ArchivePage(page_number=n, source_url=s.archive_url_template.format(page=n), crawl_status="pending"))
        session.commit()
        try:
            for n in range(start, end + 1):
                url = s.archive_url_template.format(page=n)
                page = session.scalar(select(ArchivePage).where(ArchivePage.page_number == n))
                if page is None:
                    page = ArchivePage(page_number=n, source_url=url, crawl_status="pending")
                    session.add(page)
                    session.flush()
                if resume and page.crawl_status == "fetched":
                    stats["skipped"] += 1
                    continue
                stats["attempted"] += 1
                page.attempts += 1
                try:
                    res = client.get(url)
                except AccessBlocked as e:
                    page.crawl_status, page.error_message, page.http_status = "blocked", str(e), e.status
                    record_error(session, url, "discover", e.error_type, str(e), e.status)
                    stats["blocked"] += 1
                    consecutive_blocks += 1
                    session.commit()
                    if consecutive_blocks >= s.max_consecutive_blocks or "robots.txt" in str(e):
                        run.status = "blocked"
                        run.message = (f"Stopped: source denied automated access ({e}). Completed work preserved; "
                                       f"no bypass attempted.")
                        break
                    continue
                except NotFound as e:
                    page.crawl_status, page.error_message, page.http_status = "failed", str(e), e.status
                    record_error(session, url, "discover", e.error_type, str(e), e.status)
                    stats["failed"] += 1
                    session.commit()
                    continue
                except FetchError as e:
                    page.crawl_status, page.error_message, page.http_status = "failed", str(e), e.status
                    record_error(session, url, "discover", e.error_type, str(e), e.status)
                    stats["failed"] += 1
                    session.commit()
                    continue
                except Exception as e:  # never let one page crash the stage
                    log.exception("unexpected error on page %d", n)
                    page.crawl_status, page.error_message = "failed", f"{type(e).__name__}: {e}"
                    record_error(session, url, "discover", "unexpected", page.error_message)
                    stats["failed"] += 1
                    session.commit()
                    continue
                consecutive_blocks = 0
                record_provenance(page, res)
                r = process_archive_html(session, page, res.text, res.status)
                resolve_error(session, url, "discover")
                stats["links"] += r["links"]
                stats["new_articles"] += r["new_articles"]
                stats["fetched" if page.crawl_status == "fetched" else "empty"] += 1
                session.commit()
                log.info("page %d: %d links (%d new)", n, r["links"], r["new_articles"])
        finally:
            if own:
                client.close()
        if run.status == "running" and (stats["failed"] or stats["empty"]):
            run.status = "partial"
    return stats


def audit_gaps(session: Session, max_id_gap: int = 3, max_day_gap: int = 4) -> list[dict]:
    """Report unexpected jumps in article IDs and announcement dates (report only)."""
    arts = session.scalars(select(Article).where(Article.external_article_id.is_not(None))
                           .order_by(Article.announcement_date, Article.external_article_id)).all()
    issues = []
    prev = None
    for a in arts:
        if prev is not None and a.announcement_date and prev.announcement_date:
            day_gap = (a.announcement_date - prev.announcement_date).days
            id_gap = (a.external_article_id or 0) - (prev.external_article_id or 0)
            # weekends/holidays are normal: only flag gaps beyond a long weekend
            if day_gap > max_day_gap:
                issues.append({"type": "date_gap", "from": str(prev.announcement_date), "to": str(a.announcement_date),
                               "days": day_gap, "from_id": prev.external_article_id, "to_id": a.external_article_id})
            if abs(id_gap) > max_id_gap:
                issues.append({"type": "id_jump", "from_id": prev.external_article_id, "to_id": a.external_article_id,
                               "gap": id_gap, "date": str(a.announcement_date)})
            if day_gap == 0:
                issues.append({"type": "same_date", "date": str(a.announcement_date),
                               "ids": [prev.external_article_id, a.external_article_id]})
        prev = a
    return issues


def _weekday(d: date) -> bool:
    return d.weekday() < 5
