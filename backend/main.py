"""FastAPI application.  Run:  uvicorn backend.main:app --reload --port 8000"""
from __future__ import annotations

import logging
import threading
import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import awards, companies, misc, other_transactions, patents, research, review, tech, neo
from backend.config import PARSER_VERSION, get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title="Defense Procurement Intelligence API",
    version=PARSER_VERSION,
    description=(
        "Normalized records extracted from U.S. Department of Defense daily contract announcements. "
        "Announced values are published contract values/ceilings - not expenditures. Every record links to "
        "its original source text. See /api/analytics/methodology for counting rules."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().api_cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (misc.router, awards.router, companies.router, review.router, other_transactions.router, patents.router,
          tech.router, neo.router, research.router, research.ontology_router):
    app.include_router(r)


def _keep_company_list_warm() -> None:
    """Background: rebuild the cached company list shortly before it expires."""
    from backend.db import SessionLocal
    log = logging.getLogger("company_list_cache")
    while True:
        try:
            with SessionLocal() as db:
                companies.refresh_list_cache(db)
        except Exception:                       # DB busy / restarting: try again next cycle
            log.exception("company list cache refresh failed")
        time.sleep(max(60, companies.LIST_TTL - 60))


@app.middleware("http")
async def _invalidate_on_edit(request, call_next):
    """Manual edits (merge, regroup, correct, supersede ...) change list figures: drop the cached list."""
    response = await call_next(request)
    if request.method not in ("GET", "HEAD", "OPTIONS") and response.status_code < 400:
        companies.clear_list_cache()
    return response


@app.on_event("startup")
def _warm_caches() -> None:
    threading.Thread(target=_keep_company_list_warm, name="company-list-cache", daemon=True).start()
