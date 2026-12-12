"""Pricing-type and OT trends: shares add up, unreported dollars are kept apart, findings restate the numbers."""
from backend.industrial_base.pricing import summarize
from backend.ontology.build import trend_findings


def _raw():
    # FY2016: 100 total = 60 FFP (J) + 10 FPIF (L) + 25 CPFF (U) + 5 T&M (Y); FY2024: 200 total with 20 unreported.
    by = {"J": {"2016": 60, "2024": 100}, "L": {"2016": 10}, "U": {"2016": 25, "2024": 70}, "Y": {"2016": 5, "2024": 10}}
    return {"fetched_at": "x", "scopes": {"all": {"total": {"2016": 100, "2024": 200}, "by_code": by},
                                          "rd": {"total": {"2016": 10, "2024": 10}, "by_code": {"J": {"2016": 1, "2024": 3}, "U": {"2016": 9, "2024": 7}}}}}


def _report():
    return {"procurement": {"scopes": {"all": [{"fiscal_year": 2016, "total": 990}, {"fiscal_year": 2024, "total": 900}]},
                            "ot": {"prototype": [{"fiscal_year": 2016, "total": 10}, {"fiscal_year": 2024, "total": 80}],
                                   "production": [{"fiscal_year": 2024, "total": 20}]}}}


def test_pricing_shares():
    t = summarize(_raw(), _report())
    y16, y24 = t["pricing"]["all"]
    assert y16["share"]["fixed"] == 70.0 and y16["share"]["cost_plus"] == 25.0 and y16["share"]["cost_other"] == 0.0 and y16["share"]["tm"] == 5.0
    assert y16["share"]["unreported"] == 0.0 and y16["share"]["ffp"] == 60.0
    assert y24["share"]["unreported"] == 10.0            # 20 of 200 had no pricing code: reported, not spread


def test_ot_share_uses_contracts_plus_ot():
    ot = {r["fiscal_year"]: r for r in summarize(_raw(), _report())["ot"]["years"]}
    assert ot[2016]["ot_share"] == 1.0                    # 10 / (990 + 10)
    assert ot[2024]["ot_share"] == 10.0                   # 100 / (900 + 100)


def test_trend_findings_restate_numbers():
    raw = _raw()
    raw["counts"] = {"all": {"all": raw["scopes"]["rd"]}, "definitive": {"all": raw["scopes"]["all"], "rd": raw["scopes"]["rd"]}}
    t = summarize(raw, _report())
    assert t["deals"]["definitive"]["all"][0]["deals"]["fixed"] == 70
    fs = {f["id"]: f for f in trend_findings(t)}
    assert fs["fixed-price-use"]["value"] == {"early": 70.0, "late": 50.0, "unit": "%"}
    st = fs["fixed-price-use"]["statement"]
    assert "cost-plus from 25.0% to 35.0%" in st and "fixed-price 10.0% → 30.0%, cost-plus 90.0% → 70.0%" in st
    assert "30.0% are fixed-price" in st
    assert "fixed-price-use" not in {f["id"] for f in trend_findings(summarize(_raw(), _report()))}   # no deal counts, no claim
    assert fs["ot-use"]["value"]["early"] == 1.0 and fs["ot-use"]["value"]["late"] == 10.0
    assert "without provisional" not in fs["ot-use"]["statement"]   # only one late year: nothing to exclude


def test_no_trends_no_findings():
    assert trend_findings(None) == []
    assert summarize({}, None)["pricing"] == {}
