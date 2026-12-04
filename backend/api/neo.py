"""Neo-primes: growth of new defense-technology companies in winning DoD money (read-only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.neo import analytics as na

router = APIRouter(prefix="/api/neo", tags=["neo-primes"])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    return na.overview(db)


@router.get("/companies/{key}")
def company(key: str, db: Session = Depends(get_db)):
    out = na.company(db, key)
    if "error" in out:
        raise HTTPException(404, out["error"])
    return out


@router.get("/priorities")
def priorities(db: Session = Depends(get_db)):
    return na.priorities(db)
