"""JOB C - SEGMENT: stored HTML -> agency sections and candidate award blocks (offline)."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import PARSER_VERSION
from backend.models import Article, Segment
from backend.parsers.article import parse_article_html
from backend.parsers.segment import segment_blocks
from backend.services.runs import tracked_run
from backend.services.storage import read_html


def segment_article(session: Session, art: Article) -> int:
    html = read_html(art.raw_html_path)
    parsed = parse_article_html(html, art.canonical_url)
    blocks = segment_blocks(parsed.blocks)
    session.execute(delete(Segment).where(Segment.article_id == art.id))
    for b in blocks:
        session.add(Segment(
            article_id=art.id, block_order=b.block_order, original_agency_heading=b.agency_heading,
            raw_text=b.raw_text, paragraph_start=b.paragraph_start, paragraph_end=b.paragraph_end,
            paragraph_count=len(b.paragraphs), block_hash=b.hash, segment_type=b.segment_type,
            confidence=b.confidence, segmentation_notes="; ".join(b.notes) or None, parser_version=PARSER_VERSION,
        ))
    art.parse_status = "segmented"
    art.parser_version = PARSER_VERSION
    return len(blocks)


def segment(session: Session, all_: bool = True, force: bool = False, article_ids: list[int] | None = None) -> dict:
    with tracked_run(session, "segment") as (run, stats):
        stats.update(articles=0, blocks=0, failed=0)
        q = select(Article).where(Article.crawl_status == "fetched", Article.raw_html_path.is_not(None),
                                  Article.parse_status != "not_contract")
        if article_ids:
            q = q.where(Article.id.in_(article_ids))
        elif not force:
            q = q.where((Article.parse_status == "pending") | (Article.parser_version != PARSER_VERSION))
        for art in session.scalars(q.order_by(Article.id)).all():
            try:
                stats["blocks"] += segment_article(session, art)
                stats["articles"] += 1
                session.commit()
            except Exception as e:  # keep going; record failure on the article
                session.rollback()
                art = session.get(Article, art.id)
                art.parse_status, art.parse_error = "failed", f"segment: {type(e).__name__}: {e}"
                stats["failed"] += 1
                session.commit()
        if stats["failed"]:
            run.status = "partial"
    return stats
