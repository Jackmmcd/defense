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
