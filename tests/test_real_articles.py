"""Regression tests on REAL archived announcements (see tests/fixtures/real/README.md)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from backend.parsers.article import parse_article_html
from backend.parsers.extract import extract_block
from backend.parsers.segment import segment_blocks

REAL = Path(__file__).parent / "fixtures" / "real"


def awards(article_id: int):
    pa = parse_article_html((REAL / f"article_{article_id}.html").read_text(encoding="utf-8"))
    out = []
    for s in segment_blocks(pa.blocks):
        if s.segment_type != "note":
            out.extend((s, a) for a in extract_block(s.flat_text, s.segment_type, s.confidence))
    return pa, out


def find(items, prefix):
    return next(a for _, a in items if a.raw_text.startswith(prefix))


@pytest.mark.parametrize("aid,expected_date,expected_awards", [
    # hand-counted award paragraphs in each announcement
    (4552684, date(2026, 7, 22), 15), (4554053, date(2026, 7, 23), 17), (4556787, date(2026, 7, 27), 14),
])
def test_real_articles_parse_completely(aid, expected_date, expected_awards):
    pa, items = awards(aid)
    assert pa.announcement_date == expected_date and pa.external_article_id == aid
    assert pa.body_selector == "div.body"  # the page-wide <form> wrapper is not stripped
    assert len(items) == expected_awards
    # no award paragraph is left unattached
    notes = [s for s in segment_blocks(pa.blocks) if s.segment_type == "note"]
    assert all(n.raw_text.lstrip().startswith("*") for n in notes)


def test_will_compete_collective_ceiling():
    _, items = awards(4552684)
    a = find(items, "Parsons Government Services")
    assert len(a.companies) == 7 and a.value_type == "collective_ceiling"
    assert a.announced_value == Decimal("249000000")
    assert a.companies[4].published_name == "Alpha Facilities Solutions LLC" and a.companies[4].small_business_marker
    assert a.companies[6].state == "District of Columbia"


def test_period_typo_in_company_name():
    _, items = awards(4552684)
    a = find(items, "Northrop Grumman Systems Corp., Aerospace Systems")
    assert a.companies[0].published_name == "Northrop Grumman Systems Corp., Aerospace Systems"
    assert a.companies[0].city == "Melbourne"
    assert a.value_type == "maximum" and a.announced_value == Decimal("1196000000")
    assert a.contract_type == "cost-no-fee"
    work = [l for l in a.locations if l.location_type == "work"]
    assert len(work) == 11 and work[1].city == "St. Augustine"


def test_correction_names_company_and_never_carries_value():
    _, items = awards(4552684)
    a = find(items, "CORRECTION")
    assert a.action_type == "correction" and a.announced_value is None
    assert a.companies[0].published_name == "The Raytheon Co."
    assert a.corrected_reference_date == date(2026, 7, 21)


def test_awardee_added_and_sharing_and_unclosed_parens():
    _, items = awards(4554053)
    added = find(items, "UPDATE: Buffalo Supply")
    assert added.action_type == "awardee_added"
    assert added.companies[0].published_name == "Buffalo Supply Inc." and added.companies[0].small_business_marker
    assert added.companies[0].allocation_amount == Decimal("42000000")
    shared = find(items, "The Coca-Cola Co.")
    assert len(shared.companies) == 2 and shared.value_type == "collective_ceiling"
    sechan = find(items, "Sechan Electronics")
    assert [i.identifier for i in sechan.identifiers] == ["SPRDL1-26-D-0037"]
    metrea = find(items, "Metrea Strategic Mobility")
    assert [c.state for c in metrea.companies] == ["California", "Virginia"]
    assert metrea.value_type == "collective_ceiling"  # "aggregate ceiling for all contracts"


def test_parenthetical_inside_company_name():
    _, items = awards(4554053)
    a = find(items, "Segers Aero Corp.")
    assert [c.published_name for c in a.companies] == ["Segers Aero Corp.", "Standard Aero (San Antonio) Inc.", "Turbopower LLC"]


def test_placeholder_bid_count_kept_as_published():
    _, items = awards(4554053)
    assert find(items, "Civil-Military Innovation Institute").bid_count == 999


def test_small_business_marker_after_name():
    _, items = awards(4556787)
    a = find(items, "Altech Inc.")
    assert a.companies[0].published_name == "Altech Inc." and a.companies[0].city == "Texarkana"
    assert a.companies[0].small_business_marker


def test_solicitations_are_not_contracts():
    _, items = awards(4554053)
    a = find(items, "UPDATE: Buffalo Supply")
    kinds = {i.identifier: i.identifier_type for i in a.identifiers}
    assert kinds["SPE2DH-21-R-0002"] == "solicitation" and kinds["SPE2D1-26-D-0011"] == "piid"
