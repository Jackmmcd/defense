"""Industrial-base investigation: cohort classification with historical ownership, concentration measures,
stage classification and evidence semantics (pure functions; no database)."""
from __future__ import annotations

from datetime import date

from backend.industrial_base.cohorts import classify, is_consortium_manager
from backend.industrial_base.gap import _stage
from backend.industrial_base.invention import concentration, hhi, top_share
from backend.industrial_base.portfolio import Company, Record, companies, compute, match_organizations, narrative


def test_acquired_firm_keeps_its_identity_before_the_acquisition():
    # CACI completed its acquisition of SA Photonics on 2021-12-16
    assert classify("SA Photonics, Inc.", on=date(2019, 6, 1), view="owner").group == "SA Photonics"
    assert classify("SA Photonics, Inc.", on=date(2021, 12, 15), view="owner").group == "SA Photonics"
    later = classify("SA Photonics, Inc.", on=date(2021, 12, 16), view="owner")
    assert (later.group, later.cohort) == ("CACI", "traditional")
    # the original-owner view never moves a patent to the acquirer
    assert classify("SA Photonics, Inc.", on=date(2024, 1, 1), view="original").group == "SA Photonics"


def test_cohort_precedence_and_patterns():
    assert classify("Space Exploration Technologies Corp.").cohort == "scaled_entrant"
    assert classify("Anduril Industries, Inc.").cohort == "neo_prime"
    assert classify("Raytheon Company").group == "RTX (Raytheon)"
    assert classify("BAE Systems Information and Electronic Systems Integration Inc.").cohort == "traditional"
    assert classify("The United States of America, as represented by the Secretary of the Navy").cohort == "government"
    assert classify("Massachusetts Institute of Technology").cohort == "university"
    assert classify("Harris Teeter LLC").cohort == "other"           # not L3Harris
    assert classify("ACME Widgets LLC").group == classify("Acme Widgets, L.L.C.").group


def test_consortium_managers_are_unresolved_performers():
    assert is_consortium_manager("ADVANCED TECHNOLOGY INTERNATIONAL")
    assert is_consortium_manager("ANALYTIC SERVICES INC.")
    assert is_consortium_manager("MEDICAL TECHNOLOGY ENTERPRISE CONSORTIUM")
    assert not is_consortium_manager("LOCKHEED MARTIN CORPORATION")


def test_concentration_measures():
    assert hhi({"a": 1}) == 10000.0
    assert hhi({"a": 1, "b": 1}) == 5000.0
    assert top_share({"a": 3, "b": 1, "c": 1}, 1) == 60.0
    c = concentration([("A", "other"), ("A", "other"), ("Gov", "government"), ("B", "traditional")], companies_only=True)
    assert c["inventions"] == 3 and c["organizations"] == 2 and c["cohort_share"]["government"] == 0.0


def test_stage_from_psc():
    assert _stage("AC13") == "rd"
    assert _stage("1410") == "production"
    assert _stage("J014") == "services"
    assert _stage(None) == "unknown"


# ---------------------------------------------------------------- research output: neo-primes vs traditional primes

def test_portfolio_covers_every_configured_company():
    cos = companies()
    by = {c.name: c.cohort for c in cos}
    assert by["Lockheed Martin"] == "traditional" and by["Anduril"] == "neo_prime" and by["SpaceX"] == "scaled_entrant"
    assert len({c.key for c in cos}) == len(cos)


def test_portfolio_name_matching_uses_cohort_rules_and_original_owner():
    cov = companies()
    m = match_organizations(["Anduril Industries, Inc.", "Lockheed Martin Corporation", "Sikorsky Aircraft Corporation",
                             "Harris Teeter LLC", "SA Photonics, Inc.", "Massachusetts Institute of Technology", ""], cov)
    assert m == {"Anduril Industries, Inc.": "Anduril", "Lockheed Martin Corporation": "Lockheed Martin",
                 "Sikorsky Aircraft Corporation": "Lockheed Martin"}     # acquired firm stays itself; others out of scope


def _rec(kind, doc, app, year, group, **kw):
    return Record(kind, doc, app, year, group, group.upper(), **kw)


def test_portfolio_counts_inventions_once_and_compares_cohorts():
    cov = [Company("lm", "Lockheed Martin", "traditional"), Company("an", "Anduril", "neo_prime"),
           Company("sk", "Skydio", "neo_prime"), Company("sx", "SpaceX", "scaled_entrant")]
    recs = [
        # one Lockheed invention: published application + grant -> counts once, granted, defense-core via the grant
        _rec("p", "p1", "A1", 2016, "Lockheed Martin", subclass="F41G"),
        _rec("g", "g1", "A1", 2016, "Lockheed Martin", subclass="F41H", defense_core=True, num_claims=20, areas=frozenset({"directed_energy"})),
        _rec("p", "p2", "A2", 2016, "Lockheed Martin", subclass="B64C"),
        _rec("p", "p3", "A3", 2021, "Lockheed Martin", subclass="B64C"),
        # Anduril: none early, three late, all defense-core; one jointly owned with Lockheed
        *[_rec("p", f"a{i}", f"N{i}", 2021, "Anduril", defense_core=True, dod_funded=i == 0) for i in range(3)],
        _rec("p", "j1", "N0", 2021, "Lockheed Martin", defense_core=True),
        _rec("p", "old", "Z1", 2012, "Anduril"),                          # outside the window
    ]
    out = compute(recs, cov, (2016, 2021), grant_years_last=2017,
                  obligations={"Lockheed Martin": 100e9, "Anduril": 1e9}, citations={"g1": 4})
    by = {r["name"]: r for r in out["companies"]}
    lm, an = by["Lockheed Martin"], by["Anduril"]
    assert lm["inventions"] == 4 and lm["granted"] == 1 and lm["grant_rate_mature"] == 50.0
    assert lm["defense_core"] == 2 and lm["citations_per_defense_grant"] == 4.0 and lm["median_claims"] == 20
    assert lm["by_year"] == [2, 0, 0, 0, 0, 2] and lm["per_year_early"] == 0.7 and lm["per_year_late"] == 0.7
    assert an["inventions"] == 3 and an["first_filing_year"] == 2021 and an["active_years"] == 1 and an["per_active_year"] == 3.0
    assert an["growth_pct"] is None                                       # no early base
    assert an["defense_inventions_per_billion"] == 3.0 and lm["defense_inventions_per_billion"] == 0.0
    assert by["Skydio"]["inventions"] == 0 and by["SpaceX"]["inventions"] == 0
    neo, trad = out["cohorts"]["neo_prime"], out["cohorts"]["traditional"]
    assert neo["companies"] == 2 and neo["companies_patenting"] == 1 and neo["share_patenting"] == 50.0
    assert neo["inventions"] == 3 and trad["inventions"] == 4 and neo["defense_core_share"] == 100.0
    last = out["share_by_year"][-1]
    assert last["inventions"] == 4 and last["cohort_share"]["neo_prime"] == 75.0 and last["cohort_share"]["traditional"] == 50.0
    items, card = narrative(out)
    assert items and items[0]["lead"].startswith("Primes out-patent") and card["late"] == 25.0   # (0 + 0 + 75) / 3


def test_portfolio_handles_no_patents():
    out = compute([], [Company("an", "Anduril", "neo_prime")], (2016, 2021), 2017)
    assert out["companies"][0]["inventions"] == 0 and out["cohorts"]["neo_prime"]["share_patenting"] == 0.0
    assert narrative(out) == ([], None)
