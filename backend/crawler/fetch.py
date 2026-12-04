"""JOB B - FETCH: download and preserve original article HTML; offline import."""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.config import PARSER_VERSION, get_settings
from backend.crawler.discovery import record_provenance, upsert_article_link
from backend.crawler.http import AccessBlocked, FetchError, NotFound, PoliteClient
from backend.crawler.wayback import make_client
from backend.models import Article
from backend.parsers.archive import ARTICLE_PATH_RE, DiscoveredLink
from backend.parsers.article import parse_article_html
from backend.parsers.text_utils import sha256
from backend.services.runs import now, record_error, resolve_error, tracked_run
from backend.services.storage import save_html

log = logging.getLogger("fetch")


def has_announcement_content(html: str) -> bool:
    """True when the page body contains contract-announcement text (dollar amounts or award language)."""
    from backend.audit.independent import body_text
    t = body_text(html)
    return ("$" in t or "awarded" in t or "contracting activity" in t) and len(t.strip()) > 200


def store_article_html(session: Session, art: Article, html: str, status: int | None = 200) -> None:
    key = str(art.external_article_id or art.id)
    path, h = save_html("articles", key, html)
    parsed = parse_article_html(html, art.canonical_url)
    art.raw_html_path, art.content_hash = path, h
    art.raw_text = parsed.body_text
    art.body_hash = sha256(parsed.body_text) if parsed.body_text else None
    art.title = parsed.title or art.title
    art.announcement_date = parsed.announcement_date or art.announcement_date
    art.fetched_at, art.http_status = now(), status
    art.crawl_status = "fetched"
    art.parser_version = PARSER_VERSION
    art.parse_error = None
    if not parsed.is_contract_announcement:
        art.parse_status = "not_contract"
        art.parse_error = "Page could not be verified as a daily contract announcement."
    else:
        art.parse_status = "pending"
    # identical body under a different article id/url -> duplicate content
    if art.body_hash:
        dup = session.scalar(select(Article).where(Article.body_hash == art.body_hash, Article.id != art.id)
                             .order_by(Article.id))
        art.duplicate_of_article_id = dup.id if dup else None


def _get_any(client, art: Article):
    """Try the canonical URL, then every discovered alias (archives key captures by exact URL)."""
    urls = [art.canonical_url] + [u.discovered_url for u in art.urls if u.discovered_url != art.canonical_url]
    last: NotFound | None = None
    for u in urls:
        try:
            return client.get(u)
        except NotFound as e:
            last = e
    raise last or NotFound(art.canonical_url)


def fetch(session: Session, resume: bool = True, limit: int | None = None, article_ids: list[int] | None = None,
          client: PoliteClient | None = None, source: str | None = None) -> dict:
    s = get_settings()
    own = client is None
    client = client or make_client(source, s)
    with tracked_run(session, "fetch") as (run, stats):
        stats.update(attempted=0, fetched=0, failed=0, not_found=0, blocked=0, not_contract=0)
        q = select(Article).where(Article.source_kind == "live")
        if article_ids:
            q = select(Article).where(Article.id.in_(article_ids))
        elif resume:
            q = q.where(or_(Article.crawl_status.in_(["discovered", "failed", "blocked", "incomplete"]), Article.raw_html_path.is_(None)))
        q = q.order_by(Article.announcement_date.desc().nulls_last(), Article.id)
        if limit:
            q = q.limit(limit)
        consecutive = 0
        try:
            for art in session.scalars(q).all():
                stats["attempted"] += 1
                art.fetch_attempts += 1
                try:
                    res = _get_any(client, art)
                except AccessBlocked as e:
                    art.crawl_status = "blocked"
                    record_error(session, art.canonical_url, "fetch", e.error_type, str(e), e.status)
                    stats["blocked"] += 1
                    consecutive += 1
                    session.commit()
                    if consecutive >= s.max_consecutive_blocks or "robots.txt" in str(e):
                        run.status, run.message = "blocked", f"Stopped: source denied automated access ({e})."
                        break
                    continue
                except NotFound as e:
                    art.crawl_status = "not_found"
                    record_error(session, art.canonical_url, "fetch", e.error_type, str(e), e.status)
                    stats["not_found"] += 1
                    session.commit()
                    continue
                except FetchError as e:
                    art.crawl_status = "failed"
                    record_error(session, art.canonical_url, "fetch", e.error_type, str(e), e.status)
                    stats["failed"] += 1
                    session.commit()
                    continue
                except Exception as e:  # never let one article crash the stage
                    log.exception("unexpected error fetching article %s", art.id)
                    art.crawl_status = "failed"
                    record_error(session, art.canonical_url, "fetch", "unexpected", f"{type(e).__name__}: {e}")
                    stats["failed"] += 1
                    session.commit()
                    continue
                consecutive = 0
                if not has_announcement_content(res.text):
                    # An archived copy can be an empty page frame (audit 2026-11-19: two such copies had been
                    # stored as successful). Try the copy archived closest to the publication date instead.
                    retry = None
                    if hasattr(client, "mirror_url") and art.announcement_date:
                        try:
                            retry = client.get(art.canonical_url, timestamp=art.announcement_date.strftime("%Y%m%d"))
                        except FetchError:
                            retry = None
                    if retry is not None and has_announcement_content(retry.text):
                        res = retry
                    else:
                        art.crawl_status = "incomplete"
                        record_error(session, art.canonical_url, "fetch", "incomplete_capture",
                                     "Downloaded page has no announcement text (empty archived copy).", res.status)
                        stats["incomplete"] = stats.get("incomplete", 0) + 1
                        session.commit()
                        continue
                record_provenance(art, res)
                store_article_html(session, art, res.text, res.status)
                resolve_error(session, art.canonical_url, "fetch")
                stats["fetched"] += 1
                stats["not_contract"] += int(art.parse_status == "not_contract")
                session.commit()
        finally:
            if own:
                client.close()
        if run.status == "running" and (stats["failed"] or stats["not_found"]):
            run.status = "partial"
    return stats


def import_html_file(session: Session, path: Path, source_kind: str = "imported_file", url: str | None = None) -> Article:
    """Import a locally saved article page (e.g. saved from a browser) without any web request."""
    html = path.read_text(encoding="utf-8", errors="replace")
    parsed = parse_article_html(html, url)
    canon = url or parsed.canonical_url
    if not canon:
        raise ValueError(f"{path}: no canonical URL found; pass --url")
    m = ARTICLE_PATH_RE.search(canon)
    if not m:
        raise ValueError(f"{path}: URL {canon} is not a contract article URL")
    link = DiscoveredLink(canon if canon.endswith("/") else canon + "/", int(m.group(1)), (m.group(2) or "").strip("/") or None,
                          parsed.title, parsed.announcement_date, True, "import")
    art, _ = upsert_article_link(session, link, None, source_kind)
    if source_kind == "synthetic_fixture":
        art.is_synthetic = True
    art.source_kind = source_kind
    art.retrieved_via = source_kind
    store_article_html(session, art, html, None)
    session.flush()
    return art
