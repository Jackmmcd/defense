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


# ------------------------------------------------------------------------------------- patent-company bridging
def test_rows_resolving_to_one_org_are_summed_not_overwritten(onto, spec):
    """Spellings of one holder (Navy, Air Force ... -> US government) and subsidiaries under a configured parent are
    one organization: the technology-activity relation carries the sum of their rows, never just the last row."""
    from backend.ontology.build import Graph, Orgs, add_reference
    g = Graph()
    orgs = Orgs(g)
    add_reference(g, orgs)
    act = {(r["s"], r["o"]): r["a"] for r in onto["relations"] if r["p"] == "active_in"}
    checked = 0
    for t in spec["technologies"]:
        rows = {}
        for role in ("leaders", "new_entrants", "inventors"):
            for c in t.get(role, []):
                rows.setdefault(c["key"], c)
        per: dict[str, list] = {}
        for c in rows.values():
            per.setdefault(orgs.resolve(c["name"], "test"), []).append(c)
        for oid, cs in per.items():
            a = act[(oid, f"tech:{t['key']}")]
            assert a["patents"] == sum(c["patents"] for c in cs), (oid, t["key"])
            assert a["awards"] == sum(c["awards"] for c in cs), (oid, t["key"])
            checked += len(cs) > 1
    assert checked > 0, "the committed snapshot has merged rows to check"


def test_company_portfolio_attaches_to_its_organization(report, spec):
    rep = {**report, "portfolio": {"years": [2016, 2023], "companies": [
        {"key": "anduril", "name": "Anduril", "cohort": "neo_prime", "inventions": 240, "by_year": [0] * 7 + [240],
         "granted": 120, "defense_core": 30, "defense_core_share": 12.5, "dod_funded": 2, "first_filing_year": 2017,
         "per_active_year": 34.3, "growth_pct": None, "cpc_subclasses": 40, "top_areas": ["ai_autonomy"],
         "matched_names": ["Anduril Industries, Inc."]}]}}
    o = build(rep, spec)
    e = {x["id"]: x for x in o["entities"]}["org:anduril"]
    assert e["portfolio"]["inventions"] == 240 and e["portfolio"]["years"] == [2016, 2023]
    assert not any("not in this build" in c and "portfolio" in c for c in o["coverage"])
    # without the portfolio section the gap is stated, not shown as zero patents
    assert any("portfolios" in c and "not in this build" in c for c in build(report, spec)["coverage"])


def test_org_patent_file_gives_every_org_a_portfolio_and_tech_counts(report, spec):
    op = {"computed_at": "x", "years": [2010, 2024], "orgs": {"org:anduril": {
        "inventions": 300, "granted": 180, "defense_core": 40, "dod_funded": 3, "by_year": [0] * 15,
        "tech": {"counter_uas": 12}, "matched_names": ["Anduril Industries, Inc."], "recent": []}}}
    o = build(report, spec, org_patents=op)
    e = {x["id"]: x for x in o["entities"]}
    assert e["org:anduril"]["portfolio"]["inventions"] == 300 and e["org:anduril"]["portfolio"]["source"] == "patentsview"
    link = next(r for r in o["relations"] if r["s"] == "org:anduril" and r["o"] == "tech:counter_uas" and r["p"] == "active_in")
    assert link["a"]["patents_all"] == 12 and link["a"]["patents"] == 0   # defense-core count unchanged
    # every other org gets an observed zero rather than no data
    assert all("portfolio" in x for x in o["entities"] if x["type"] == "org")
