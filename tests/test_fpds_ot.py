"""FPDS Other Transaction harvest.

Fixtures in tests/fixtures/fpds are REAL public FPDS ATOM responses (saved 2026-11-19):
  ot_agreement_saronic.xml  PIID:"N000242596305" (Saronic Corsair production OTA, 10 actions)
  ot_orders_page.xml        first page of DoD OT orders signed May 2025
  ot_idv_page.xml           first page of DoD OT IDVs signed May 2025
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text

from backend.enrichment.fpds import feed_url, ot_query, parse_entry, parse_feed
from backend.services.fpds_ot import month_windows, split_window

FPDS = Path(__file__).parent / "fixtures" / "fpds"
EMPTY_FEED = ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
              '<title>FPDS-NG search results</title></feed>')


def _page(name: str):
    return parse_feed((FPDS / name).read_text(encoding="utf-8"))


def test_query_and_url():
    q = ot_query(date(2025, 5, 1), date(2025, 5, 31))
    assert q == 'AWARD_TYPE:"OTHER TRANSACTION" DEPARTMENT_ID:"9700" SIGNED_DATE:[2025/05/01,2025/05/31]'
    assert feed_url(q, 20).endswith("&start=20") and "AWARD_TYPE%3A%22OTHER%20TRANSACTION%22" in feed_url(q)


def test_windows():
    w = month_windows(date(2024, 1, 15), date(2024, 3, 10))
    assert w == [(date(2024, 1, 15), date(2024, 1, 31)), (date(2024, 2, 1), date(2024, 2, 29)),
                 (date(2024, 3, 1), date(2024, 3, 10))]
    assert split_window(date(2025, 5, 1), date(2025, 5, 31))[-1] == (date(2025, 5, 29), date(2025, 5, 31))


def test_parse_saronic_agreement():
    page = _page("ot_agreement_saronic.xml")
    assert page.last_start == 10 and len(page.entries) == 10 and len(page.entry_xml) == 10
    rows = [parse_entry(e) for e in page.entries]
    assert len({r["natural_key"] for r in rows}) == 10
    base = next(r for r in rows if r["mod_number"] == "0")
    assert base["record_kind"] == "agreement" and base["type_of_agreement"] == "PRODUCTION"
    assert base["vendor_name"] == "SARONIC TECHNOLOGIES, INC" and base["uei"] == "JZ14WLJDYM71"
    assert base["obligated_amount"] == Decimal("196589370.00")
    assert base["base_and_all_options_value"] == Decimal("392320718.00")
    assert base["is_consortium"] is False and base["contracting_office_code"] == "N00024"
    p9 = next(r for r in rows if r["mod_number"] == "P00009")
    assert p9["total_base_and_all_options_value"] == Decimal("456980086.00")
    assert p9["effective_date"] == date(2025, 5, 16)


def test_parse_order_and_idv():
    order = parse_entry(_page("ot_orders_page.xml").entries[0])
    assert order["record_kind"] == "order" and order["referenced_idv_piid"]
    assert order["natural_key"].endswith("|" + order["referenced_idv_piid"])
    idv = parse_entry(_page("ot_idv_page.xml").entries[0])
    assert idv["record_kind"] == "idv" and idv["referenced_idv_piid"] is None


# ---------------------------------------------------------------------------
# database
# ---------------------------------------------------------------------------
def _client(pages_served: list[str]):
    from backend.config import get_settings
    from backend.crawler.http import PoliteClient
    s = get_settings().model_copy(update={"request_min_interval_seconds": 0})
    saronic = (FPDS / "ot_agreement_saronic.xml").read_text(encoding="utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404, text="")
        start = req.url.params.get("start", "0")
        pages_served.append(start)
        return httpx.Response(200, text=saronic if start == "0" else EMPTY_FEED)
    return PoliteClient(s, transport=httpx.MockTransport(handler))


@pytest.mark.db
def test_harvest_links_company_view_and_is_idempotent(db):
    from backend.models import Company, Contract, FpdsHarvestWindow, FpdsOtTransaction
    from backend.services.fpds_ot import harvest

    served: list[str] = []
    out = harvest(db, since=date(2025, 5, 1), until=date(2025, 5, 31), client=_client(served))
    assert out["new"] == 10 and out["window_errors"] == 0 and served == ["0", "10"]
    assert db.scalar(select(func.count()).select_from(FpdsOtTransaction)) == 10
    w = db.scalar(select(FpdsHarvestWindow))
    assert w.status == "complete" and w.entries == 10
    co = db.scalar(select(Company).where(Company.canonical_name == "SARONIC TECHNOLOGIES, INC"))
    assert co is not None
    assert {t.company_id for t in db.scalars(select(FpdsOtTransaction))} == {co.id}

    g = db.execute(text("SELECT * FROM fpds_ot_agreements")).mappings().all()
    assert len(g) == 1
    assert g[0]["total_base_and_all_options_value"] == Decimal("456980086.00")
    assert g[0]["transaction_count"] == 10 and g[0]["effective_date"] == date(2025, 5, 16)
    assert g[0]["announced_contract_id"] is None

    # Re-reading the window (it is inside the refresh period) updates rows, never duplicates them.
    out2 = harvest(db, since=date(2025, 5, 1), until=date(2025, 5, 31), client=_client([]))
    assert out2["new"] == 0 and out2["updated"] == 10
    assert db.scalar(select(func.count()).select_from(FpdsOtTransaction)) == 10

    # An announced contract with the same number is linked, so the sources are never summed.
    db.add(Contract(normalized_primary_contract_number="N000242596305", display_number="N00024-25-9-6305"))
    db.commit()
    assert db.execute(text("SELECT announced_contract_id FROM fpds_ot_agreements")).scalar() is not None


@pytest.mark.db
def test_completed_window_skipped_outside_refresh_period(db):
    from backend.services.fpds_ot import harvest
    harvest(db, since=date(2025, 5, 1), until=date(2025, 5, 31), client=_client([]))
    served: list[str] = []
    out = harvest(db, since=date(2025, 5, 1), until=date(2025, 5, 31), refresh_days=-30, client=_client(served))
    assert out["windows_skipped"] == 1 and served == []


@pytest.mark.db
def test_company_api_lists_ot_only_company(db):
    from fastapi.testclient import TestClient

    from backend.main import app
    from backend.services.fpds_ot import harvest
    harvest(db, since=date(2025, 5, 1), until=date(2025, 5, 31), client=_client([]))
    c = TestClient(app)
    items = c.get("/api/companies", params={"q": "saronic"}).json()["items"]
    assert len(items) == 1 and items[0]["award_count"] == 0
    assert Decimal(items[0]["ot_value"]) == Decimal("456980086.00")
    assert Decimal(items[0]["direct_announced_value"]) == 0           # never mixed into announced value
    detail = c.get(f"/api/companies/{items[0]['company_id']}").json()
    assert detail["other_transactions"]["metrics"]["ot_agreement_count"] == 1
    ot = c.get("/api/other-transactions", params={"q": "corsair"}).json()
    assert ot["total"] == 1 and ot["items"][0]["piid"] == "N000242596305"
    tx = c.get("/api/other-transactions/transactions", params={"piid": "N00024-25-9-6305"}).json()
    assert len(tx["transactions"]) == 10
