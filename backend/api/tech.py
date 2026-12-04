"""Technology-direction endpoints: one technology lens over patents and contracts (read-only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.patents import analytics as pa
from backend.tech import analytics as ta
from backend.tech import taxonomy as tx

router = APIRouter(prefix="/api/tech", tags=["technology"])
Kind = Query("p", pattern="^(g|p)$", description="g = granted patents, p = published applications")
Basis = Query("filing", pattern="^(filing|issue)$")
Scope = Query("defense_core", pattern="^(" + "|".join(pa.SCOPES) + ")$")


@router.get("/taxonomy")
def taxonomy():
    c = tx.config()
    return {"version": c["version"], "source": c["source"],
            "areas": [{"key": a["key"], "name": a["name"], "group": a["group"], "cpc": a.get("cpc", []),
                       "text": a.get("text"), "exclude": a.get("exclude")} for a in c["areas"]],
            "domains": c["domains"], "methodology": ta.METHODOLOGY}


@router.get("/areas")
def areas(kind: str = Kind, basis: str = Basis, scope: str = Scope, start: int = 2000, db: Session = Depends(get_db)):
    return ta.areas(db, kind, basis, scope, start)


@router.get("/areas/{key}")
def area(key: str, kind: str = Kind, basis: str = Basis, scope: str = Scope, db: Session = Depends(get_db)):
    out = ta.area_detail(db, key, kind, basis, scope)
    if "error" in out:
        raise HTTPException(404, out["error"])
    return out


@router.get("/emerging")
def emerging(source: str = Query("patent", pattern="^(patent|contract)$"), kind: str = Kind,
             basis: str = Query("issue", pattern="^(filing|issue)$"), limit: int = Query(40, le=100),
             db: Session = Depends(get_db)):
    return ta.emerging(db, source, kind, basis, limit)


@router.get("/converging")
def converging(kind: str = Kind, basis: str = Query("issue", pattern="^(filing|issue)$"),
               limit: int = Query(40, le=100), db: Session = Depends(get_db)):
    return ta.converging(db, kind, basis, limit)


@router.get("/contractors")
def contractors(kind: str = Query("g", pattern="^(g|p)$"), limit: int = Query(25, le=60), db: Session = Depends(get_db)):
    return ta.contractor_profiles(db, kind, limit)


@router.get("/rd-pipeline")
def rd_pipeline(db: Session = Depends(get_db)):
    return ta.rd_pipeline(db)


@router.get("/domains")
def domains(kind: str = Kind, basis: str = Basis, scope: str = Scope, db: Session = Depends(get_db)):
    return ta.domains(db, kind, basis, scope)


@router.get("/themes")
def themes(db: Session = Depends(get_db)):
    """Semantic themes of every area (NMF over patents + contracts), with patent/contract growth per theme."""
    return ta.themes(db)


@router.get("/areas/{key}/themes")
def area_themes(key: str, db: Session = Depends(get_db)):
    if key not in tx.area_names():
        raise HTTPException(404, f"unknown area {key}")
    return ta.themes(db, key)


@router.get("/areas/{key}/terms")
def area_terms(key: str, limit: int = Query(25, le=60), db: Session = Depends(get_db)):
    if key not in tx.area_names():
        raise HTTPException(404, f"unknown area {key}")
    return ta.area_terms(db, key, limit)


@router.get("/trends")
def trends(kind: str = Kind, basis: str = Basis, scope: str = Scope, db: Session = Depends(get_db)):
    """Year-by-year series per area: patents, share, DoD-funded, defense vs all-US share, contracts, R&D, backed awards."""
    return ta.trends(db, kind, basis, scope)


@router.get("/links")
def links(db: Session = Depends(get_db)):
    """How many technology awards have a close patent, and how many are backed by the awardee's own patents."""
    return ta.links_summary(db)


@router.get("/areas/{key}/links")
def area_links(key: str, limit: int = Query(30, le=100), db: Session = Depends(get_db)):
    if key not in tx.area_names():
        raise HTTPException(404, f"unknown area {key}")
    return ta.area_links(db, key, limit)


@router.get("/awards/{award_id}/patents")
def award_patents(award_id: int, db: Session = Depends(get_db)):
    return ta.award_patents(db, award_id)


@router.get("/specifics")
def specifics_index(db: Session = Depends(get_db)):
    """Searchable catalog of specific technologies with contract-value change, patent surge and new-entrant counts."""
    from backend.tech import specifics
    return specifics.index(db)


@router.get("/specifics/{key}")
def specifics_detail(key: str, db: Session = Depends(get_db)):
    """One specific technology: contract value and patents by year, new entrants, leaders, inventors, recent awards."""
    from backend.tech import specifics
    out = specifics.detail(db, key)
    if out is None:
        raise HTTPException(404, f"unknown technology {key}")
    return out


@router.get("/missions")
def missions(kind: str = Kind, basis: str = Basis, scope: str = Scope, db: Session = Depends(get_db)):
    """NSS/NSSTS national-security missions: patents and DoD contract awards per mission and year."""
    return ta.missions(db, kind, basis, scope)
