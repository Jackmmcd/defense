"""Unit tests for the patent pipeline's deterministic rules (no database needed)."""
import re

from backend.patents.flags import _distinctive, _prefix_eligible, pg_regex
from backend.patents.load import clean_date, config


def test_pg_regex_translates_word_boundaries():
    assert pg_regex(r"\bradar\b") == r"\yradar\y"
    assert pg_regex("o'brien") == "o''brien"


def test_exact_match_rejects_short_generic_keys():
    assert not _distinctive("ACE")
    assert not _distinctive("APEX SYSTEMS")
    assert _distinctive("LOCKHEED MARTIN")


def test_prefix_rule_rejects_generic_two_word_names():
    for key in ("WEST COAST", "SCIENCE AND TECHNOLOGY", "MAG AEROSPACE", "ZERO POINT", "AMERICAN ELECTRONICS"):
        assert not _prefix_eligible(key), key


def test_prefix_rule_accepts_brand_names():
    for key in ("LOCKHEED MARTIN", "NORTHROP GRUMMAN", "PRATT AND WHITNEY", "BOSTON SCIENTIFIC", "ROLLS ROYCE"):
        assert _prefix_eligible(key), key


def test_aliases_are_name_lineage_only():
    aliases = config()["contractor_aliases"]
    pats = [(re.compile(p), t) for p, t in aliases]

    def resolve(key):
        return next((t for rx, t in pats if rx.search(key)), None)

    assert resolve("LOCKHEED") == "LOCKHEED MARTIN"
    assert resolve("NORTHROP") == "NORTHROP GRUMMAN"
    assert resolve("L-3 COMMUNICATIONS") == "L3HARRIS TECHNOLOGIES"
    assert resolve("MCDONNELL DOUGLAS") is None        # acquisition, deliberately not mapped
    assert resolve("LOCKHEEDS BAKERY") is None         # whole-word anchor


def test_clean_date_rejects_implausible_years():
    assert clean_date("2019-05-01") is not None
    assert clean_date("0201-05-01") is None
    assert clean_date("") is None


# ---------------------------------------------------------------- federal-interest statement coding
from backend.patents import gov_statement as gs  # noqa: E402
from backend.patents import uspto_bulk as ub  # noqa: E402


def _dod(stmt):
    return sorted(l2 or "" for l1, l2 in gs.classify(stmt) if l1 == gs.DOD)


def test_agency_names_case_insensitive_acronyms_exact():
    assert _dod("awarded by the U.S. ARMY.") == ["Army"]
    assert _dod("awarded by DOD.") == [""]
    assert gs.classify("a dot product of the VA ") == [("Department of Veterans Affairs", None)]  # 'VA ' exact acronym
    assert gs.classify("a dot product") == []


def test_contract_prefix_only_when_no_agency_named():
    assert _dod("under Contracts FA8650-07-M-5026 and N68335-12-C-0159.") == ["Air Force", "Navy"]
    # IARPA grant administered by a Navy contracting office is not DoD funding
    assert gs.classify("contract N6600118C4503, awarded by the IARPA.") == [
        ("Office of the Director of National Intelligence", None)]
    # DoD named without a component: the contract prefix supplies it
    assert _dod("grant W81XWH-14-1-0083 awarded by the Department of Defense.") == ["Army"]


def test_non_dod_agencies_not_coded_dod():
    assert not _dod("awarded by the Department of Energy, Advanced Research Projects Agency-Energy (ARPA-E).")
    assert not _dod("contract HSHQDC-14-C-00050 granted by the U.S. Department of Homeland Security.")


def test_statement_acceptance():
    assert ub._acceptable("The Government of the United States has certain rights in this invention.")
    assert ub._acceptable("The invention described herein may be manufactured, used and licensed by or for the U.S. Government.")
    assert not ub._acceptable("This invention was made without government support.")
    assert not ub._acceptable("No U.S. Federal Funding was used to develop the instant technology.")
    assert not ub._acceptable("Not applicable.")


def test_doc_id_normalization_matches_patentsview():
    assert ub.norm_doc_id("PP037848") == "PP37848"
    assert ub.norm_doc_id("RE051125") == "RE51125"
    assert ub.norm_doc_id("D1157163") == "D1157163"
    assert ub.norm_doc_id("12796578") == "12796578"
    assert ub.norm_doc_id("       1") == "1"


def test_mcf_fixed_width_lines():
    g = ub._MCF_RE["g"].match("B21817317012759999C07D 487/04    20130101LI  0 0")
    assert g and g.group(3) == "12759999" and g.group(4) == "C07D" and (g.group(5), g.group(6)) == ("487", "04")
    p = ub._MCF_RE["p"].match("A10972579620010000001C11D   7/261   20130101FI  0 0")
    assert p and p.group(3) == "20010000001" and p.group(8) == "F" and p.group(9) == "I"


SAMPLE_GRANT = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE us-patent-grant SYSTEM "us-patent-grant-v47-2022-02-17.dtd" [ ]>
<us-patent-grant lang="EN" file="US12796683-20261117.XML">
<us-bibliographic-data-grant>
<publication-reference><document-id><country>US</country><doc-number>12796683</doc-number><kind>B2</kind><date>20261117</date></document-id></publication-reference>
<application-reference appl-type="utility"><document-id><country>US</country><doc-number>17926736</doc-number><date>20210521</date></document-id></application-reference>
<classifications-cpc><main-cpc><classification-cpc><section>F</section><class>41</class><subclass>H</subclass><main-group>5</main-group><subgroup>007</subgroup><classification-value>I</classification-value></classification-cpc></main-cpc>
<further-cpc><classification-cpc><section>G</section><class>01</class><subclass>S</subclass><main-group>13</main-group><subgroup>88</subgroup><classification-value>A</classification-value></classification-cpc></further-cpc></classifications-cpc>
<invention-title id="d2e43">Armored vehicle radar</invention-title>
<number-of-claims>12</number-of-claims>
<assignees><assignee><addressbook><orgname>Lockheed Martin Corporation</orgname><role>02</role><address><country>US</country></address></addressbook></assignee></assignees>
</us-bibliographic-data-grant>
<description id="description">
<?GOVINT description="Government Interest" end="lead"?>
<p id="p-0003" num="0002">This invention was made with government support under contract FA8650-20-C-1234 awarded by the Air Force. The government has certain rights in the invention.</p>
<?GOVINT description="Government Interest" end="tail"?>
</description>
</us-patent-grant>
"""


def test_parse_weekly_grant_document():
    d = ub.parse(SAMPLE_GRANT, "g", ("F41", "G01S"))
    assert d["doc"][:8] == ("g", "12796683", "17926736", "utility", "2021-05-21", "2026-11-17", "Armored vehicle radar", 12)
    assert d["cpc"][0][4] == "F41H5/007" and d["cpc"][1][5] == "additional" and d["has_prefix"]
    assert d["assignees"][0][1:] == ("xml-org:LOCKHEED MARTIN", "Lockheed Martin Corporation", None, None, 2)
    assert "FA8650-20-C-1234" in d["statement"]
    assert _dod(d["statement"]) == ["Air Force"]
    assert gs.contracts(d["statement"]) == [("FA8650-20-C-1234", "FA865020C1234")]


def test_us_government_owner_recoded_from_company_role():
    assert ub.assignee_type("02", "The United States of America, as represented by the Secretary of the Navy", "US") == 6
    assert ub.assignee_type("02", "U.S. Government, as Represented by the Secretary of the Army", "US") == 6
    assert ub.assignee_type("02", "United States Steel Corporation", "US") == 2
    assert ub.assignee_type("02", "United States Gypsum Company", "US") == 2
    assert ub.assignee_type("07", "United States of America", "US") == 7      # explicit non-company roles kept


def test_neo_prime_patterns_bridge_legal_name_variants():
    """Neo-prime name patterns (config/neo_primes.yaml) map a patent assignee to the company the research already
    treats as that firm, preferring an announcement-eligible company; look-alikes outside the pattern are not hit."""
    from backend.patents.flags import _neo_rules
    by_key = {"ANDURIL INDUSTRIES": (818, 818, 40), "ROCKET LAB NATIONAL SECURITY": (68, 68, 5),
              "SHIELD TECHNOLOGIES": (5, 5, 9)}
    ot_key = {"SARONIC TECHNOLOGIES": (900, 900, 0), "ROCKET LAB USA": (2415, 68, 0)}
    rules = {rx.pattern: t for rx, t in _neo_rules(by_key, ot_key)}
    assert rules["anduril"] == (818, 818, True)
    assert rules["rocket lab"] == (68, 68, True)          # announcement-eligible company wins over the OT-only one
    assert rules["saronic"] == (900, 900, False)           # OT-only: stored with an ot_ method
    assert not any(t[0] == 5 for t in rules.values())     # "Shield Technologies" is not Shield AI


def _zip(path, header, rows):
    import zipfile
    body = "\t".join(f'"{h}"' for h in header) + "\n" + "".join("\t".join(f'"{v}"' for v in r) + "\n" for r in rows)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(path.stem, body)


def test_org_portfolios_count_every_filing_by_graph_org(tmp_path, monkeypatch):
    """All filings count (any class, any owner position); an application and its grant are one invention; owner
    names resolve to graph organizations with the graph's own rule; defense-core and title-matched technology
    counts are subsets."""
    from backend.patents import load, org_portfolios as op
    monkeypatch.setattr(load, "RAW", tmp_path)
    monkeypatch.setattr(op, "RAW", tmp_path)
    A = ["assignee_sequence", "assignee_id", "disambig_assignee_individual_name_first",
         "disambig_assignee_individual_name_last", "disambig_assignee_organization", "assignee_type", "location_id"]
    _zip(tmp_path / "g_assignee_disambiguated.tsv.zip", ["patent_id"] + A, [
        ["11000001", "0", "a", "", "", "Anduril Industries, Inc.", "2", ""],
        ["11000002", "0", "u", "", "", "Some University", "2", ""],
        ["11000002", "1", "a", "", "", "Anduril Industries, Inc.", "2", ""],
        ["11000003", "0", "x", "", "", "Unrelated Widgets LLC", "2", ""]])
    _zip(tmp_path / "pg_assignee_disambiguated.tsv.zip", ["pgpub_id"] + A, [
        ["20200000001", "0", "a", "", "", "ANDURIL INDUSTRIES, INC.", "2", ""],      # published version of 11000001
        ["20230000009", "0", "a", "", "", "Anduril Industries, Inc.", "2", ""]])
    AP = ["applicant_sequence", "raw_applicant_name_first", "raw_applicant_name_last", "raw_applicant_organization",
          "applicant_type", "applicant_designation", "rawlocation_id"]
    _zip(tmp_path / "g_applicant_not_disambiguated.tsv.zip", ["patent_id"] + AP, [])
    _zip(tmp_path / "pg_applicant_not_disambiguated.tsv.zip", ["pgpub_id"] + AP, [      # owner named only as applicant
        ["20240000077", "0", "", "", "ANDURIL INDUSTRIES, INC.", "applicant", "assignee", ""]])
    _zip(tmp_path / "g_application.tsv.zip", ["application_id", "patent_id", "patent_application_type", "filing_date",
                                              "series_code", "rule_47_flag"],
         [["16000001", "11000001", "16", "2019-03-01", "16", "0"], ["16000002", "11000002", "16", "2020-03-01", "16", "0"],
          ["16000003", "11000003", "16", "2020-03-01", "16", "0"]])
    _zip(tmp_path / "g_patent.tsv.zip", ["patent_id", "patent_type", "patent_date", "patent_title", "num_claims", "withdrawn"],
         [["11000001", "utility", "2021-01-01", "Counter-drone interceptor system", "10", "0"],
          ["11000002", "utility", "2022-01-01", "Perception model", "10", "0"],
          ["11000003", "utility", "2022-01-01", "Widget", "10", "0"]])
    _zip(tmp_path / "pg_published_application.tsv.zip", ["pgpub_id", "application_id", "filing_date", "application_title"],
         [["20200000001", "16/000001", "2019-03-01", "Counter-drone interceptor system"],
          ["20230000009", "17/000009", "2022-05-01", "Autonomous underwater vehicle"],
          ["20240000077", "18000077", "2023-01-01", "Drone swarm coordination"]])
    _zip(tmp_path / "g_cpc_at_issue.tsv.zip", ["patent_id", "cpc_sequence", "cpc_group"], [["11000001", "0", "F41H11/02"]])
    _zip(tmp_path / "pg_cpc_at_issue.tsv.zip", ["pgpub_id", "cpc_sequence", "cpc_group"], [])
    for k, idc in (("g", "patent_id"), ("pg", "pgpub_id")):
        _zip(tmp_path / f"{k}_gov_interest_org.tsv.zip", [idc, "gi_organization_id", "fedagency_name", "level_one"], [])
    res = op.compute({"org:anduril", "org:some-university"})
    a = res["orgs"]["org:anduril"]
    assert a["inventions"] == 4 and a["granted"] == 2 and a["defense_core"] == 1
    assert a["tech"]["counter_uas"] == 1 and a["tech"]["uuv"] == 1
    assert "org:some-university" in res["orgs"] and len(res["orgs"]) == 2   # unrelated owners are not graph orgs
    assert sum(a["by_year"]) == 4 and a["first_filing_year"] == 2019


def test_graph_names_claim_owner_names_they_distinctively_prefix():
    from backend.patents.org_portfolios import by_prefix, prefix_eligible, prefix_map
    pm = prefix_map({k: f"org:{k}" for k in ["HENRY M JACKSON FOUNDATION", "OCEANEERING", "EPSILON", "CUBIC DEFENSE",
                                                 "AARDVARK", "GENERAL HOSPITAL", "MICROSOFT", "INTEGRATION"]})
    assert by_prefix("The Henry M. Jackson Foundation for the Advancement of Military Medicine, Inc.", pm) \
        == "org:HENRY M JACKSON FOUNDATION"
    assert by_prefix("Oceaneering International, Inc.", pm) == "org:OCEANEERING"
    assert by_prefix("Epsilon Systems Inc", pm) is None            # short single word: never a prefix
    assert by_prefix("Cubic Corporation", pm) is None              # a parent is not claimed by its subsidiary's name
    assert by_prefix("Lockheed Martin Aeronautics", pm) is None     # known firms keep their configured group
    assert not prefix_eligible("SYSTEMS")
    # owner words beyond the graph name must be corporate, IP-holding or geographic, or it is another firm
    assert by_prefix("Microsoft Technology Licensing, LLC", pm) == "org:MICROSOFT"
    assert by_prefix("The General Hospital Corporation d/b/a Massachusetts General Hospital", pm) == "org:GENERAL HOSPITAL"
    for other in ["Aardvark Medical, Inc.", "General Hospital Supply Corporation", "GENERAL HOSPITAL OF CHINESE PLA",
                  "Microsoft Mobile Oy", "Integration Technology Limited"]:
        assert by_prefix(other, pm) is None, other


def test_cohort_patterns_do_not_capture_unrelated_firms():
    """False matches found in the patent owner audit (reports/patent_linkage_audit.md) stay fixed."""
    from backend.industrial_base.cohorts import classify
    wrong = {"PARSONS EXTREME GOLF, LLC": "Parsons", "Wistaria Trading Ltd": "Istari", "SAIC MOTOR CORPORATION LIMITED": "SAIC",
             "Shield Air Solutions, Inc.": "Shield AI", "Epirus Biopharmaceuticals, Inc.": "Epirus", "Joby Photo, Inc.": "Joby Aviation",
             "Lemach Industries Limited": "Mach Industries", "NeroSearch A/S": "Neros", "RTX A/S": "RTX (Raytheon)",
             "The Uniroyal Goodrich Tire Company": "RTX (Raytheon)", "InSitu Therapeutics, Inc.": "Boeing",
             "Gulfstream Home & Garden, Inc.": "General Dynamics", "DRS Vascular, Inc.": "Leonardo DRS",
             "Drs. Solutions, LLC": "Leonardo DRS", "KRATOS ANALYTICAL LIMITED": "Kratos", "BAE INDUSTRIES, INC.": "BAE Systems",
             "FORTERRA PIPE & PRECAST, LLC": "Forterra (Robotic Research)", "URSA Major Media, Inc.": "Ursa Major",
             "Greyscale AI": "Scale AI", "Siscale AI INC.": "Scale AI", "RED CATALPA LIMITED": "Teal Drones (Red Cat)"}
    for name, group in wrong.items():
        assert classify(name).group != group, name
    right = {"Parsons Corporation": "Parsons", "Istari Digital, Inc.": "Istari", "Science Applications International Corp": "SAIC",
             "SAIC Gemini Inc": "SAIC", "Shield AI, Inc.": "Shield AI", "Epirus, Inc.": "Epirus", "JOBY AERO, INC.": "Joby Aviation",
             "Mach Industries Inc": "Mach Industries", "Neros Technologies": "Neros", "RTX Corporation": "RTX (Raytheon)",
             "Goodrich Corporation": "RTX (Raytheon)", "INSITU, INC.": "Boeing", "Gulfstream Aerospace Corporation": "General Dynamics",
             "DRS Network & Imaging Systems LLC": "Leonardo DRS", "Leonardo DRS, Inc.": "Leonardo DRS",
             "Kratos Defense & Security Solutions": "Kratos", "BAE Systems Land & Armaments L.P.": "BAE Systems",
             "Robotic Research OpCo, LLC": "Forterra (Robotic Research)", "Ursa Major Technologies Inc": "Ursa Major",
             "Northrup Grumman": "Northrop Grumman", "Scale AI, Inc.": "Scale AI",
             "Red Cat Holdings, Inc.": "Teal Drones (Red Cat)"}
    for name, group in right.items():
        assert classify(name).group == group, name
