"""Pipeline run bookkeeping and crawl-error recording."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import PARSER_VERSION
from backend.models import CrawlError, PipelineRun, ReviewItem

log = logging.getLogger("pipeline")


def now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def tracked_run(session: Session, stage: str):
    run = PipelineRun(stage=stage, status="running", parser_version=PARSER_VERSION, stats={})
    session.add(run)
    session.commit()
    stats: dict = {}
    try:
        yield run, stats
        if run.status == "running":
            run.status = "success"
    except BaseException as e:  # includes Ctrl+C, so interrupted runs are not left as "running"
        session.rollback()
        if isinstance(e, KeyboardInterrupt):
            run.status, run.message = "interrupted", "Stopped by user; completed work is saved. Re-run to resume."
        else:
            run.status, run.message = "failed", f"{type(e).__name__}: {e}"
        raise
    finally:
        run.stats = stats
        run.finished_at = now()
        session.add(run)
        session.commit()
        log.info("stage=%s status=%s stats=%s %s", stage, run.status, stats, run.message or "")


def add_review_item(session: Session, *, award_action_id: int, field_name: str, reason_code: str, reason: str,
                    **fields) -> ReviewItem:
    """Create a review item unless one with the same (award, field, reason) already exists.
    Repeated flags of the same kind are merged into the existing item's reason text."""
    existing = session.scalar(select(ReviewItem).where(ReviewItem.award_action_id == award_action_id,
                                                       ReviewItem.field_name == field_name,
                                                       ReviewItem.reason_code == reason_code))
    if existing is not None:
        if reason not in existing.reason:
            existing.reason = f"{existing.reason} | {reason}"[:4000]
        return existing
    item = ReviewItem(award_action_id=award_action_id, field_name=field_name, reason_code=reason_code,
                      reason=reason, **fields)
    session.add(item)
    session.flush()
    return item


def record_error(session: Session, url: str, stage: str, error_type: str, message: str, status: int | None = None) -> None:
    err = session.scalar(select(CrawlError).where(CrawlError.source_url == url, CrawlError.stage == stage))
    if err is None:
        err = CrawlError(source_url=url, stage=stage, error_type=error_type, message=message, http_status=status,
                         retry_count=0)
        session.add(err)
    else:
        err.retry_count += 1
        err.error_type, err.message, err.http_status = error_type, message, status
        err.resolved = False
    err.last_attempted_at = now()


def resolve_error(session: Session, url: str, stage: str) -> None:
    err = session.scalar(select(CrawlError).where(CrawlError.source_url == url, CrawlError.stage == stage))
    if err is not None:
        err.resolved = True
