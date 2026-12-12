"""The entity graph (backend/ontology/build.py): integrity, evidence levels, and that findings and relationships
are taken from the research outputs without changing them. Runs on the committed snapshots; no database."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from backend.industrial_base.invention import concentration
from backend.ontology.build import BASIS, LEVELS, REPORT, SPECIFICS, build, slug


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def spec() -> dict:
    return json.loads(SPECIFICS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def onto(report, spec) -> dict:
    return build(report, spec)


def test_every_relation_points_at_entities_with_known_level_and_basis(onto):
    ids = {e["id"] for e in onto["entities"]}
    assert len(ids) == len(onto["entities"]), "entity ids are unique"
    for r in onto["relations"]:
        assert r["s"] in ids and r["o"] in ids
        assert r["l"] in LEVELS and r["b"] in BASIS
    assert set(onto["counts"]["by_level"]) <= set(LEVELS)


def test_entity_types_cover_the_ontology(onto):
    types = Counter(e["type"] for e in onto["entities"])
    for t in ("org", "technology", "patent", "contract", "ota", "agency", "branch", "priority"):
        assert types[t] > 0, t
    assert types["priority"] == 12 and types["branch"] == 5


def test_unlinked_inventors_match_the_report(onto, report):
    s = report["pilot"]["pathways"]["summary"]
    unobs = [r for r in onto["relations"] if r["p"] == "no_observable_link"]
    assert len(unobs) == s["unresolved"]
    assert all(r["l"] == "unobservable" for r in unobs)
    pilot = Counter(e["pilot"]["evidence"] for e in onto["entities"] if e.get("pilot"))
    assert dict(pilot) == {k: v for k, v in s.items() if v}


def test_citations_are_never_confirmed(onto):
    cites = [r for r in onto["relations"] if r["p"] == "cited_by"]
    assert cites and all(r["l"] == "potential" for r in cites)


def test_findings_restate_report_numbers(onto, report):
    f = {x["id"]: x for x in onto["findings"]}
    key = {k["label"]: k for k in report["narrative"]["key"]}
    k = key["Top 10 companies' share of defense inventions"]
    assert f["inventor-concentration"]["value"] == {"early": k["early"], "late": k["late"], "unit": "%"}
    k = key["Traditional primes' share of DoD contract dollars"]
    assert f["prime-contract-share"]["value"]["late"] == k["late"]
    assert f["unlinked-inventors"]["value"] == {"count": 43, "of": 70}
    for x in f.values():
        assert x["denominator"] and x["method"] and x["period"] and x["sources"], x["id"]


def test_organizations_are_resolved_by_rules_not_similarity(onto):
    e = {x["id"]: x for x in onto["entities"]}
    anduril = e["org:anduril"]
    assert anduril["cohort"] == "neo_prime" and 818 in anduril["company_ids"]
    assert {a["name"] for a in anduril["aliases"]} >= {"Anduril", "Anduril Industries"}
    # acquired firms keep their identity; the acquisition is a dated, sourced edge
    acq = [r for r in onto["relations"] if r["s"] == "org:bluehalo" and r["p"] == "acquired_by"]
    assert acq and acq[0]["o"] == "org:aerovironment" and acq[0]["l"] == "confirmed" and acq[0]["a"]["sources"]


def test_awards_and_patents_link_back_to_technologies(onto, spec):
    t = spec["technologies"][0]
    tid = f"tech:{t['key']}"
    tagged = {r["s"] for r in onto["relations"] if r["o"] == tid and r["p"] == "tagged"}
    want = {f"contract:{a['id']}" for a in t["recent_awards"]}
    assert want <= tagged
    assert any(r["s"] == tid and r["p"] == "part_of" and r["o"] == f"tech:area.{t['area']}" for r in onto["relations"])


def test_snapshot_enrichment_adds_agencies(tmp_path: Path, report, spec):
    t = spec["technologies"][0]
    aid = t["recent_awards"][0]["id"]
    (tmp_path / "award").mkdir()
    (tmp_path / "award" / f"{aid % 1024}.json").write_text(json.dumps({str(aid): {"award": {"agency": "Army"}}}))
    (tmp_path / "fixed").mkdir()
    (tmp_path / "fixed" / "neo_overview.json").write_text(json.dumps({
        "years": [2025], "provisional_fy": 2026,
        "companies": [{"key": "anduril", "name": "Anduril", "contracts": [1], "ot": [2], "total": [3]}]}))
    (tmp_path / "neo").mkdir()
    (tmp_path / "neo" / "anduril.json").write_text(json.dumps({
        "agencies": [{"agency": "Department of the Navy", "amount": 5.0, "n": 1}],
        "ot_agreements": [{"piid": "TESTPIID", "agency": "Army", "obligated": 1.0}], "announced": []}))
    o = build(report, spec, tmp_path)
    rels = {(r["s"], r["p"], r["o"]) for r in o["relations"]}
    assert (f"contract:{aid}", "buyer", "branch:usa") in rels
    assert ("org:anduril", "customer", "branch:usn") in rels
    assert ("org:anduril", "ot_recipient", "ota:TESTPIID") in rels
    assert o["sources"]["snapshot"]


def test_slug_is_stable():
    assert slug("RTX (Raytheon)") == "rtx-raytheon"
    assert slug("AT&T Corp.") == "at-t-corp"


def test_company_concentration_names_its_leaders():
    owners = [("A", "other")] * 5 + [("B", "traditional")] * 3 + [("Gov", "government")] * 10
    c = concentration(owners, companies_only=True)
    assert c["inventions"] == 8
    assert [x["group"] for x in c["leaders"]] == ["A", "B"]
    assert c["leaders"][0]["share"] == 62.5
    assert "leaders" not in concentration(owners)
