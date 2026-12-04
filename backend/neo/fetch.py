"""Fetch DoD contract data for the neo-prime cohort and the benchmark primes from USAspending (`neo-fetch`).

Public API, no key, through the project's PoliteClient (rate limit, retries, honest User-Agent).
  * obligations per fiscal year (spending_over_time): neo-primes by UEI, benchmark primes by recipient name, and
    all of DoD (the denominator for shares);
  * the award list of each neo-prime (spending_by_award), for counts of new awards, agencies and examples.
Contracts only (award types A-D). Other Transaction agreements are not in USAspending; they come from the FPDS
OT harvest (`fpds-ot`) already in this database.
"""
from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import text

from backend.db import get_engine
from backend.enrichment.usaspending import CONTRACT_TYPE_CODES, DOD_TOPTIER, UsaspendingClient

log = logging.getLogger("neo.fetch")
CONFIG = Path(__file__).resolve().parents[2] / "config" / "neo_primes.yaml"
FIRST_FY = 2016
AWARD_FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Start Date", "End Date", "Awarding Sub Agency",
                "Description", "Contract Award Type", "generated_internal_id"]


@lru_cache
def config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def last_fy(today: date | None = None) -> int:
    t = today or date.today()
    return t.year + 1 if t.month >= 10 else t.year


def _filters(search: list[str] | None, fy0: int, fy1: int) -> dict:
    f = {"time_period": [{"start_date": f"{fy0 - 1}-10-01", "end_date": f"{fy1}-09-30"}],
         "agencies": [{"type": "awarding", "tier": "toptier", "name": DOD_TOPTIER}],
         "award_type_codes": CONTRACT_TYPE_CODES}
    if search:
        f["recipient_search_text"] = search
    return f


def obligations(client: UsaspendingClient, search: list[str] | None, fy0: int, fy1: int) -> dict[int, float]:
    data = client.request_json("POST", "search/spending_over_time/",
                               {"group": "fiscal_year", "filters": _filters(search, fy0, fy1)})
    return {int(r["time_period"]["fiscal_year"]): float(r.get("aggregated_amount") or 0) for r in data.get("results", [])}


def awards(client: UsaspendingClient, search: list[str], fy0: int, fy1: int, max_pages: int = 20) -> list[dict]:
    out, page = [], 1
    while page <= max_pages:
        data = client.request_json("POST", "search/spending_by_award/", {
            "filters": _filters(search, fy0, fy1), "fields": AWARD_FIELDS, "limit": 100, "page": page,
            "sort": "Award Amount", "order": "desc"})
        out.extend(data.get("results") or [])
        if not (data.get("page_metadata") or {}).get("hasNext"):
            break
        page += 1
    return out


def fetch(only: list[str] | None = None) -> dict:
    c = config()
    fy0, fy1 = FIRST_FY, last_fy()
    eng = get_engine()
    client = UsaspendingClient()
    stats = {"neo": 0, "benchmark": 0, "awards": 0}
    targets = [("dod_total", "dod_total", None)] if not only else []
    targets += [(x["key"], "neo", x["ueis"]) for x in c["companies"] if not only or x["key"] in only]
    targets += [(x["key"], "benchmark", x["search"]) for x in c["benchmark"] if not only or x["key"] in only]
    try:
        for key, kind, search in targets:
            ob = obligations(client, search, fy0, fy1)
            rows = [{"k": key, "kind": kind, "fy": fy, "a": amt} for fy, amt in ob.items()]
            aw = awards(client, search, fy0, fy1) if kind == "neo" else []
            with eng.begin() as conn:
                conn.execute(text("DELETE FROM neo.obligations_year WHERE entity_key = :k AND source = 'usaspending_contracts'"),
                             {"k": key})
                if rows:
                    conn.execute(text("""INSERT INTO neo.obligations_year (entity_key, entity_kind, fiscal_year, amount, source)
                                         VALUES (:k, :kind, :fy, :a, 'usaspending_contracts')"""), rows)
                if kind == "neo":
                    conn.execute(text("DELETE FROM neo.awards WHERE entity_key = :k"), {"k": key})
                    seen = set()
                    for r in aw:
                        gid = r.get("generated_internal_id")
                        if not gid or gid in seen:
                            continue
                        seen.add(gid)
                        conn.execute(text("""
                            INSERT INTO neo.awards (entity_key, generated_id, award_id, recipient_name, amount, start_date,
                                                    end_date, awarding_subagency, description, award_type)
                            VALUES (:k, :g, :aid, :rn, :amt, :sd, :ed, :sub, :d, :t)"""),
                            {"k": key, "g": gid, "aid": r.get("Award ID"), "rn": r.get("Recipient Name"),
                             "amt": r.get("Award Amount"), "sd": r.get("Start Date"), "ed": r.get("End Date"),
                             "sub": r.get("Awarding Sub Agency"), "d": r.get("Description"),
                             "t": r.get("Contract Award Type")})
            stats[kind if kind != "dod_total" else "benchmark"] += kind != "dod_total"
            stats["awards"] += len(aw)
            log.info("neo-fetch %s (%s): %d fiscal years, %d awards, total $%.0fM", key, kind, len(rows), len(aw),
                     sum(ob.values()) / 1e6)
    finally:
        client.close()
    return stats
