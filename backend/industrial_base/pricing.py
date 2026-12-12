"""How DoD buys: contract pricing type (fixed-price vs cost-type) and Other Transactions over time.

Source for pricing: USAspending.gov (FPDS) `spending_over_time`, DoD as awarding agency, contract award types A-D,
net obligations by federal fiscal year, filtered by the FPDS "type of contract pricing" code. Every code is queried
separately, so the total of the codes can be compared with the unfiltered total; the difference is reported as
"not reported" rather than spread over the groups.

Source for Other Transactions: the FPDS OT harvest already summarised in the research report
(procurement.ot.prototype / production). OTs are not in USAspending's contract totals, so the OT share is
OT / (contract obligations + OT obligations), both from the same fiscal year.

Deals: `fetch_counts()` counts contract awards *signed* in each fiscal year (`spending_by_award_count`,
date_type "date_signed") by pricing code, so the fixed-price share is a share of deals, not of dollars. Two variants:
every contract award (A-D: BPA calls, purchase orders, delivery orders, definitive contracts), which small purchase
and delivery orders dominate, and definitive contracts (D) only.

No database needed: `fetch()` writes storage/research/pricing.json, which the ontology build embeds as `trends`.
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from backend.enrichment.usaspending import UsaspendingClient
from backend.industrial_base.procurement import FIRST_FY, LAST_FY, SCOPES, _call, _filters

log = logging.getLogger("industrial_base.pricing")
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "storage" / "research" / "pricing.json"

# FPDS "type of contract pricing" codes (FPDS data dictionary, element 6A).
CODES = {
    "A": "Fixed price redetermination", "B": "Fixed price level of effort", "J": "Firm fixed price",
    "K": "Fixed price with economic price adjustment", "L": "Fixed price incentive", "M": "Fixed price award fee",
    "R": "Cost plus award fee", "S": "Cost no fee", "T": "Cost sharing", "U": "Cost plus fixed fee",
    "V": "Cost plus incentive fee", "Y": "Time and materials", "Z": "Labor hours",
    "1": "Order dependent", "2": "Combination", "3": "Other",
}
GROUPS = {
    "fixed": ("Fixed-price", ["A", "B", "J", "K", "L", "M"]),
    "cost_plus": ("Cost-plus (fixed, incentive or award fee)", ["R", "U", "V"]),
    "cost_other": ("Cost without fee / cost sharing", ["S", "T"]),
    "tm": ("Time-and-materials / labor-hour", ["Y", "Z"]),
    "other": ("Combination / order-dependent / other", ["1", "2", "3"]),
}


def _series(client: UsaspendingClient, first: int, last: int, scope: str, codes: list[str] | None) -> dict[int, float]:
    f = _filters(first, last, scope)
    if codes:
        f["contract_pricing_type_codes"] = codes
    d = _call(client, "search/spending_over_time/", {"group": "fiscal_year", "filters": f})
    return {int(r["time_period"]["fiscal_year"]): float(r.get("aggregated_amount") or 0) for r in d.get("results", [])}


def fetch(first: int = FIRST_FY, last: int = LAST_FY, scopes: list[str] | None = None, out: Path = OUT) -> dict:
    """Download DoD obligations by pricing code, fiscal year and scope; write pricing.json."""
    client = UsaspendingClient()
    data: dict = {}
    try:
        for scope in scopes or list(SCOPES):
            total = _series(client, first, last, scope, None)
            by_code = {c: _series(client, first, last, scope, [c]) for c in CODES}
            data[scope] = {"total": total, "by_code": by_code}
            log.info("ib-pricing %s: %d years", scope, len(total))
    finally:
        client.close()
    raw = json.loads(out.read_text()) if out.exists() else {}      # keep the deal counts from fetch_counts()
    raw.update({"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first": first, "last": last, "scopes": data})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw, indent=1))
    return {s: len(v["total"]) for s, v in data.items()}


COUNT_VARIANTS = {"all": ["A", "B", "C", "D"], "definitive": ["D"]}


def _count(client: UsaspendingClient, fy: int, scope: str, award_types: list[str], code: str | None) -> int:
    f = _filters(fy, fy, scope)
    f["time_period"][0]["date_type"] = "date_signed"          # deals signed in the year, not every award touched
    f["award_type_codes"] = award_types
    if code:
        f["contract_pricing_type_codes"] = [code]
    d = _call(client, "search/spending_by_award_count/", {"filters": f})
    return int((d.get("results") or {}).get("contracts") or 0)


def fetch_counts(first: int = FIRST_FY, last: int = LAST_FY, scopes: list[str] | None = None, workers: int = 6,
                 out: Path = OUT) -> dict:
    """Count new contract awards by pricing code, fiscal year, scope and variant; merge into pricing.json."""
    jobs = [(v, sc, fy, code) for v in COUNT_VARIANTS for sc in (scopes or list(SCOPES))
            for fy in range(first, last + 1) for code in [None, *CODES]]
    clients = [UsaspendingClient() for _ in range(workers)]

    def run(i_job):
        i, (v, sc, fy, code) = i_job
        return (v, sc, fy, code), _count(clients[i % workers], fy, sc, COUNT_VARIANTS[v], code)

    res: dict = {}
    try:
        with ThreadPoolExecutor(workers) as ex:
            for (v, sc, fy, code), n in ex.map(run, enumerate(jobs)):
                d = res.setdefault(v, {}).setdefault(sc, {"total": {}, "by_code": {}})
                (d["total"] if code is None else d["by_code"].setdefault(code, {}))[str(fy)] = n
    finally:
        for c in clients:
            c.close()
    raw = json.loads(out.read_text()) if out.exists() else {}
    raw["counts"] = res
    raw["counts_fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw, indent=1))
    return {v: {sc: len(d["total"]) for sc, d in x.items()} for v, x in res.items()}


def _shares(d: dict, unit: str) -> list[dict]:
    """Rows per fiscal year: amount per pricing group and share of the total (dollars or deals)."""
    get = lambda c, fy: float(d["by_code"].get(c, {}).get(str(fy), d["by_code"].get(c, {}).get(fy, 0)) or 0)
    rows = []
    for fy_s, tot in sorted(d["total"].items(), key=lambda x: int(x[0])):
        fy, tot = int(fy_s), float(tot)
        if tot <= 0:
            continue
        g = {k: sum(get(c, fy) for c in codes) for k, (_, codes) in GROUPS.items()}
        ffp, unreported = get("J", fy), tot - sum(g.values())
        rows.append({"fiscal_year": fy, "total": tot, unit: {**g, "unreported": unreported, "ffp": ffp},
                     "share": {**{k: round(100 * v / tot, 2) for k, v in g.items()},
                               "unreported": round(100 * unreported / tot, 2), "ffp": round(100 * ffp / tot, 2)}})
    return rows


def summarize(raw: dict, report: dict | None = None) -> dict:
    """Shares by pricing group per year and scope, plus the OT trend from the research report."""
    out: dict = {"source": "USAspending.gov (FPDS) spending_over_time; DoD awarding agency; contract award types A-D; "
                           "net obligations by federal fiscal year, filtered by type of contract pricing",
                 "fetched_at": raw.get("fetched_at"), "groups": {k: {"label": v[0], "codes": {c: CODES[c] for c in v[1]}}
                                                                   for k, v in GROUPS.items()},
                 "pricing": {}}
    for scope, d in raw.get("scopes", {}).items():
        out["pricing"][scope] = _shares(d, "dollars")
    if raw.get("counts"):
        out["deals"] = {v: {sc: _shares(d, "deals") for sc, d in x.items()} for v, x in raw["counts"].items()}
        out["deals_source"] = ("USAspending.gov spending_by_award_count; DoD awarding agency; contract awards signed in the "
                               "fiscal year (date signed), counted by type of contract pricing")

    if report:
        proc = report.get("procurement", {})
        contracts = {r["fiscal_year"]: r["total"] for r in proc.get("scopes", {}).get("all", [])}
        ot = proc.get("ot", {})
        years = sorted(set(contracts) | {r["fiscal_year"] for k in ("prototype", "production") for r in ot.get(k, [])})
        rows = []
        for fy in years:
            proto = next((r["total"] for r in ot.get("prototype", []) if r["fiscal_year"] == fy), 0.0)
            prod = next((r["total"] for r in ot.get("production", []) if r["fiscal_year"] == fy), 0.0)
            c = contracts.get(fy)
            consort = next((r.get("consortium_unresolved_share") for r in ot.get("prototype", []) if r["fiscal_year"] == fy), None)
            rows.append({"fiscal_year": fy, "prototype": proto, "production": prod, "contracts": c,
                         "ot_share": round(100 * (proto + prod) / (c + proto + prod), 2) if c else None,
                         "consortium_share": consort})
        out["ot"] = {"source": "FPDS Other Transaction feed (prototype and production OTs) and USAspending contract obligations, "
                               "both by federal fiscal year", "years": rows}
    return out


def load(report: dict | None = None, path: Path = OUT) -> dict | None:
    """The summarised trends, or only the OT part when pricing.json has not been fetched yet."""
    raw = json.loads(path.read_text()) if path.exists() else {}
    if not raw and not report:
        return None
    return summarize(raw, report)
