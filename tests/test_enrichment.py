"""USAspending enrichment (mock transport; no real requests).

The award payloads below are trimmed copies of the real API's response shape;
the values are synthetic and tied to the synthetic article fixtures.
"""
from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.cli import post_fetch_stages
from backend.config import get_settings
from backend.crawler.fetch import import_html_file
from backend.enrichment.usaspending import UsaspendingClient, parse_award, pick_match
from backend.main import app
from backend.models import AwardAction, Contract, ContractEnrichment, ContractTransaction, CrawlError
from backend.services.enricher import enrich, recipient_matches
from tests.conftest import FIXTURES

API = "https://api.usaspending.gov/api/v2"


def _award_detail(piid: str, gid: str, recipient: str) -> dict:
    return {
        "generated_unique_award_id": gid, "piid": piid, "category": "contract", "type": "D",
        "type_description": "DEFINITIVE CONTRACT",
        "description": "REQUIREMENT IS TO   PROVIDE SYNTHETIC TEST SERVICES.",
        "total_obligation": 1234.5, "base_and_all_options": "99999.999", "date_signed": "2014-09-26",
        "parent_award": None,
        "recipient": {"recipient_name": recipient, "recipient_uei": "ABCDEFGHIJK1"},
        "awarding_agency": {"subtier_agency": {"name": "Department of the Army"}, "office_agency_name": "W6QK ACC-RSA"},
        "funding_agency": {"subtier_agency": {"name": "Department of the Army"}, "office_agency_name": "W6DQ PEO AVN"},
        "period_of_performance": {"start_date": "2014-10-01", "end_date": "2019-09-30"},
        "place_of_performance": {"city_name": "HUNTSVILLE", "state_code": "AL"},
        "psc_hierarchy": {"toptier_code": {"code": "A", "description": "RESEARCH AND DEVELOPMENT"},
                          "base_code": {"code": "AC14", "description": "NATIONAL DEFENSE R&D SERVICES"}},
        "naics_hierarchy": {"base_code": {"code": "336411", "description": "Aircraft Manufacturing"}},
        "latest_transaction_contract_data": {
            "solicitation_identifier": "W58RGZ14R0001", "number_of_offers_received": "3",
            "extent_competed_description": "FULL AND OPEN COMPETITION",
            "type_of_contract_pricing_description": "FIRM FIXED PRICE",
            "dod_acquisition_program": "487", "dod_acquisition_program_description": "ITEP",
            "dod_claimant_program_description": "AIRCRAFT ENGINES AND SPARES",
        },
    }


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------
def test_pick_match_exact_only_and_prefers_dod():
    assert pick_match("W1C", [{"Award ID": "W1CX", "generated_internal_id": "a"}])[0] == "not_found"
    status, hit, _ = pick_match("W1C", [{"Award ID": "W1C", "generated_internal_id": "a"}])
    assert status == "matched" and hit["generated_internal_id"] == "a"
    two = [{"Award ID": "W1C", "generated_internal_id": "a", "Awarding Agency": "Department of Defense"},
           {"Award ID": "W1C", "generated_internal_id": "b", "Awarding Agency": "Department of State"}]
    status, hit, note = pick_match("W1C", two)
    assert status == "matched" and hit["generated_internal_id"] == "a" and "DoD" in note
    two[1]["Awarding Agency"] = "Department of Defense"
    assert pick_match("W1C", two)[0] == "ambiguous"


def test_parse_award_flattens_fields():
    v = parse_award(_award_detail("W1", "G1", "ACME CORP"))
    assert v["description"] == "REQUIREMENT IS TO PROVIDE SYNTHETIC TEST SERVICES."
    assert (v["psc_code"], v["psc_category"], v["naics_code"]) == ("AC14", "RESEARCH AND DEVELOPMENT", "336411")
    assert v["dod_acquisition_program"] == "ITEP" and v["number_of_offers"] == 3
    assert v["base_and_all_options"] == Decimal("100000.00") and v["period_end"].year == 2019
    assert v["funding_office"] == "W6DQ PEO AVN"


def test_recipient_matches():
    assert recipient_matches("THE BOEING COMPANY", ["The Boeing Co."]) is True
    assert recipient_matches("RAYTHEON COMPANY", ["Raytheon Missiles & Defense"]) is True
    assert recipient_matches("GENERAL DYNAMICS LAND SYSTEMS INC.", ["Sikorsky Aircraft Corp."]) is False
    assert recipient_matches(None, ["X"]) is None and recipient_matches("X", []) is None


# ---------------------------------------------------------------------------
# database: full stage with a mock API
# ---------------------------------------------------------------------------
def _ingest(db):
    ids = []
    for name in ("contracts_sep_26_2014.html", "contracts_sep_29_2014.html"):
        ids.append(import_html_file(db, FIXTURES / name, "synthetic_fixture").id)
        db.commit()
    post_fetch_stages(db, ids, force=True)


def _published_name(db, contract: Contract) -> str:
    act = db.scalar(select(AwardAction).where(AwardAction.contract_id == contract.id))
    return act.companies[0].published_name


def _client(handler, monkeypatch) -> UsaspendingClient:
    s = get_settings()
    monkeypatch.setattr(s, "request_min_interval_seconds", 0)
    monkeypatch.setattr(s, "backoff_base_seconds", 0)
    return UsaspendingClient(s, transport=httpx.MockTransport(handler))


def _router(target: Contract, recipient: str, calls: list):
    piid = target.normalized_primary_contract_number
    gid = f"CONT_AWD_{piid}_9700_-NONE-_-NONE-"

    def handler(req: httpx.Request):
        u = str(req.url)
        calls.append((req.method, u))
        if u.endswith("/robots.txt"):
            return httpx.Response(404, text="Not Found")
        if u == f"{API}/search/spending_by_award/":
            body = json.loads(req.content)
            asked = body["filters"]["award_ids"][0]
            is_idv = body["filters"]["award_type_codes"][0].startswith("IDV")
            # the target is reported as an IDV, so instrument-letter ordering is exercised either way
            if asked == piid and is_idv:
                return httpx.Response(200, json={"results": [
                    {"Award ID": piid, "generated_internal_id": gid, "Awarding Agency": "Department of Defense"}]})
            # a near miss that must not be accepted
            return httpx.Response(200, json={"results": [{"Award ID": asked + "X", "generated_internal_id": "nope"}]})
        if u == f"{API}/awards/{gid}/":
            return httpx.Response(200, json=_award_detail(piid, gid, recipient))
        if u == f"{API}/transactions/":
            page = json.loads(req.content)["page"]
            rows = [{"id": f"TX{page}_{i}", "modification_number": f"P0000{page}{i}" if page > 1 or i else "0",
                     "action_date": f"2015-0{page}-1{i}", "action_type": "B",
                     "action_type_description": "SUPPLEMENTAL AGREEMENT", "description": f"MOD {page}.{i}",
                     "federal_action_obligation": 10.0} for i in range(2)]
            return httpx.Response(200, json={"results": rows, "page_metadata": {"hasNext": page < 2}})
        return httpx.Response(404, json={"detail": "not found"})
    return handler


@pytest.mark.db
def test_enrich_stage_matches_skips_and_exposes(db, monkeypatch):
    _ingest(db)
    contracts = db.scalars(select(Contract).order_by(Contract.id)).all()
    assert contracts, "synthetic fixtures should yield PIID-backed contracts"
    target = contracts[0]
    recipient = _published_name(db, target).upper()
    calls: list = []
    client = _client(_router(target, recipient, calls), monkeypatch)

    stats = enrich(db, client=client)
    assert stats["candidates"] == len(contracts)
    assert stats["matched"] == 1 and stats["not_found"] == len(contracts) - 1 and stats["errors"] == 0

    e = db.scalar(select(ContractEnrichment).where(ContractEnrichment.contract_id == target.id))
    assert e.match_status == "matched" and e.match_method == "exact_piid_idv"
    assert e.psc_code == "AC14" and e.dod_acquisition_program == "ITEP"
    assert e.recipient_matches_announcement is True
    assert e.source_url.startswith("https://www.usaspending.gov/award/")
    assert e.raw_award["piid"] == target.normalized_primary_contract_number
    assert db.scalar(select(func.count()).select_from(ContractTransaction)) == 4   # two pages
    others = db.scalars(select(ContractEnrichment).where(ContractEnrichment.contract_id != target.id)).all()
    assert all(o.match_status == "not_found" and o.external_award_id is None for o in others)

    # rerun: nothing is due, no requests
    n = len(calls)
    assert enrich(db, client=client)["candidates"] == 0 and len(calls) == n

    # not_found rows become due again after the retry window; matched rows do not
    for o in others:
        o.fetched_at = o.fetched_at - timedelta(days=get_settings().enrich_retry_not_found_days + 1)
    db.commit()
    assert enrich(db, client=client)["candidates"] == len(others)

    # forced refresh replaces transactions instead of duplicating them
    enrich(db, client=client, force=True, piids=[target.display_number])
    assert db.scalar(select(func.count()).select_from(ContractTransaction)) == 4

    # API: award detail carries the federal record next to the announcement
    act = db.scalar(select(AwardAction).where(AwardAction.contract_id == target.id))
    rec = TestClient(app).get(f"/api/awards/{act.id}").json()["federal_record"]
    assert rec["psc_code"] == "AC14" and len(rec["transactions"]) == 4 and "raw_award" not in rec


@pytest.mark.db
def test_enrich_server_errors_are_recorded_and_retried(db, monkeypatch):
    _ingest(db)
    n_contracts = db.scalar(select(func.count()).select_from(Contract))

    def failing(req: httpx.Request):
        if str(req.url).endswith("/robots.txt"):
            return httpx.Response(404)
        return httpx.Response(503, text="unavailable")

    monkeypatch.setattr(get_settings(), "max_retries", 1)
    stats = enrich(db, client=_client(failing, monkeypatch), limit=2)
    assert stats["errors"] == 2 and stats["candidates"] == 2
    assert db.scalar(select(func.count()).select_from(CrawlError).where(CrawlError.stage == "enrich")) == 2
    rows = db.scalars(select(ContractEnrichment)).all()
    assert len(rows) == 2 and all(r.match_status == "error" and r.error for r in rows)
    # errors are always due again
    assert enrich(db, client=_client(failing, monkeypatch), limit=n_contracts)["candidates"] == n_contracts


@pytest.mark.db
def test_enrich_stops_on_network_outage(db, monkeypatch):
    _ingest(db)

    def offline(req: httpx.Request):
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")

    monkeypatch.setattr(get_settings(), "max_retries", 0)
    stats = enrich(db, client=_client(offline, monkeypatch))
    assert stats["stopped_on_network_failure"] is True
    # only the first few contracts are touched, not the whole queue
    assert stats["errors"] == 4
    assert db.scalar(select(func.count()).select_from(ContractEnrichment)) == 4


@pytest.mark.db
def test_enrich_refuses_concurrent_run(db, monkeypatch):
    from sqlalchemy import text

    from backend.services.enricher import ENRICH_LOCK_KEY
    with db.get_bind().connect() as other:
        assert other.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": ENRICH_LOCK_KEY})
        out = enrich(db, client=_client(lambda r: httpx.Response(500), monkeypatch))
        assert "skipped" in out
        other.scalar(text("SELECT pg_advisory_unlock(:k)"), {"k": ENRICH_LOCK_KEY})
    # lock released: a normal run proceeds
    assert "skipped" not in enrich(db, client=_client(lambda r: httpx.Response(404), monkeypatch), limit=1)
