"""Parser unit tests (no database). Fixture HTML is SYNTHETIC - see conftest."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from backend.parsers.archive import parse_archive_page
from backend.parsers.article import parse_article_html
from backend.parsers.extract import extract_award, extract_block, parse_company_list
from backend.parsers.money import find_amounts
from backend.parsers.segment import segment_blocks
from backend.parsers.text_utils import split_sentences


def awards_of(html: str):
    pa = parse_article_html(html)
    out = []
    for seg in segment_blocks(pa.blocks):
        if seg.segment_type == "note":
            continue
        for a in extract_block(seg.flat_text, seg.segment_type, seg.confidence):
            out.append((seg, a))
    return pa, out


# ---------------------------------------------------------------- archive ---
def test_archive_discovers_only_contract_announcements(archive_html):
    r = parse_archive_page(archive_html, "https://www.war.gov/News/Contracts/?Page=300")
    ids = sorted(l.external_article_id for l in r.links)
    assert ids == [606693, 606694, 606695, 606700]
    # unrelated article under /News/Contracts/ path is rejected, navigation ignored
    assert any("606690" in u for u in r.rejected)
    assert r.earliest == date(2014, 9, 24) and r.latest == date(2014, 9, 29)


def test_archive_dedupes_alternate_url_patterns(archive_html):
    r = parse_archive_page(archive_html, "https://www.war.gov/News/Contracts/?Page=300")
    assert sum(1 for l in r.links if l.external_article_id == 606695) == 1
    # custom listing-widget attribute (article-url) is discovered too
    assert any(l.external_article_id == 606700 and l.announcement_date == date(2014, 9, 29) for l in r.links)


# ---------------------------------------------------------------- article ---
def test_article_metadata_and_chrome_removed(sep26_html):
    pa = parse_article_html(sep26_html)
    assert pa.title == "Contracts For Sept. 26, 2014"
    assert pa.announcement_date == date(2014, 9, 26)
    assert pa.external_article_id == 606695
    assert pa.is_contract_announcement
    body = pa.body_text
    assert "Privacy" not in body and "Share" not in body and "Previous" not in body
    assert "Contracts valued at $7 million" not in body  # footer


def test_segmentation_agency_headings(sep26_html):
    pa = parse_article_html(sep26_html)
    segs = [s for s in segment_blocks(pa.blocks) if s.segment_type != "note"]
    assert [s.agency_heading for s in segs] == ["ARMY", "ARMY", "NAVY", "NAVY", "DEFENSE LOGISTICS AGENCY", "AIR FORCE"]
    notes = [s for s in segment_blocks(pa.blocks) if s.segment_type == "note"]
    assert any(s.raw_text == "*Small business" for s in notes)


# ------------------------------------------------------- golden: Boeing -----
def test_golden_boeing_sep_26_2014(sep26_html):
    """Golden case from the project brief (paragraph reconstructed - synthetic HTML)."""
    pa, awards = awards_of(sep26_html)
    seg, a = awards[0]
    assert pa.announcement_date == date(2014, 9, 26)
    assert seg.agency_heading == "ARMY"
    assert len(a.companies) == 1
    c = a.companies[0]
    assert (c.published_name, c.city, c.state) == ("The Boeing Co.", "Philadelphia", "Pennsylvania")
    assert a.announced_value == Decimal("499144082")
    assert a.value_type == "single_award"
    assert a.contract_type == "cost-plus-fixed-fee"
    assert "logistical support" in a.description and "H-47" in a.description
    assert a.program_name == "H-47 Chinook"
    assert [i.identifier for i in a.identifiers if i.identifier_type == "piid"] == ["W58RGZ-14-D-0075"]
    assert a.completion_date == date(2019, 12, 31)
    assert a.bid_count == 1
    assert a.action_type == "new_award"
    assert a.contracting_office == "Army Contracting Command"
    assert "The Boeing Co., Philadelphia, Pennsylvania, was awarded a $499,144,082" in seg.raw_text


# ------------------------------------------------------ edge cases ----------
def test_collective_ceiling_not_multiplied(sep26_html):
    _, awards = awards_of(sep26_html)
    a = awards[1][1]
    assert [c.published_name for c in a.companies] == [
        "Alpha Construction Group LLC", "Beta Builders Inc.", "Gamma Federal Services Corp."]
    assert a.announced_value == Decimal("250000000")
    assert a.value_type == "collective_ceiling"
    assert a.is_collective and a.is_idiq and a.is_multiple_award
    # company-specific contract numbers are attached to the right company
    assert {c.published_name: c.company_contract_number for c in a.companies}["Beta Builders Inc."] == "W9126G-14-D-0102"
    assert a.bid_count == 9


def test_modification_with_parent_and_work_percentages(sep26_html):
    _, awards = awards_of(sep26_html)
    seg, a = awards[2]
    assert len(seg.paragraphs) == 2  # continuation paragraph merged into the award
    assert a.action_type == "modification" and a.is_modification
    assert a.parent_contract_number == "N00024-12-C-5300"
    assert a.modification_number == "P00012"
    assert a.value_type == "modification_amount" and a.announced_value == Decimal("25000000")
    assert a.obligated_value == Decimal("12000000")
    assert a.is_sole_source is True
    work = [(l.city, l.work_percentage) for l in a.locations if l.location_type == "work"]
    assert work == [("Tewksbury", Decimal("60")), ("Moorestown", Decimal("30")), ("San Diego", Decimal("10"))]
    assert a.completion_date is None and a.completion_date_precision == "month"  # month-only never expanded
    assert a.contracting_office_location == "Washington, District of Columbia"


def test_option_exercise_and_affiliation_and_small_business(sep26_html):
    _, awards = awards_of(sep26_html)
    a = awards[3][1]
    c = a.companies[0]
    assert c.published_name == "Sikorsky Aircraft Corp."
    assert c.affiliation_text == "a Lockheed Martin Co."  # published evidence, not inferred ownership
    assert c.small_business_marker is True
    assert a.action_type == "option_exercise" and a.value_type == "option_amount"


def test_one_contractor_multiple_identifiers_and_unusual_punctuation(sep26_html):
    _, awards = awards_of(sep26_html)
    a = awards[4][1]
    assert a.companies[0].published_name == "L-3 Communications Corp., Integrated Systems L.P."
    ids = {(i.identifier, i.identifier_type) for i in a.identifiers}
    assert ("SPE4A1-14-D-0033", "piid") in ids and ("SPE4A1-14-D-0033-0001", "order") in ids
    assert a.program_name is None  # "L-3" in a company name is not a program
    assert a.value_type == "maximum" and a.announced_value == Decimal("150000000")
    assert a.action_type == "new_award" and a.is_order
    assert a.funding_fiscal_years == "2014,2015,2016,2017"
    assert awards[5][1].companies[0].published_name == "AT&T Government Solutions Inc."


def test_multiple_dollar_values_typed_not_largest(sep29_html):
    _, awards = awards_of(sep29_html)
    a = awards[0][1]
    types = [(str(x.value), x.amount_type) for x in a.amounts]
    assert types == [("68150000.00", "modification"), ("2845000000.00", "cumulative"),
                     ("3100000000.00", "total_with_options"), ("20000000.00", "obligated")]
    assert a.announced_value == Decimal("68150000")  # not the largest number
    assert a.cumulative_value == Decimal("2845000000") and a.total_with_options_value == Decimal("3100000000")
    assert a.funding_fiscal_years == "2014,2015"


def test_missing_amount_is_null_and_flagged(sep29_html):
    _, awards = awards_of(sep29_html)
    a = awards[1][1]
    assert a.announced_value is None and a.value_type is None
    assert "announced_value" in a.missing_fields
    assert any(code == "missing_amount" for _, code, _ in a.review_reasons)


def test_multi_paragraph_contractor_list(sep29_html):
    _, awards = awards_of(sep29_html)
    seg, a = awards[2]
    assert len(seg.paragraphs) == 3
    assert [c.published_name for c in a.companies] == [
        "Epsilon Systems Solutions, Inc.", "Zeta-Omega Technologies, LLC", "Kappa/Sigma JV"]
    assert a.companies[2].is_joint_venture
    assert a.value_type == "collective_ceiling" and a.bid_count == 14


def test_two_untyped_amounts_flagged_ambiguous(sep29_html):
    _, awards = awards_of(sep29_html)
    a = awards[3][1]
    assert a.announced_value == Decimal("112000000")
    assert "announced_value" in a.ambiguous_fields
    assert a.contract_type == "fixed-price-incentive-fee; cost-plus-fixed-fee"
    assert [(l.city, l.work_percentage) for l in a.locations if l.location_type == "work"] == [
        ("Pascagoula", Decimal("75")), ("Bath", Decimal("25"))]


def test_correction_notice(sep29_html):
    _, awards = awards_of(sep29_html)
    seg, a = awards[4]
    assert seg.segment_type == "correction"
    assert a.action_type == "correction" and a.is_correction
    assert a.announced_value is None  # corrections never carry counted value
    assert a.corrected_reference_date == date(2014, 9, 26)
    assert a.companies[0].published_name == "Raytheon Co., Integrated Defense Systems"
    assert [i.identifier for i in a.identifiers] == ["N00024-12-C-5300"]


def test_us_prefixed_office_not_truncated(sep29_html):
    _, awards = awards_of(sep29_html)
    assert awards[5][1].contracting_office == "U.S. Special Operations Command"


# ------------------------------------------------------- unit helpers -------
def test_sentence_split_respects_abbreviations():
    s = split_sentences("The Boeing Co., Philadelphia, was awarded $1. Work ends Dec. 31, 2019. U.S. Army is the activity.")
    assert len(s) == 3


@pytest.mark.parametrize("phrase,typ", [
    ("was awarded a $50,000,000 firm-fixed-price contract", "announced"),
    ("was awarded a maximum $150,000,000 contract", "ceiling"),
    ("funds in the amount of $12,000,000 were obligated at time of award", "obligated"),
    ("was awarded a $25,000,000 modification to contract", "modification"),
    ("has been awarded a $150 million maximum contract", "announced"),
])
def test_amount_semantics(phrase, typ):
    am = find_amounts(phrase)[0]
    assert am.amount_type == typ


def test_amount_with_scale_word():
    assert find_amounts("a $1.2 billion contract")[0].value == Decimal("1200000000.00")


def test_company_list_new_york_new_york():
    comps, _ = parse_company_list("Acme Analytics Inc., New York, New York; and Beta LLC, Washington, District of Columbia")
    assert [(c.published_name, c.city, c.state) for c in comps] == [
        ("Acme Analytics Inc.", "New York", "New York"), ("Beta LLC", "Washington", "District of Columbia")]


def test_company_list_city_glued_to_name():
    cases = {
        "Palantir USG Inc. Palo Alto, California": ("Palantir USG Inc.", "Palo Alto"),
        "Honeywell International Inc. of Phoenix, Arizona": ("Honeywell International Inc.", "Phoenix"),
        "Hexagon US Federal Inc. - Huntsville, Alabama": ("Hexagon US Federal Inc.", "Huntsville"),
        # a division name, not a city: left alone
        "Huntington Ingalls Inc. Newport News Shipbuilding, Virginia":
            ("Huntington Ingalls Inc. Newport News Shipbuilding", None),
    }
    for subject, expected in cases.items():
        c = parse_company_list(subject)[0][0]
        assert (c.published_name, c.city) == expected


def test_independent_awards_in_one_block_split():
    text = ("Alpha Inc., Dayton, Ohio, was awarded a $10,000,000 firm-fixed-price contract for radar parts "
            "(FA8600-14-C-0001). Beta Corp., Tulsa, Oklahoma, was awarded a $5,000,000 firm-fixed-price contract "
            "for radar repair (FA8600-14-C-0002).")
    awards = extract_block(text)
    assert [a.companies[0].published_name for a in awards] == ["Alpha Inc.", "Beta Corp."]
    assert [a.announced_value for a in awards] == [Decimal("10000000"), Decimal("5000000")]


def test_never_invents_values():
    a = extract_award("Gamma Services, Austin, Texas, was awarded a contract for consulting.")
    assert a.announced_value is None and a.completion_date is None and a.bid_count is None
    assert a.identifiers == [] and a.contracting_office is None


def test_scale_word_after_full_number_is_not_multiplied():
    a = extract_award("IT Consulting Partners LLC, Jackson, Wyoming (H92415-22-D-0002), was awarded a new contract "
                      "for a graph solution, with a maximum ceiling of $49,000,000 million.")
    assert a.announced_value == Decimal("49000000")
    assert any(code == "amount_scale_conflict" for _, code, _ in a.review_reasons)


def test_per_company_amounts_sum_without_inventing_a_total():
    a = extract_block("Equilon Enterprises doing business as Shell Oil Products U.S., Houston, Texas "
                      "(SPE602-18-D-0466; $582,660,390); BP Products North America Inc., Chicago, Illinois "
                      "(SPE602-18-D-0474; $170,715,973), have been awarded fixed-price contracts for fuel.")[0]
    assert a.value_type == "sum_of_allocations" and a.announced_value == Decimal("753376363")
    assert [c.allocation_amount for c in a.companies] == [Decimal("582660390"), Decimal("170715973")]


def test_small_business_stars_inside_name():
    a = extract_block("Federal Prison Industries,** doing business as UNICOR, Washington, D.C., has been awarded "
                      "a maximum $20,748,291 firm-fixed-price contract for equipment.")[0]
    c = a.companies[0]
    assert c.published_name == "Federal Prison Industries, doing business as UNICOR" and c.small_business_marker


def test_euro_amount_keeps_currency():
    a = extract_block("RAMSys GmbH, Ottobrunn, Germany, is awarded a €10,639,888 firm-fixed-price order for parts.")[0]
    assert a.currency == "EUR" and a.announced_value == Decimal("10639888")


def test_new_award_published_as_cumulative_total_counts_as_ceiling():
    """Real wording (Army, 2026-03-13): a new award stated only as a 'cumulative total'."""
    text = ("Anduril Industries Inc., Costa Mesa, California, was awarded a firm-fixed-price contract with a "
            "cumulative total of $20,000,000,000 to consolidate current and future commercial solutions. Work "
            "locations and funding will be determined with each order, with an estimated completion date of "
            "March 12, 2036. U.S. Army Contracting Command, Aberdeen Proving Ground, Maryland, is the "
            "contracting activity (W9128Z-26-D-A001).")
    (a,) = extract_block(text)
    assert a.announced_value == Decimal("20000000000")
    assert a.value_type == "maximum"
    assert any(r[1] == "cumulative_total_as_award_value" for r in a.review_reasons)


def test_modification_cumulative_total_still_not_counted():
    text = ("Acme Corp., Dayton, Ohio, has been awarded a $5,000,000 modification (P00004) to previously awarded "
            "contract FA8650-20-C-1234, bringing the cumulative total of the contract to $50,000,000. The Air "
            "Force Research Laboratory, Wright-Patterson Air Force Base, Ohio, is the contracting activity.")
    (a,) = extract_block(text)
    assert a.announced_value == Decimal("5000000")


def test_other_transaction_piid_recognized():
    """OTAs use '9' as the instrument type (HQ0883-25-9-0001); they must become contract identifiers."""
    from backend.parsers.extract import PIID_RE
    m = PIID_RE.search("production other transaction agreement (HQ0883-25-9-0001) with a value of")
    assert m and m.group(3) == "9"
    assert PIID_RE.search("N000242596305").group(1) == "N00024"
    assert PIID_RE.search("phone 555-25-9-0001") is None
