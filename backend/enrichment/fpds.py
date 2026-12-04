"""FPDS (Federal Procurement Data System) public ATOM feed: Other Transaction records.

Other Transaction agreements (OTAs, 10 U.S.C. 4021/4022) are not FAR contracts. They are often
missing from the daily DoD contract announcements and USAspending.gov does not carry them, but
DoD reports them to FPDS. The public ATOM feed needs no key:

    https://www.fpds.gov/ezsearch/FEEDS/ATOM?FEEDNAME=PUBLIC&q=<query>&start=<offset>

One query returns all three OT record kinds (agreements, orders under OT IDVs, and OT IDVs):

    AWARD_TYPE:"OTHER TRANSACTION" DEPARTMENT_ID:"9700" SIGNED_DATE:[2025/05/01,2025/05/31]

Results come 10 per page; the "last" link gives the final offset. SIGNED_DATE matches the
signature date of each transaction (base award or modification), so harvesting consecutive
windows collects every transaction exactly once.

This module only builds queries and parses responses. Requests go through PoliteClient (honest
User-Agent, robots.txt, <= 1 request/second, backoff).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

FEED_URL = "https://www.fpds.gov/ezsearch/FEEDS/ATOM?FEEDNAME=PUBLIC&q={q}&start={start}"
ATOM = "{http://www.w3.org/2005/Atom}"
NS = "{https://www.fpds.gov/FPDS}"
PAGE_SIZE = 10
DOD_DEPARTMENT_ID = "9700"

KIND_BY_ACTION = {
    "OTHER TRANSACTION AGREEMENT": "agreement",
    "OTHER TRANSACTION ORDER": "order",
    "OTHER TRANSACTION IDV": "idv",
}


def ot_query(start: date, end: date, department_id: str = DOD_DEPARTMENT_ID) -> str:
    return (f'AWARD_TYPE:"OTHER TRANSACTION" DEPARTMENT_ID:"{department_id}" '
            f'SIGNED_DATE:[{start:%Y/%m/%d},{end:%Y/%m/%d}]')


def feed_url(query: str, start: int = 0) -> str:
    return FEED_URL.format(q=quote(query), start=start)


@dataclass
class FeedPage:
    entries: list[ET.Element]
    last_start: int | None          # offset of the final page; None when the feed has a single page
    entry_xml: list[str] = field(default_factory=list)


_ENTRY_RE = re.compile(r"<entry>.*?</entry>", re.S)


def parse_feed(text: str) -> FeedPage:
    root = ET.fromstring(text)
    last = None
    for link in root.findall(f"{ATOM}link"):
        if link.get("rel") == "last":
            m = re.search(r"[?&]start=(\d+)", link.get("href") or "")
            if m:
                last = int(m.group(1))
    entries = root.findall(f"{ATOM}entry")
    raw = _ENTRY_RE.findall(text)
    if len(raw) != len(entries):        # keep raw XML aligned with parsed entries, or not at all
        raw = []
    return FeedPage(entries, last, raw)


# ---------------------------------------------------------------------------
# entry parsing
# ---------------------------------------------------------------------------
def _t(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    x = el.find(_ns(path))
    if x is None or x.text is None:
        return None
    v = x.text.strip()
    return v or None


def _a(el: ET.Element | None, path: str, attr: str) -> str | None:
    if el is None:
        return None
    x = el.find(_ns(path))
    return None if x is None else (x.get(attr) or None)


def _ns(path: str) -> str:
    return "/".join(f"{NS}{p}" if p and p != "." else p for p in path.split("/"))


def _date(v: str | None) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        return None


def _money(v: str | None) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(v)
    except InvalidOperation:
        return None


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v else None
    except ValueError:
        return None


def natural_key(agency_id: str | None, piid: str, mod: str | None, ref_idv_piid: str | None) -> str:
    return f"{agency_id or ''}|{piid}|{mod or '0'}|{ref_idv_piid or ''}"


def parse_entry(entry: ET.Element) -> dict | None:
    """One ATOM entry -> a flat dict of FpdsOtTransaction columns, or None if not an OT record."""
    content = entry.find(f"{ATOM}content")
    if content is None or len(content) == 0:
        return None
    rec = content[0]
    tag = rec.tag.replace(NS, "")
    if tag not in ("OtherTransactionAward", "OtherTransactionIDV"):
        return None
    idv = tag == "OtherTransactionIDV"
    id_el = rec.find(_ns("OtherTransactionIDVID/OtherTransactionIDVContractID" if idv
                         else "OtherTransactionAwardID/OtherTransactionAwardContractID"))
    ref = None if idv else rec.find(_ns("OtherTransactionAwardID/referencedIDVID"))
    piid = _t(id_el, "PIID")
    if not piid:
        return None
    d = rec.find(_ns("contractDetail"))
    action_desc = _a(d, "contractData/contractActionType", "description")
    kind = KIND_BY_ACTION.get((action_desc or "").upper(), "idv" if idv else "agreement")
    vendor = d.find(_ns("vendor")) if d is not None else None
    site = vendor.find(_ns("vendorSiteDetails")) if vendor is not None else None
    loc = site.find(_ns("vendorLocation")) if site is not None else None
    uei = site.find(_ns("entityIdentifiers/vendorUEIInformation")) if site is not None else None
    consortia = _t(d, "consortiaInformation/consortiaFlag")
    link = entry.find(f"{ATOM}link")
    agency_id = _t(id_el, "agencyID")
    mod = _t(id_el, "modNumber") or "0"
    ref_piid = _t(ref, "PIID")
    return {
        "natural_key": natural_key(agency_id, piid, mod, ref_piid),
        "record_kind": kind,
        "agency_id": agency_id,
        "piid": piid.upper(),
        "mod_number": mod,
        "referenced_idv_agency_id": _t(ref, "agencyID"),
        "referenced_idv_piid": ref_piid.upper() if ref_piid else None,
        "action_type_code": _t(d, "contractData/contractActionType"),
        "action_type_description": action_desc,
        "type_of_agreement": _t(d, "contractData/typeOfAgreement"),
        "reason_for_modification": _a(d, "contractData/reasonForModification", "description"),
        "description": _t(d, "contractData/descriptionOfContractRequirement"),
        "nontraditional_participation": _a(d, "contractData/nonTraditionalGovernmentContractorParticipation",
                                           "description"),
        "signed_date": _date(_t(d, "relevantContractDates/signedDate")),
        "effective_date": _date(_t(d, "relevantContractDates/effectiveDate")),
        "current_completion_date": _date(_t(d, "relevantContractDates/currentCompletionDate")),
        "ultimate_completion_date": _date(_t(d, "relevantContractDates/ultimateCompletionDate")),
        "fiscal_year": _int(_t(d, "relevantContractDates/fiscalYear")),
        "obligated_amount": _money(_t(d, "dollarValues/obligatedAmount")),
        "base_and_exercised_value": _money(_t(d, "dollarValues/baseAndExercisedOptionsValue")),
        "base_and_all_options_value": _money(_t(d, "dollarValues/baseAndAllOptionsValue")),
        "non_government_dollars": _money(_t(d, "dollarValues/nonGovernmentalDollars")),
        "total_obligated_amount": _money(_t(d, "totalDollarValues/totalObligatedAmount")),
        "total_base_and_exercised_value": _money(_t(d, "totalDollarValues/totalBaseAndExercisedOptionsValue")),
        "total_base_and_all_options_value": _money(_t(d, "totalDollarValues/totalBaseAndAllOptionsValue")),
        "contracting_agency_code": _t(d, "purchaserInformation/contractingOfficeAgencyID"),
        "contracting_agency_name": _a(d, "purchaserInformation/contractingOfficeAgencyID", "name"),
        "contracting_office_code": _t(d, "purchaserInformation/contractingOfficeID"),
        "contracting_office_name": _a(d, "purchaserInformation/contractingOfficeID", "name"),
        "funding_agency_name": _a(d, "purchaserInformation/fundingRequestingAgencyID", "name"),
        "funding_office_name": _a(d, "purchaserInformation/fundingRequestingOfficeID", "name"),
        "psc_code": _t(d, "PSCCode"),
        "psc_description": _a(d, "PSCCode", "description"),
        "vendor_name": _t(vendor, "vendorHeader/vendorName") if vendor is not None else None,
        "uei": _t(uei, "UEI"),
        "uei_legal_name": _t(uei, "UEILegalBusinessName"),
        "parent_uei": _t(uei, "ultimateParentUEI"),
        "parent_uei_name": _t(uei, "ultimateParentUEIName"),
        "cage_code": _t(site, "entityIdentifiers/cageCode"),
        "vendor_city": _t(loc, "city"),
        "vendor_state": _t(loc, "state"),
        "vendor_country": _t(loc, "countryCode"),
        "is_consortium": None if consortia is None else consortia.upper() == "Y",
        "extent_competed": _a(d, "competition/extentCompeted", "description"),
        "solicitation_procedures": _a(d, "competition/solicitationProcedures", "description"),
        "fpds_status": _a(d, "transactionInformation/status", "description"),
        "fpds_last_modified": _t(d, "transactionInformation/lastModifiedDate"),
        "fpds_url": link.get("href") if link is not None else None,
    }
