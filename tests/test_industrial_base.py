"""Industrial-base investigation: cohort classification with historical ownership, concentration measures,
stage classification and evidence semantics (pure functions; no database)."""
from __future__ import annotations

from datetime import date

from backend.industrial_base.cohorts import classify, is_consortium_manager
from backend.industrial_base.gap import _stage
from backend.industrial_base.invention import concentration, hhi, top_share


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
