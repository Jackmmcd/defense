"""Defense patent analytics endpoints (read-only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.patents import analytics as pa

router = APIRouter(prefix="/api/patents", tags=["patents"])
Kind = Query("g", pattern="^(g|p)$", description="g = granted patents, p = published applications")
Basis = Query("filing", pattern="^(filing|issue)$", description="year of filing or of grant/publication")
Scope = Query("defense_core", pattern="^(" + "|".join(pa.SCOPES) + ")$")


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    return pa.overview(db)


@router.get("/story")
def story(fresh: bool = False, db: Session = Depends(get_db)):
    """The site's headline answer: four plain-language findings with the data behind each."""
    from backend.patents.story import story as build
    return build(db, fresh)


@router.get("/methodology")
def methodology():
    return pa.METHODOLOGY


@router.get("/timeseries")
def timeseries(kind: str = Kind, basis: str = Basis, start: int = 1990, db: Session = Depends(get_db)):
    return pa.timeseries(db, kind, basis, start)


@router.get("/agencies")
def agencies(kind: str = Kind, start: int = 1990, db: Session = Depends(get_db)):
    return pa.agencies(db, kind, start)


@router.get("/topics")
def topics(kind: str = Kind, basis: str = Basis, scope: str = Scope, start: int = 1995, db: Session = Depends(get_db)):
    return pa.topics(db, kind, basis, scope, start)


@router.get("/cpc-growth")
def cpc_growth(kind: str = Kind, scope: str = Scope, level: str = Query("subclass", pattern="^(subclass|group)$"),
               limit: int = Query(25, le=100), db: Session = Depends(get_db)):
    return pa.cpc_growth(db, kind, scope, level, limit)


@router.get("/assignees")
def assignees(kind: str = Kind, scope: str = Scope, start: int = 2010, end: int | None = None,
              limit: int = Query(25, le=100), db: Session = Depends(get_db)):
    return pa.assignees(db, kind, scope, start, end, limit)


@router.get("/contractors")
def contractors(kind: str = Kind, limit: int = Query(30, le=100), db: Session = Depends(get_db)):
    return pa.contractors(db, kind, limit)


@router.get("/contract-links")
def contract_links(limit: int = Query(30, le=100), db: Session = Depends(get_db)):
    return pa.contract_links(db, limit)
