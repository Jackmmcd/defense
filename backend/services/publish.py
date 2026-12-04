"""JOB G - PUBLISH: expose validated records to the API/analytics.

Publication policy: an award action is published unless it has an open
error-severity review item (an untraceable fact). Warnings are published but
flagged `needs_review`. Unpublishing happens automatically if new errors appear.
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.models import Article, AwardAction, ReviewItem
from backend.services.runs import now, tracked_run


def publish(session: Session) -> dict:
    with tracked_run(session, "publish") as (run, stats):
        blocked_ids = set(session.scalars(select(ReviewItem.award_action_id).where(
            ReviewItem.severity == "error", ReviewItem.resolution_status.in_(["open", "unresolved"]))))
        ts = now()
        acts = session.scalars(select(AwardAction).where(AwardAction.normalized_at.is_not(None))).all()
        stats.update(published=0, withheld=0)
        for a in acts:
            if a.id in blocked_ids:
                a.published_at = None
                stats["withheld"] += 1
            else:
                if a.published_at is None:
                    a.published_at = ts
                stats["published"] += 1
        session.execute(update(Article).where(Article.parse_status == "validated").values(parse_status="published"))
        session.commit()
    return stats
