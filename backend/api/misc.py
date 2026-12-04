"""Health, articles, reference dimensions, analytics and ingestion status."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from backend.api import analytics_service as an
from backend.classification.classifier import load_rules
from backend.config import PARSER_VERSION
from backend.db import get_db
from backend.models import (
    Agency, ArchivePage, Article, AwardAction, Category, CrawlError, PipelineRun, ReviewItem, Segment,
)
from backend.schemas.api import AgencyOut, CategoryOut, Page
from backend.services.storage import read_html

router = APIRouter(tags=["meta"])


@router.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    synthetic = db.scalar(select(func.count()).select_from(Article).where(Article.is_synthetic.is_(True)))
    return {"status": "ok", "parser_version": PARSER_VERSION, "database": "ok",
            "contains_synthetic_data": bool(synthetic)}


# ---------------------------------------------------------------- articles --
@router.get("/api/articles", tags=["articles"])
def list_articles(crawl_status: str | None = None, parse_status: str | None = None, q: str | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    base = select(Article)
    if crawl_status:
        base = base.where(Article.crawl_status == crawl_status)
    if parse_status:
        base = base.where(Article.parse_status == parse_status)
    if q:
        base = base.where(Article.title.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    counts = dict(db.execute(select(AwardAction.article_id, func.count()).group_by(AwardAction.article_id)).all())
    rows = db.scalars(base.order_by(Article.announcement_date.desc().nulls_last(), Article.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    items = [{"id": a.id, "external_article_id": a.external_article_id, "title": a.title,
              "announcement_date": a.announcement_date, "canonical_url": a.canonical_url, "crawl_status": a.crawl_status,
              "parse_status": a.parse_status, "parse_error": a.parse_error, "award_count": counts.get(a.id, 0),
              "is_synthetic": a.is_synthetic, "duplicate_of_article_id": a.duplicate_of_article_id,
              "fetched_at": a.fetched_at} for a in rows]
    return Page(items=items, total=total or 0, page=page, page_size=page_size)


@router.get("/api/articles/{article_id}", tags=["articles"])
def article_detail(article_id: int, db: Session = Depends(get_db)):
    a = db.scalar(select(Article).where(Article.id == article_id).options(selectinload(Article.urls)))
    if a is None:
        raise HTTPException(404, "article not found")
    segs = db.scalars(select(Segment).where(Segment.article_id == a.id).order_by(Segment.block_order)).all()
    awards = db.execute(select(AwardAction.id, AwardAction.segment_id, AwardAction.action_order, AwardAction.action_type,
                               AwardAction.announced_value, AwardAction.review_status)
                        .where(AwardAction.article_id == a.id).order_by(AwardAction.action_order)).all()
    return {
        "article": {c.name: getattr(a, c.name) for c in Article.__table__.columns},
        "urls": [{"url": u.discovered_url, "source_page_number": u.source_page_number, "listed_title": u.listed_title}
                 for u in a.urls],
        "segments": [{"id": s.id, "block_order": s.block_order, "agency_heading": s.original_agency_heading,
                      "segment_type": s.segment_type, "confidence": s.confidence, "raw_text": s.raw_text,
                      "notes": s.segmentation_notes, "paragraphs": [s.paragraph_start, s.paragraph_end]} for s in segs],
        "awards": [dict(r._mapping) for r in awards],
    }


@router.get("/api/articles/{article_id}/html", response_class=HTMLResponse, tags=["articles"])
def article_html(article_id: int, db: Session = Depends(get_db)):
    """The preserved original HTML (served as text to avoid executing scripts)."""
    a = db.get(Article, article_id)
    if a is None or not a.raw_html_path:
        raise HTTPException(404, "no stored HTML")
    return HTMLResponse(read_html(a.raw_html_path), headers={"Content-Type": "text/plain; charset=utf-8"})


# ---------------------------------------------------------------- reference --
@router.get("/api/agencies", response_model=list[AgencyOut], tags=["reference"])
def agencies(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(AwardAction.agency_id, func.count()).where(AwardAction.published_at.is_not(None))
                             .group_by(AwardAction.agency_id)).all())
    return [AgencyOut(id=a.id, canonical_name=a.canonical_name, abbreviation=a.abbreviation, agency_type=a.agency_type,
                      award_count=counts.get(a.id, 0))
            for a in db.scalars(select(Agency).order_by(Agency.canonical_name))]


@router.get("/api/categories", response_model=list[CategoryOut], tags=["reference"])
def categories(db: Session = Depends(get_db)):
    c1 = dict(db.execute(select(AwardAction.category_id, func.count()).where(AwardAction.published_at.is_not(None))
                         .group_by(AwardAction.category_id)).all())
    c2 = dict(db.execute(select(AwardAction.subcategory_id, func.count()).where(AwardAction.published_at.is_not(None))
                         .group_by(AwardAction.subcategory_id)).all())
    return [CategoryOut(id=c.id, name=c.name, parent_category_id=c.parent_category_id,
                        taxonomy_version=c.taxonomy_version, level=c.level,
                        award_count=c1.get(c.id, 0) + c2.get(c.id, 0))
            for c in db.scalars(select(Category).where(Category.taxonomy_version == load_rules().taxonomy_version)
                                .order_by(Category.parent_category_id.nulls_first(), Category.name))]


# ---------------------------------------------------------------- analytics --
@router.get("/api/analytics/overview", tags=["analytics"])
def analytics_overview(db: Session = Depends(get_db)):
    return an.overview(db)


@router.get("/api/analytics/methodology", tags=["analytics"])
def methodology():
    return an.METHODOLOGY


@router.get("/api/analytics/timeseries", tags=["analytics"])
def analytics_timeseries(interval: str = "year", group_by: str | None = Query(None, pattern="^(agency|category|action_type|contract_type)$"),
                         agency_id: int | None = None, category_id: int | None = None, db: Session = Depends(get_db)):
    return {"interval": interval, "group_by": group_by,
            "rows": an.timeseries(db, interval, group_by, agency_id, category_id),
            "methodology": an.METHODOLOGY}


@router.get("/api/analytics/contractors", tags=["analytics"])
def analytics_contractors(measure: str = "direct_announced_value", limit: int = Query(25, le=200),
                          category_id: int | None = None, agency_id: int | None = None,
                          rollup: bool = Query(False, description="group divisions and name families under their parent"),
                          db: Session = Depends(get_db)):
    return {"measure": measure, "rollup": rollup,
            "rows": an.top_contractors(db, measure, limit, category_id, agency_id, rollup),
            "methodology": an.METHODOLOGY}


@router.get("/api/analytics/categories", tags=["analytics"])
def analytics_categories(db: Session = Depends(get_db)):
    return {"rows": an.breakdown(db, "category"), "concentration": an.category_concentration(db),
            "methodology": an.METHODOLOGY}


@router.get("/api/analytics/breakdown", tags=["analytics"])
def analytics_breakdown(dimension: str = Query("agency", pattern="^(agency|category|contract_type|action_type|value_type|bid_count)$"),
                        db: Session = Depends(get_db)):
    return {"dimension": dimension, "rows": an.breakdown(db, dimension)}


# ---------------------------------------------------------------- ingestion --
@router.get("/api/ingestion/status", tags=["ingestion"])
def ingestion_status(db: Session = Depends(get_db)):
    def grouped(col):
        return {k: v for k, v in db.execute(select(col, func.count()).group_by(col)).all()}
    pages = db.scalars(select(ArchivePage).order_by(ArchivePage.page_number)).all()
    last_success = db.scalar(select(func.max(PipelineRun.finished_at)).where(PipelineRun.status == "success",
                                                                            PipelineRun.stage == "publish"))
    runs = db.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(30)).all()
    errors = db.scalars(select(CrawlError).order_by(CrawlError.last_attempted_at.desc()).limit(200)).all()
    parse_failures = db.scalars(select(Article).where(Article.parse_status.in_(["failed", "not_contract"])).limit(200)).all()
    review = {f"{sev}:{st}": n for sev, st, n in db.execute(
        select(ReviewItem.severity, ReviewItem.resolution_status, func.count())
        .group_by(ReviewItem.severity, ReviewItem.resolution_status)).all()}
    return {
        "parser_version": PARSER_VERSION,
        "archive_pages": {"by_status": grouped(ArchivePage.crawl_status), "total": len(pages),
                          "pages": [{"page_number": p.page_number, "crawl_status": p.crawl_status, "http_status": p.http_status,
                                     "discovered_article_count": p.discovered_article_count, "earliest_date": p.earliest_date,
                                     "latest_date": p.latest_date, "needs_investigation": p.needs_investigation,
                                     "error_message": p.error_message, "fetched_at": p.fetched_at, "attempts": p.attempts}
                                    for p in pages]},
        "articles": {"by_crawl_status": grouped(Article.crawl_status), "by_parse_status": grouped(Article.parse_status),
                     "synthetic": db.scalar(select(func.count()).select_from(Article).where(Article.is_synthetic.is_(True))),
                     "duplicates": db.scalar(select(func.count()).select_from(Article)
                                             .where(Article.duplicate_of_article_id.is_not(None)))},
        "awards": {"total": db.scalar(select(func.count()).select_from(AwardAction)),
                   "published": db.scalar(select(func.count()).select_from(AwardAction).where(AwardAction.published_at.is_not(None))),
                   "by_review_status": grouped(AwardAction.review_status),
                   "by_extraction_method": grouped(AwardAction.extraction_method)},
        "review_queue": review,
        "crawl_errors": [{"source_url": e.source_url, "stage": e.stage, "error_type": e.error_type, "http_status": e.http_status,
                          "message": e.message, "retry_count": e.retry_count, "resolved": e.resolved,
                          "last_attempted_at": e.last_attempted_at} for e in errors],
        "parse_failures": [{"id": a.id, "title": a.title, "url": a.canonical_url, "parse_status": a.parse_status,
                            "error": a.parse_error} for a in parse_failures],
        "runs": [{"id": r.id, "stage": r.stage, "status": r.status, "started_at": r.started_at, "finished_at": r.finished_at,
                  "stats": r.stats, "message": r.message} for r in runs],
        "last_successful_ingestion": last_success,
    }
