"""USAspending.gov API client and response parsing.

USAspending republishes the Federal Procurement Data System (FPDS), where every
contract action is reported with a free-text description, a Product/Service Code,
a NAICS code, DoD program codes and more. We look up contracts by the PIID taken
from the announcement and store what the federal system says next to (never over)
what the announcement said.

The API is public and needs no key. Requests go through PoliteClient's rate limit,
backoff and honest User-Agent.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from backend.config import Settings, get_settings
from backend.crawler.http import AccessBlocked, FetchError, NotFound, PoliteClient

log = logging.getLogger(__name__)

CONTRACT_TYPE_CODES = ["A", "B", "C", "D"]  # BPA call, purchase order, delivery order, definitive contract
IDV_TYPE_CODES = ["IDV_A", "IDV_B", "IDV_B_A", "IDV_B_B", "IDV_B_C", "IDV_C", "IDV_D", "IDV_E"]
# PIID 9th character (instrument type) that denotes an indefinite-delivery vehicle or agreement:
# A = BOA, D = IDC, G = basic ordering agreement, H = BPA. Those are looked up as IDVs first.
IDV_INSTRUMENT_LETTERS = {"A", "D", "G", "H"}
SEARCH_FIELDS = ["Award ID", "Recipient Name", "Description", "generated_internal_id", "Awarding Agency",
                 "Awarding Sub Agency"]
DOD_TOPTIER = "Department of Defense"


class UsaspendingClient(PoliteClient):
    """PoliteClient with JSON GET/POST. Same etiquette: rate limit, retries, backoff."""

    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None):
        super().__init__(settings, transport)
        self.client.headers["Accept"] = "application/json"
        self.base = self.s.usaspending_api_base.rstrip("/")

    def request_json(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"{self.base}/{path.lstrip('/')}"
        self.check_robots(url)
        attempt = 0
        while True:
            self._wait()
            self.request_count += 1
            try:
                r = self.client.request(method, url, json=payload)
            except httpx.HTTPError as e:
                attempt += 1
                if attempt > self.s.max_retries:
                    kind = "timeout" if isinstance(e, httpx.TimeoutException) else "network"
                    raise FetchError(f"{type(e).__name__}: {e}", kind) from e
                self._backoff(attempt, None)
                continue
            status = r.status_code
            if status in (401, 403):
                raise AccessBlocked(f"HTTP {status} from {url}", status)
            if status in (404, 410):
                raise NotFound(url, status)
            if status == 429 or status >= 500:
                attempt += 1
                if attempt > self.s.max_retries:
                    raise FetchError(f"HTTP {status} after {attempt - 1} retries",
                                     "rate_limited" if status == 429 else "server_error", status)
                self._backoff(attempt, r.headers.get("Retry-After"))
                continue
            if status >= 400:
                raise FetchError(f"HTTP {status}: {r.text[:300]}", "http_error", status)
            try:
                return r.json()
            except ValueError as e:
                raise FetchError(f"invalid JSON from {url}", "decoding", status) from e

    # -- endpoints ------------------------------------------------------------
    def search_awards(self, piid: str, idv: bool) -> list[dict]:
        payload = {
            "filters": {"award_ids": [piid], "award_type_codes": IDV_TYPE_CODES if idv else CONTRACT_TYPE_CODES},
            "fields": SEARCH_FIELDS, "limit": 10, "page": 1,
        }
        return self.request_json("POST", "search/spending_by_award/", payload).get("results") or []

    def award(self, generated_id: str) -> dict:
        return self.request_json("GET", f"awards/{generated_id}/")

    def transactions(self, generated_id: str, max_rows: int) -> list[dict]:
        rows: list[dict] = []
        page = 1
        while len(rows) < max_rows:
            data = self.request_json("POST", "transactions/", {
                "award_id": generated_id, "limit": 100, "page": page, "sort": "action_date", "order": "asc"})
            rows.extend(data.get("results") or [])
            if not (data.get("page_metadata") or {}).get("hasNext"):
                break
            page += 1
        return rows[:max_rows]


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------
@dataclass
class SearchOutcome:
    status: str                      # matched | not_found | ambiguous
    method: str | None = None
    generated_id: str | None = None
    note: str | None = None
    candidates: list[dict] = field(default_factory=list)


def pick_match(piid: str, results: list[dict]) -> tuple[str, dict | None, str | None]:
    """Keep exact PIID matches only; prefer DoD when the same PIID exists at several agencies."""
    exact = [r for r in results if (r.get("Award ID") or "").replace("-", "").upper() == piid]
    if not exact:
        return "not_found", None, None
    if len(exact) > 1:
        dod = [r for r in exact if r.get("Awarding Agency") == DOD_TOPTIER]
        if len(dod) == 1:
            return "matched", dod[0], f"{len(exact)} awards share this PIID; chose the DoD one"
        return "ambiguous", None, f"{len(exact)} awards share PIID {piid}: " + "; ".join(
            f"{r.get('generated_internal_id')} ({r.get('Awarding Agency')})" for r in exact)
    return "matched", exact[0], None


def find_award(client: UsaspendingClient, piid: str, instrument_letter: str | None) -> SearchOutcome:
    order = [True, False] if instrument_letter in IDV_INSTRUMENT_LETTERS else [False, True]
    for idv in order:
        status, hit, note = pick_match(piid, client.search_awards(piid, idv))
        if status == "matched":
            return SearchOutcome("matched", "exact_piid_idv" if idv else "exact_piid_contract",
                                 hit["generated_internal_id"], note)
        if status == "ambiguous":
            return SearchOutcome("ambiguous", None, None, note)
    return SearchOutcome("not_found", note="no exact PIID match among contracts or IDVs "
                                           "(DoD may report up to 90 days after award)")


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def _d(v: Any) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _money(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _int(v: Any) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _code(h: dict | None, tier: str) -> dict:
    return ((h or {}).get(tier) or {}) if isinstance(h, dict) else {}


def _clean(v: Any) -> str | None:
    if v is None:
        return None
    s = " ".join(str(v).split())
    return s or None


def parse_award(d: dict) -> dict:
    """Flatten a /awards/{id}/ response into ContractEnrichment column values."""
    ltcd = d.get("latest_transaction_contract_data") or {}
    psc, naics = d.get("psc_hierarchy"), d.get("naics_hierarchy")
    aw, fu = d.get("awarding_agency") or {}, d.get("funding_agency") or {}
    pop = d.get("period_of_performance") or {}
    parent = d.get("parent_award") or {}
    recipient = d.get("recipient") or {}
    acq = ltcd.get("dod_acquisition_program_description")
    if acq and ltcd.get("dod_acquisition_program") and acq.upper() in ("NONE", "NOT APPLICABLE"):
        acq = None
    return {
        "award_category": d.get("category"),
        "award_type_description": _clean(d.get("type_description")),
        "description": _clean(d.get("description")),
        "psc_code": _code(psc, "base_code").get("code") or ltcd.get("product_or_service_code"),
        "psc_description": _clean(_code(psc, "base_code").get("description") or ltcd.get("product_or_service_description")),
        "psc_category": _clean(_code(psc, "toptier_code").get("description")),
        "naics_code": _code(naics, "base_code").get("code") or ltcd.get("naics"),
        "naics_description": _clean(_code(naics, "base_code").get("description") or ltcd.get("naics_description")),
        "dod_acquisition_program": _clean(acq),
        "dod_claimant_program": _clean(ltcd.get("dod_claimant_program_description")),
        "awarding_subtier": _clean((aw.get("subtier_agency") or {}).get("name")),
        "awarding_office": _clean(aw.get("office_agency_name")),
        "funding_subtier": _clean((fu.get("subtier_agency") or {}).get("name")),
        "funding_office": _clean(fu.get("office_agency_name")),
        "recipient_name": _clean(recipient.get("recipient_name")),
        "recipient_uei": recipient.get("recipient_uei"),
        "parent_award_piid": parent.get("piid"),
        "solicitation_identifier": ltcd.get("solicitation_identifier"),
        "extent_competed": _clean(ltcd.get("extent_competed_description")),
        "number_of_offers": _int(ltcd.get("number_of_offers_received")),
        "pricing_type": _clean(ltcd.get("type_of_contract_pricing_description")),
        "date_signed": _d(d.get("date_signed")),
        "period_start": _d(pop.get("start_date")),
        "period_end": _d(pop.get("end_date")),
        "place_of_performance": d.get("place_of_performance"),
        "total_obligation": _money(d.get("total_obligation")),
        "base_and_all_options": _money(d.get("base_and_all_options")),
    }


def parse_transaction(t: dict) -> dict:
    return {
        "external_transaction_id": t.get("id") or "",
        "modification_number": _clean(t.get("modification_number")),
        "action_date": _d(t.get("action_date")),
        "action_type": t.get("action_type"),
        "action_type_description": _clean(t.get("action_type_description")),
        "description": _clean(t.get("description")),
        "federal_action_obligation": _money(t.get("federal_action_obligation")),
    }
