"""Industrial-base research endpoints (read-only): the computed research answer and the relationship evidence."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.db import get_db

router = APIRouter(prefix="/api/research", tags=["research"])


@router.get("/report")
def research_report(fresh: bool = False, db: Session = Depends(get_db)):
    from backend.industrial_base.report import report
    return report(db, fresh)


@router.get("/relationships")
def relationships(market: str | None = "directed_energy", company: str | None = None,
                  level: str | None = None, rel_type: str | None = None,
                  limit: int = Query(200, le=2000), db: Session = Depends(get_db)):
    """Evidence-typed edges with their sources, for inspection and review."""
    where, p = ["(market = :m OR market IS NULL)"], {"m": market, "lim": limit}
    if company:
        where.append("(src_key ILIKE :c OR dst_key ILIKE :c)")
        p["c"] = f"%{company}%"
    if level:
        where.append("evidence_level = :lv")
        p["lv"] = level
    if rel_type:
        where.append("rel_type = :rt")
        p["rt"] = rel_type
    rows = db.execute(text(f"""SELECT id, market, src_kind, src_key, src_label, rel_type, dst_kind, dst_key, dst_label,
                                      evidence_level, observed_date, evidence, sources, method
                               FROM research.relationships WHERE {' AND '.join(where)}
                               ORDER BY CASE evidence_level WHEN 'confirmed' THEN 0 WHEN 'supported_candidate' THEN 1
                                        WHEN 'exploratory' THEN 2 ELSE 3 END, observed_date DESC NULLS LAST LIMIT :lim"""), p).mappings().all()
    return [dict(r) for r in rows]
