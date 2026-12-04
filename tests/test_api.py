"""API integration tests against the PostgreSQL test database (synthetic fixtures)."""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.cli import post_fetch_stages
from backend.crawler.fetch import import_html_file
from backend.main import app
from tests.conftest import FIXTURES

pytestmark = pytest.mark.db


@pytest.fixture()
def client(db):
    ids = []
    for name in ("contracts_sep_26_2014.html", "contracts_sep_29_2014.html"):
        ids.append(import_html_file(db, FIXTURES / name, "synthetic_fixture").id)
        db.commit()
    post_fetch_stages(db, ids, force=True)
    return TestClient(app)


def test_health_flags_synthetic(client):
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["contains_synthetic_data"] is True


def test_awards_list_filter_sort_paginate(client):
    r = client.get("/api/awards", params={"sort": "value", "order": "desc", "page_size": 3}).json()
    assert r["total"] == 12 and len(r["items"]) == 3
    assert Decimal(r["items"][0]["announced_value"]) == Decimal("499144082.00")
    r = client.get("/api/awards", params={"q": "helicopter"}).json()
    assert {i["contractors"][0] for i in r["items"]} >= {"The Boeing Co."}
    r = client.get("/api/awards", params={"action_type": "modification"}).json()
    assert all(i["action_type"] == "modification" for i in r["items"]) and r["total"] == 2
    r = client.get("/api/awards", params={"contract_number": "W58RGZ14D0075"}).json()
    assert r["total"] == 1
    r = client.get("/api/awards", params={"min_value": 400000000}).json()
    assert r["total"] == 2
    r = client.get("/api/awards", params={"bids_disclosed": False, "include_corrections": False}).json()
    assert all(i["bid_count"] is None for i in r["items"])


def test_award_detail_has_source_and_provenance(client):
    item = client.get("/api/awards", params={"contract_number": "W58RGZ-14-D-0075"}).json()["items"][0]
    d = client.get(f"/api/awards/{item['id']}").json()
    assert d["award"]["raw_text"].startswith("The Boeing Co., Philadelphia, Pennsylvania")
    assert d["article"]["canonical_url"].endswith("/606695/contracts-for-sep-26-2014/")
    assert d["article"]["is_synthetic"] is True
    fields = {e["field_name"] for e in d["evidence"]}
    assert {"announced_value", "companies", "completion_date", "bid_count", "contract_type"} <= fields
    assert d["award"]["category"] == "Aircraft and Aviation"


def test_company_profile_separates_direct_and_shared(client):
    rows = client.get("/api/companies", params={"q": "Alpha"}).json()["items"]
    assert len(rows) == 1
    m = rows[0]
    assert Decimal(m["direct_announced_value"]) == 0
    assert Decimal(m["shared_vehicle_value"]) == Decimal("250000000.00")
    d = client.get(f"/api/companies/{m['company_id']}").json()
    assert d["metrics"]["shared_award_count"] == 1


def test_overview_counts_collective_once(client):
    o = client.get("/api/analytics/overview").json()
    assert Decimal(o["total_announced_value"]) == Decimal("1644844082.00")
    assert o["collective_awards"] == 2 and o["corrections"] == 1
    assert "not actual expenditures" in " ".join(o["methodology"]["warnings"])


def test_analytics_endpoints(client):
    assert client.get("/api/analytics/timeseries", params={"group_by": "agency"}).status_code == 200
    assert client.get("/api/analytics/contractors").json()["rows"]
    assert client.get("/api/analytics/categories").json()["rows"]
    assert client.get("/api/analytics/breakdown", params={"dimension": "bid_count"}).json()["rows"]
    assert client.get("/api/ingestion/status").json()["awards"]["total"] == 12
    assert len(client.get("/api/agencies").json()) > 5
    assert client.get("/api/categories").json()


def test_review_correct_reclassify_merge_and_export(client):
    q = client.get("/api/review-queue").json()
    item = next(i for i in q["items"] if i["reason_code"] == "missing_amount")
    r = client.post(f"/api/review-queue/{item['id']}/resolve",
                    json={"action": "correct", "value": "1500000", "note": "verified manually"})
    assert r.status_code == 200 and r.json()["resolution_status"] == "corrected"
    d = client.get(f"/api/awards/{item['award_action_id']}").json()
    assert Decimal(d["award"]["announced_value"]) == Decimal("1500000")
    assert d["manual_corrections"][0]["field_name"] == "announced_value"

    r = client.post(f"/api/awards/{item['award_action_id']}/reclassify",
                    json={"category": "Research and Development", "note": "test"})
    assert r.status_code == 200
    assert client.get(f"/api/awards/{item['award_action_id']}").json()["award"]["classification_method"] == "manual"

    comps = client.get("/api/companies", params={"q": "Beta Builders"}).json()["items"]
    tgt = client.get("/api/companies", params={"q": "Gamma Federal"}).json()["items"]
    r = client.post("/api/companies/merge", json={"source_company_id": comps[0]["company_id"],
                                                  "target_company_id": tgt[0]["company_id"], "note": "test merge"})
    assert r.status_code == 200 and r.json()["aliases_moved"] == 1
    assert client.get("/api/audit-log").json()

    csv_text = client.get("/api/awards/export", params={"agency_id": 1}).text
    assert csv_text.splitlines()[0].startswith("id,announcement_date")


def test_manual_grouping_rolls_up_and_is_reversible(client):
    rows = client.get("/api/companies", params={"rollup": False, "page_size": 500}).json()["items"]
    a, b = rows[0], rows[1]
    total_before = client.get("/api/companies", params={"rollup": True, "page_size": 500}).json()["total"]
    r = client.post(f"/api/companies/{b['company_id']}/parent", json={"parent_company_id": a["company_id"], "note": "test"})
    assert r.status_code == 200 and r.json()["parent_method"] == "manual"
    rolled = client.get("/api/companies", params={"rollup": True, "page_size": 500}).json()
    assert rolled["total"] == total_before - 1
    head = next(i for i in rolled["items"] if i["company_id"] == a["company_id"])
    assert head["award_count"] >= a["award_count"]
    detail = client.get(f"/api/companies/{b['company_id']}").json()["company"]
    assert detail["parent_company"]["id"] == a["company_id"] and detail["parent_method"] == "manual"
    # grouping the head under its own member is refused
    assert client.post(f"/api/companies/{a['company_id']}/parent", json={"parent_company_id": b["company_id"]}).status_code == 400
    # keep standalone, then return to automatic grouping
    assert client.post(f"/api/companies/{b['company_id']}/parent", json={"parent_company_id": None}).json()["parent_company_id"] is None
    assert client.delete(f"/api/companies/{b['company_id']}/parent").status_code == 200
    assert client.get("/api/companies", params={"rollup": True, "page_size": 500}).json()["total"] == total_before
