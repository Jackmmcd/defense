"""Regression tests for issues found by the 2026-11-19 scraper accuracy audit
(reports/scraper_accuracy_audit.md). Each test reproduces a confirmed discrepancy."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.audit.independent import enumerate_entries
from backend.parsers.article import parse_article_html
from backend.parsers.extract import extract_block
from backend.parsers.segment import segment_blocks
from backend.validation.validate import restatement_links

REAL = Path(__file__).parent / "fixtures" / "real"


def extracted(article_id: int):
    html = (REAL / f"article_{article_id}.html").read_text(encoding="utf-8")
    pa = parse_article_html(html)
    out = []
    for s in segment_blocks(pa.blocks):
        if s.segment_type != "note":
            out.extend(extract_block(s.flat_text, s.segment_type, s.confidence))
    return html, out


# ---------------------------------------------------------------- page formats
@pytest.mark.parametrize("article_id,expected", [
    (1110160, 12),   # Mar 10, 2017: entries separated by <br> inside <div>; previously 0 extracted
    (1407632, 3),    # Jan 3, 2018: last entry in a <div> instead of <p>; previously 2 extracted
])
def test_div_and_br_formatted_pages_fully_extracted(article_id, expected):
    html, awards = extracted(article_id)
    assert len(enumerate_entries(html).entries) == expected      # independent count
    assert len(awards) == expected


def test_old_format_agency_headings_detected():
    html = (REAL / "article_1110160.html").read_text(encoding="utf-8")
    heads = {s.agency_heading for s in segment_blocks(parse_article_html(html).blocks) if s.segment_type == "award"}
    assert {"ARMY", "NAVY", "AIR FORCE", "DEFENSE LOGISTICS AGENCY"} <= heads


# ---------------------------------------------------------------- award verbs
@pytest.mark.parametrize("text,company,value", [
    ("Sodexo Management Inc., Gaithersburg, Maryland, is receiving $17,228,710 for modification P00058 under a "
     "previously awarded contract M00027-11-C-0001.", "Sodexo Management Inc.", "17228710"),
    ("Kapili Services LLC,* Orlando, Florida, will receive a $7,496,161 fixed-price contract for base operations.",
     "Kapili Services LLC", "7496161"),
    ("Leidos Inc., Reston, Virginia, issued a contract modification (HDTRA1-17-C-0019-P00021) to increase the "
     "ceiling by $16,000,000 for research.", "Leidos Inc.", "16000000"),
    ("Gentex Corp., Simpson, Pennsylvania, was a awarded a $95,000,000 maximum contract for helmets.",
     "Gentex Corp.", "95000000"),
    ("Dynetics Inc., Huntsville, Alabama, been awarded a $32,461,184 cost-plus-fixed-fee contract for research.",
     "Dynetics Inc.", "32461184"),
    ("Synensys LLC, Peachtree City, Georgia, is competitively awarded a $9,164,878 contract for safety services.",
     "Synensys LLC", "9164878"),
])
def test_previously_unrecognized_award_verbs(text, company, value):
    awards = extract_block(text)
    assert len(awards) == 1
    assert awards[0].companies[0].published_name == company
    assert awards[0].announced_value == Decimal(value)


# ---------------------------------------------------------------- restatements
def act(id_, d, value, piids, action="new_award", value_type="maximum", mod=None, desc="supplies", article=None):
    return SimpleNamespace(id=id_, article_id=article or id_, announcement_date=d, announced_value=Decimal(value),
                           currency="USD", action_type=action, value_type=value_type, modification_number=mod,
                           description=desc,
                           identifiers=[SimpleNamespace(normalized_identifier=p, identifier_type="piid") for p in piids])


def test_single_vendor_maximums_with_same_value_are_not_restatements():
    # DLA awards each vendor its own $15M maximum contract: different contracts, both count.
    a = act(1, date(2016, 7, 27), 15_000_000, ["SPE2DE16D0001"], desc="various optical lenses")
    b = act(2, date(2017, 9, 21), 15_000_000, ["SPE2DE17D0002"], desc="general consumable dental supplies")
    assert restatement_links([a, b]) == {}


def test_numbered_option_of_equal_value_is_additional_not_restatement():
    a = act(1, date(2020, 1, 10), 4_000_000, ["N0002420C1111"], action="option_exercise", value_type="option_amount", mod="P00004")
    b = act(2, date(2021, 1, 12), 4_000_000, ["N0002420C1111"], action="option_exercise", value_type="option_amount", mod="P00009")
    assert restatement_links([a, b]) == {}


def test_same_contract_number_and_value_reannounced_years_later_is_restatement():
    # AFCAP: identical PIIDs and $6.4B ceiling announced Apr 2020 and again Apr 2024 (beyond the 2-year window).
    a = act(1, date(2020, 4, 6), 6_400_000_000, ["FA805120D0001", "FA805120D0002"], value_type="collective_ceiling")
    b = act(2, date(2024, 4, 26), 6_400_000_000, ["FA805120D0001", "FA805120D0002"], value_type="collective_ceiling")
    assert restatement_links([a, b]) == {2: (1, restatement_links([a, b])[2][1])}


def test_shared_ceiling_onramp_with_new_contract_numbers_is_restatement():
    a = act(1, date(2024, 9, 30), 33_164_000_000, ["FA807525D0001"], value_type="collective_ceiling",
            desc="engineering and technical support services")
    b = act(2, date(2024, 11, 14), 33_164_000_000, ["FA807525D0014"], value_type="collective_ceiling",
            desc="engineering and technical support services")
    assert 2 in restatement_links([a, b])


def test_shared_ceiling_with_different_description_is_not_restatement():
    a = act(1, date(2024, 1, 5), 99_000_000, ["W912DY24D0001"], value_type="collective_ceiling", desc="munitions demilitarization")
    b = act(2, date(2024, 6, 5), 99_000_000, ["W912DY24D0020"], value_type="collective_ceiling", desc="environmental remediation services")
    assert restatement_links([a, b]) == {}


# ---------------------------------------------------------------- merges
def test_award_starting_with_the_company_is_not_merged_into_previous():
    """2023-05-30: 'PRIDE Industries ... (W911RX-23-D-0001). The Solution Foundry LLC,* Woodstock, Georgia, was
    awarded a $73,000,000 ...' had become one record; 2017-02-28: '... (N00189-17-D-Z016). The Boeing Co., Seattle,
    Washington, is being awarded ...' likewise."""
    text = ("PRIDE Industries, Roseville, California, was awarded a $128,293,763 firm-fixed-price contract for repair "
            "and maintenance support. Bids were solicited via the internet with one received. U.S. Army 418th Contracting "
            "Support Brigade, Fort Cavazos, Texas, is the contracting activity (W911RX-23-D-0001). The Solution Foundry LLC,* "
            "Woodstock, Georgia, was awarded a $73,000,000 firm-fixed-price contract to support environmental management. "
            "Army Contracting Command, Rock Island Arsenal, Illinois, is the contracting activity (W912BV-23-D-0016).")
    awards = extract_block(text)
    assert [a.companies[0].published_name for a in awards] == ["PRIDE Industries", "The Solution Foundry LLC"]
    assert [a.announced_value for a in awards] == [Decimal("128293763"), Decimal("73000000")]


def test_the_contract_sentence_still_continues_the_award():
    awards = extract_block("Acme Corp., Dayton, Ohio, was awarded a $10,000,000 contract for parts. The contract "
                           "was awarded via full and open competition, Dayton, Ohio, with three offers received.")
    assert len(awards) == 1


@pytest.mark.parametrize("text,company,value", [
    ("Dawson Federal Inc., San Antonio, Texas, will exercise a $7,351,162 third option year contract (HT0011-17-C-AC07 "
     "P0007) under existing contract number HT0011-17-C-AC07.", "Dawson Federal Inc.", "7351162"),
    ("Chenega Reliable Services LLC, San Antonio, Texas, has been a warded a ceiling $45,000,000 firm-fixed-price contract "
     "for clinical healthcare services.", "Chenega Reliable Services LLC", "45000000"),
    ("Quantico Tactical, Aberdeen, North Carolina (FA8629-20-D-5059); and Rapid Response Defense Systems Inc., Irvine, "
     "California (FA8629-20-D-5060), have collectively been awarded a $950,000,000, 10-year, multiple-award contract.",
     "Quantico Tactical", "950000000"),
])
def test_withheld_record_phrasings_now_parse(text, company, value):
    a = extract_block(text)[0]
    assert a.companies[0].published_name == company and a.announced_value == Decimal(value)
