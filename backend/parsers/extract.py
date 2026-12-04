"""Deterministic, rule-based extraction of award records from a segmented block.

Nothing here invents data: every populated field has a supporting evidence
string taken verbatim from the block, and anything that cannot be found is left
as None and listed in `missing_fields`.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache

import yaml

from backend.config import CONFIG_DIR, PARSER_VERSION
from backend.parsers.geo import classify_region, is_region
from backend.parsers.money import AMOUNT_RE, Amount, find_amounts, fiscal_years, parse_amount
from backend.parsers.segment import AWARD_VERB_RE, AWARDEE_ADDED_RE, CORRECTION_RE
from backend.parsers.text_utils import clean_ws, parse_date_phrase, split_sentences, word_to_int

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------
# DoD PIID: 6-char DoDAAC (letter first, contains a digit) + FY + instrument type + serial.
# Instrument type is a letter for FAR instruments, or "9" for Other Transaction agreements
# (DFARS 204.1603), e.g. HQ0883-25-9-0001.
PIID_RE = re.compile(
    r"\b([A-Z](?=[A-Z0-9]{5})(?=[A-Z]*\d)[A-Z0-9]{5})-?(\d{2})-?([A-Z9])-?([A-Z0-9]{4})(?:-?([A-Z0-9]{4}))?\b"
)
MOD_NUM_RE = re.compile(r"\b(P\d{5}|A\d{5}|P\d{4})\b")
ORDER_NUM_RE = re.compile(r"\b(?:task|delivery)\s+order\s+(?:number\s+|no\.\s+)?\(?((?=[A-Z0-9]*\d)[A-Z0-9]{4}(?:-[A-Z0-9]+)?)\b(?!-)\)?", re.I)
# PIID instrument letters used for solicitations (IFB/RFQ/RFP/BAA), not awarded contracts
SOLICITATION_LETTERS = {"B", "Q", "R", "S", "T"}
PARENT_RE = re.compile(
    r"\b(?:to|under|against|on)\s+(?:a\s+|the\s+)?(?:previously[- ]awarded\s+|existing\s+|current\s+|basic\s+)?"
    r"(?:[\w/-]+\s+){0,4}?(?:contract|agreement|order)\s+(?:number\s+|no\.\s+)?\(?(" + PIID_RE.pattern[2:-2] + r")",
    re.I,
)

CONTRACT_TYPES = [
    ("firm-fixed-price", r"firm[- ]fixed[- ]price"),
    ("fixed-price-incentive-fee", r"fixed[- ]price[- ]incentive(?:[- ](?:fee|firm(?:[- ]target)?))?"),
    ("fixed-price-award-fee", r"fixed[- ]price[- ]award[- ]fee"),
    ("fixed-price with economic price adjustment", r"fixed[- ]price(?:[- ]with)?[- ]economic[- ]price[- ]adjustment"),
    ("fixed-price-level-of-effort", r"fixed[- ]price[- ]level[- ]of[- ]effort"),
    ("cost-plus-fixed-fee", r"cost[- ]plus[- ]fixed[- ]fee"),
    ("cost-plus-award-fee", r"cost[- ]plus[- ]award[- ]fee"),
    ("cost-plus-incentive-fee", r"cost[- ]plus[- ]incentive[- ]fee"),
    ("cost-plus-fee", r"cost[- ]plus[- ]fee"),
    ("cost-reimbursable", r"cost[- ]reimburs(?:able|ement)"),
    ("cost-sharing", r"cost[- ]shar(?:ing|e)"),
    ("cost-no-fee", r"cost,?[- ](?:no[- ]fee|only)"),
    ("time-and-materials", r"time[- ]and[- ]materials?"),
    ("labor-hour", r"labor[- ]hours?"),
    ("fixed-price", r"(?<!firm[- ])fixed[- ]price(?![- ](?:incentive|award|with|economic|level))"),
]
CONTRACT_TYPE_RES = [(n, re.compile(r"\b" + p + r"\b", re.I)) for n, p in CONTRACT_TYPES]

IDIQ_RE = re.compile(r"indefinite[- ]delivery[,/ -]+(?:indefinite[- ])?quantity|\bID/?IQ\b|\brequirements contract\b", re.I)
MULTI_AWARD_RE = re.compile(r"\bmultiple[- ]award\b|\bmulti[- ]award\b|\bwill compete for each order\b|\bcompete for (?:task|delivery) orders\b", re.I)
MOD_RE = re.compile(r"\bmodifications?\b|\bmodif(?:ied|ying)\b|\bdefinitiz", re.I)
OPTION_RE = re.compile(r"\bexercis(?:e|ed|ing)\s+(?:an?\s+|the\s+|\w+\s+)?options?\b|\boption(?:s)?\s+(?:exercise|period|year)s?\b|\boption to\b", re.I)
TASK_ORDER_RE = re.compile(r"\btask order\b", re.I)
DELIVERY_ORDER_RE = re.compile(r"\bdelivery order\b", re.I)
EACH_RE = re.compile(r"\b(?:were|have been|are)\s+each\s+(?:been\s+)?(?:being\s+)?awarded\b|\beach\s+(?:received|awarded)\b", re.I)
PLURAL_VERB_RE = re.compile(r"\b(?:were|have been|are being|are)\s+(?:each\s+)?awarded\b", re.I)
CUMULATIVE_AS_AWARD_RE = re.compile(r"\bcontract\s+(?:with|having)\s+an?\s+cumulative\s+(?:total|value)"
                                    r"(?:\s+value)?\s+of\s*$", re.I)
SHARED_RE = re.compile(r"\b(?:combined|shared|collective|aggregate|cumulative)\b(?=[^.]{0,40}\b(?:value|ceiling|maximum|\$))|\bwill (?:compete|share)\b", re.I)

WORK_RE = re.compile(r"\b(?:Work will be performed (?:in|at|on)|Locations? of performance (?:is|are|will be))\s+(.+?)(?=,?\s+(?:with an?\b|and (?:is|are) expected)|\.?\s*$)", re.I)
COMPLETION_RES = [
    re.compile(r"(?:estimated|expected|anticipated)\s+completion\s+date\s+(?:of|is)\s+([^;]{0,30}?\d{4})", re.I),
    re.compile(r"(?:expected|scheduled|estimated|anticipated)\s+to\s+(?:be\s+)?complete(?:d)?\s+(?:by|in|on)\s+([^;]{0,30}?\d{4})", re.I),
    re.compile(r"\bwith\s+an?\s+([^;]{0,30}?\d{4}),?\s+(?:performance\s+)?completion\s+date", re.I),
    re.compile(r"\bcompletion\s+(?:date\s+)?(?:of|by|is)\s+([^;]{0,30}?\d{4})", re.I),
    re.compile(r"\bperformance period (?:through|ending|ends)\s+([^;]{0,30}?\d{4})", re.I),
]
BID_RES = [
    re.compile(r"\b(?:bids?|offers?|proposals?|quotes?|quotations?)\s+(?:were|was)\s+solicited\b[^.]{0,120}?\bwith\s+(?:only\s+)?([\w-]+)\s+(?:\w+\s+)?received\b", re.I),
    re.compile(r"\bwith\s+(?:only\s+)?([\w-]+)\s+(?:bids?|offers?|proposals?|quotes?|quotations?|responses?)\s+received\b", re.I),
    re.compile(r"\b([\w-]+)\s+(?:bids?|offers?|proposals?|quotes?|quotations?)\s+(?:were|was)\s+received\b", re.I),
    re.compile(r"\breceived\s+(?:only\s+)?([\w-]+)\s+(?:bids?|offers?|proposals?|quotes?)\b", re.I),
]
SOLE_SOURCE_RE = re.compile(r"sole[- ]source|not competitively procured|other than full and open competition|2304\s*\(c\)|3204\s*\(a\)|one responsible source", re.I)
COMPETED_RE = re.compile(r"(?<!not )competitively procured|full and open competition|competitive(?:ly)? (?:acquisition|awarded)", re.I)
OFFICE_RES = [
    re.compile(r"^(.{5,250}?),?\s+(?:is|are|was)\s+the\s+contracting\s+(?:activity|agency|office|command)", re.I),
    re.compile(r"\bThe\s+contracting\s+(?:activity|agency|office)\s+is\s+(?:the\s+)?([^.(;]+)", re.I),
]
DESCRIPTION_RES = [
    re.compile(r"\b(?:contract|modification|order|agreement|action|award)\b(?:\s*\([^)]*\))?(?:\s+to\s+(?:a\s+)?(?:previously[- ]awarded\s+)?(?:[\w/-]+\s+){0,4}?contract\s*(?:\([^)]*\)|[A-Z0-9-]{8,})?)?,?\s+(?:for|to provide|to procure|to support|to exercise)\s+(.+)$", re.I),
    re.compile(r"\bto\s+(provide\s+.+|procure\s+.+|support\s+.+|exercise\s+.+)$", re.I),
]
SECONDARY_DESC_RE = re.compile(
    r"^(?:This|The|These)\s+(?:[\w/-]+\s+){0,6}?(?:contract|modifications?|action|order|award|effort|requirement|agreement)s?\s+"
    r"(?:provides? for|is for|will provide|provides|involves|supports|exercises?|adds|increases|procures|extends|"
    r"definitizes|funds|will (?:procure|provide|support|streamline|fund|deliver|enable))\s+(.+)$", re.I)
DESIGNATOR_RE = re.compile(r"\b((?:[A-Z]{1,4}/)?[A-Z]{1,4}-\d{1,3}[A-Z]{0,2})\b")
DESIGNATOR_EXCLUDE = re.compile(r"^(?:COVID|FY|SBIR|STTR|ISO|PL|TS|SP|SPE|H|N|W|FA)-", re.I)
AFFILIATION_RE = re.compile(r"^(?:a|an)\s+(?:wholly[- ]owned\s+)?(?:subsidiary|division|unit|business|company|.*(?:\bCo\.|\bCorp\.|\bInc\.|\b(?:Company|Corporation|subsidiary|division|business|affiliate)\b))", re.I)
JV_RE = re.compile(r"\bjoint venture\b|\bJ\.?V\.?\b|\bJV\b", re.I)
SMALL_BIZ_PREFIX_RE = re.compile(r"^\*+\s*")
PROVINCES = {"Ontario", "Quebec", "British Columbia", "Alberta", "Manitoba", "Nova Scotia", "New Brunswick",
             "Saskatchewan", "Bavaria", "Baden-Wurttemberg", "Queensland", "New South Wales", "Victoria"}


# ---------------------------------------------------------------------------
# Result structures
# ---------------------------------------------------------------------------
@dataclass
class ExtractedCompany:
    order: int
    published_name: str
    published_location: str | None
    city: str | None
    state: str | None
    country: str | None
    affiliation_text: str | None = None
    company_contract_number: str | None = None
    small_business_marker: bool = False
    is_joint_venture: bool = False
    confident_location: bool = True
    # company-specific amount published next to the company, e.g. "(SPE2D1-26-D-0011, $42,000,000)"
    allocation_amount: Decimal | None = None


@dataclass
class ExtractedIdentifier:
    identifier: str
    normalized: str
    identifier_type: str
    published_company_name: str | None
    evidence_text: str


@dataclass
class ExtractedLocation:
    location_type: str
    original_text: str
    city: str | None
    state: str | None
    country: str | None
    work_percentage: Decimal | None


@dataclass
class ExtractedAward:
    sub_order: int
    raw_text: str
    companies: list[ExtractedCompany] = field(default_factory=list)
    amounts: list[Amount] = field(default_factory=list)
    identifiers: list[ExtractedIdentifier] = field(default_factory=list)
    locations: list[ExtractedLocation] = field(default_factory=list)
    announced_value: Decimal | None = None
    announced_value_text: str | None = None
    value_type: str | None = None
    obligated_value: Decimal | None = None
    ceiling_value: Decimal | None = None
    cumulative_value: Decimal | None = None
    total_with_options_value: Decimal | None = None
    currency: str = "USD"
    is_value_shared: bool = False
    contract_type: str | None = None
    action_type: str | None = None
    is_modification: bool = False
    is_option_exercise: bool = False
    is_order: bool = False
    is_idiq: bool = False
    is_multiple_award: bool = False
    is_collective: bool = False
    is_correction: bool = False
    parent_contract_number: str | None = None
    modification_number: str | None = None
    description: str | None = None
    program_name: str | None = None
    program_platform_type: str | None = None
    completion_date: date | None = None
    completion_date_precision: str | None = None
    completion_text: str | None = None
    bid_count: int | None = None
    bid_text: str | None = None
    is_sole_source: bool | None = None
    contracting_office: str | None = None
    contracting_office_location: str | None = None
    funding_fiscal_years: str | None = None
    funding_text: str | None = None
    corrected_reference_text: str | None = None
    corrected_reference_date: date | None = None
    evidence: dict[str, str] = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    ambiguous_fields: list[str] = field(default_factory=list)
    review_reasons: list[tuple[str, str, str]] = field(default_factory=list)  # (field, code, message)
    confidence: float = 1.0
    parser_version: str = PARSER_VERSION

    def to_json(self) -> dict:
        d = asdict(self)

        def conv(o):
            if isinstance(o, Decimal):
                return str(o)
            if isinstance(o, date):
                return o.isoformat()
            if isinstance(o, dict):
                return {k: conv(v) for k, v in o.items()}
            if isinstance(o, (list, tuple)):
                return [conv(v) for v in o]
            return o

        return conv(d)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
@lru_cache
def load_programs() -> list[tuple[str, str, list[re.Pattern]]]:
    data = yaml.safe_load((CONFIG_DIR / "programs.yaml").read_text(encoding="utf-8"))
    return [(p["name"], p.get("platform_type", ""), [re.compile(x) for x in p["patterns"]]) for p in data["programs"]]


def normalize_contract_number(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def format_piid(m: re.Match) -> str:
    base = f"{m.group(1)}-{m.group(2)}-{m.group(3)}-{m.group(4)}"
    return base + (f"-{m.group(5)}" if m.group(5) else "")


def _split_tokens(s: str) -> list[str]:
    """Split on commas that are not inside parentheses."""
    out, depth, buf = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        out.append("".join(buf).strip())
    return [t for t in out if t]


_PAREN_RE = re.compile(r"\s*\(([^()]*)\)\s*")


def _strip_parens(tok: str) -> tuple[str, list[str]]:
    """Pull out parentheticals that carry identifiers/amounts/percentages; keep others
    (e.g. "Standard Aero (San Antonio) Inc.") as part of the published text."""
    inner: list[str] = []

    def take(m: re.Match) -> str:
        if re.search(r"\d|\$", m.group(1)):
            inner.append(m.group(1))
            return " "
        return m.group(0)
    plain = _PAREN_RE.sub(take, tok)
    m = re.search(r"\s*\(([^()]*)$", plain)   # unclosed "(N0042121D0033 (P00025)" in the source
    if m:
        inner.append(m.group(1))
        plain = plain[: m.start()]
    return plain.strip(), inner


def _clean_name(name: str) -> str:
    name = re.sub(r"^(?:and|&)\s+", "", name.strip(), flags=re.I)
    name = re.sub(r"\s+(?:and|&)$", "", name, flags=re.I)
    return name.strip(" ,;:")


def _split_outside_parens(s: str, sep: str) -> list[str]:
    """Split on `sep` only outside parentheses: '(SPE602-18-D-0466; $582,660,390)' stays whole.
    Unbalanced parentheses in the source ('(N0042121D0033 (P00025); and ...') fall back to a plain split."""
    if s.count("(") != s.count(")"):
        return [x.strip() for x in s.split(sep)]
    out, depth, buf = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == sep and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf).strip())
    return out


def _clean_marked_name(name: str) -> tuple[str, bool]:
    """Remove small-business asterisks wherever they appear ('X,** doing business as Y')."""
    small = "*" in name
    name = re.sub(r"\s*\*+\s*", " ", name).replace(" ,", ",")
    return re.sub(r"\s+", " ", name).strip(" ,"), small


# "Palantir USG Inc. Palo Alto, California" (comma missing before the city): the city sits after
# the last legal suffix. Words that read as a business name, not a place, block the split.
_GLUED_CITY_RE = re.compile(
    r"^(?P<name>.+\b(?:Inc\.?|Incorporated|Corp\.|Corporation|Co\.|Company|LLC|L\.L\.C\.|Ltd\.|L\.P\.|LP|PLC|JV))"
    r"(?:\s+of|\s+-)?\s+(?P<city>[A-Z][\w.'-]*(?:\s+(?:[A-Z][\w.'-]*|of|de|la)){0,3})$")
_NOT_CITY_WORDS = {
    "inc", "inc.", "llc", "corp.", "co.", "company", "corporation", "ltd.", "lp", "jv", "group", "systems",
    "services", "solutions", "technologies", "technology", "division", "shipbuilding", "aeronautics",
    "aerospace", "defense", "electronics", "engineering", "international", "industries", "holdings",
    "enterprises", "associates", "partners", "federal", "global", "mission", "space", "sector", "operations",
}


def _split_glued_city(name: str) -> tuple[str, str | None]:
    m = _GLUED_CITY_RE.match(name)
    if not m or any(w.lower() in _NOT_CITY_WORDS for w in m.group("city").split()):
        return name, None
    return m.group("name"), m.group("city")


def parse_company_list(subject: str) -> tuple[list[ExtractedCompany], list[str]]:
    """Parse 'Name, City, State[ (PIID)][; ...]' sequences. Returns (companies, leftover_notes)."""
    subject = clean_ws(subject).strip(" ,;:")
    subject = re.sub(r"^\**\s*(?:UPDATE|CORRECTION|CLARIFICATION)\s*:\s*", "", subject, flags=re.I)
    subject = re.sub(r"^(?:The following|Each of the following)[^:]*:\s*", "", subject, flags=re.I)
    # Real announcements put the small-business marker after the name: "Altech Inc.,* Texarkana"
    subject = re.sub(r",\s*(\*+)\s*", r"\1, ", subject)
    companies: list[ExtractedCompany] = []
    notes: list[str] = []
    chunks = [c for c in _split_outside_parens(subject, ";") if c.strip()] if ";" in subject else [subject]

    def split_missing_comma(tokens: list[str]) -> list[str]:
        """'Magpul Industries Corp.,* Austin Texas' -> city 'Austin' + state 'Texas'."""
        out: list[str] = []
        for i, tok in enumerate(tokens):
            plain, _ = _strip_parens(tok)
            nxt = _strip_parens(tokens[i + 1])[0] if i + 1 < len(tokens) else ""
            done = False
            if i > 0 and not is_region(plain) and not is_region(nxt):
                words = plain.split()
                for k in (3, 2, 1):
                    if len(words) > k and is_region(" ".join(words[-k:])):
                        city = " ".join(words[:-k])
                        out.append(city)
                        out.append(tok.replace(city, "", 1).strip())
                        done = True
                        break
            if not done:
                out.append(tok)
        return out

    def walk(chunk: str):
        tokens = split_missing_comma(_split_tokens(chunk))
        acc: list[tuple[str, list[str]]] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            plain, inner = _strip_parens(tok)
            plain_clean = _clean_name(plain) if not acc else plain.strip()
            nxt_plain = _strip_parens(tokens[i + 1])[0].strip() if i + 1 < len(tokens) else None
            region_state, region_country = classify_region(plain_clean)
            is_reg = bool(region_state or region_country)
            # "New York, New York" / "Washington, District of Columbia": the first is a city
            if is_reg and nxt_plain and is_region(nxt_plain) and acc:
                is_reg = False
            if is_reg and acc:
                name_parts = [a for a, _ in acc]
                inner_all = [x for _, xs in acc for x in xs] + inner
                state, country = region_state, region_country
                city = None
                if len(name_parts) >= 2:
                    city = name_parts.pop()
                    if not state and country and name_parts and len(name_parts) >= 2 and name_parts[-1] in PROVINCES:
                        state = city
                        city = name_parts.pop()
                    elif not state and country and city in PROVINCES and len(name_parts) >= 2:
                        state = city
                        city = name_parts.pop()
                affiliation = None
                if len(name_parts) >= 2 and AFFILIATION_RE.match(name_parts[-1]):
                    affiliation = name_parts.pop()
                name = _clean_name(", ".join(name_parts))
                name, small = _clean_marked_name(name)
                if city is None and state:
                    name, city = _split_glued_city(name)
                piid, alloc = None, None
                for x in inner_all:
                    m = PIID_RE.search(x.upper())
                    if m and piid is None:
                        piid = format_piid(m)
                    am = AMOUNT_RE.search(x)
                    if am and alloc is None and am.group("cur") == "$":
                        alloc = parse_amount(am.group("num"), am.group("mult"))
                loc_parts = [p for p in (city, state if state else None) if p]
                if not state and country:
                    loc_parts = [p for p in (city, country) if p]
                published_location = ", ".join(loc_parts) if loc_parts else None
                if name:
                    companies.append(ExtractedCompany(
                        len(companies), name, published_location, city, state, country, affiliation, piid,
                        small, bool(JV_RE.search(name)), city is not None, alloc,
                    ))
                acc = []
            else:
                acc.append((plain_clean if not acc else plain.strip(), inner))
            i += 1
        if acc:
            name = _clean_name(", ".join(a for a, _ in acc))
            if name and len(name) > 1:
                name, small = _clean_marked_name(name)
                piid = None
                for _, xs in acc:
                    for x in xs:
                        m = PIID_RE.search(x.upper())
                        if m:
                            piid = format_piid(m)
                companies.append(ExtractedCompany(len(companies), name, None, None, None, None, None, piid, small,
                                                  bool(JV_RE.search(name)), False))
                notes.append(f"no location found for '{name}'")

    for ch in chunks:
        walk(ch)
    for i, c in enumerate(companies):
        c.order = i
    return companies, notes


def parse_locations(text: str) -> list[ExtractedLocation]:
    text = text.strip().rstrip(".")
    text = re.sub(r"\)\s*,?\s+and\s+", "); ", text)
    out: list[ExtractedLocation] = []
    parts = re.split(r";\s*(?:and\s+)?", text) if ";" in text else [text]
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Within a part, multiple "City, State" pairs may be joined by ", and"
        tokens = _split_tokens(part)
        acc: list[str] = []
        pct_pending = None
        for i, tok in enumerate(tokens):
            plain, inner = _strip_parens(tok)
            plain = re.sub(r"^(?:and|&)\s+", "", plain.strip(), flags=re.I)
            pct = None
            for x in inner:
                m = re.search(r"(\d+(?:\.\d+)?)\s*(?:percent|%)", x, re.I)
                if m:
                    pct = Decimal(m.group(1))
            nxt = _strip_parens(tokens[i + 1])[0].strip() if i + 1 < len(tokens) else None
            st, co = classify_region(plain)
            # A region followed by another region is a city ("New York, New York").
            if (st or co) and not (nxt and is_region(nxt)):
                city = acc[-1] if acc else None
                original = ", ".join([a for a in acc] + [tok.strip()]) if acc else tok.strip()
                out.append(ExtractedLocation("work", re.sub(r"^(?:and|&)\s+", "", original), city, st, co, pct or pct_pending))
                acc, pct_pending = [], None
            else:
                acc.append(plain)
                pct_pending = pct or pct_pending
        if acc:
            original = ", ".join(acc)
            pct = pct_pending
            out.append(ExtractedLocation("work", original, None, None, None, pct))
    return out


def _first_match(res: list[re.Pattern], text: str) -> re.Match | None:
    for r in res:
        m = r.search(text)
        if m:
            return m
    return None


def _split_office(office: str) -> tuple[str, str | None]:
    office = re.sub(r"\s*\([^)]*\)\s*$", "", office).strip(" ,")
    toks = _split_tokens(office)
    if len(toks) >= 3 and is_region(_strip_parens(toks[-1])[0]):
        return ", ".join(toks[:-2]), ", ".join(toks[-2:])
    if len(toks) == 2 and is_region(toks[-1]):
        return toks[0], toks[1]
    return office, None


# ---------------------------------------------------------------------------
# Main entry points
# ---------------------------------------------------------------------------
def split_independent_awards(text: str) -> list[str]:
    """Split a block into independent award texts when several award-opening
    sentences with distinct contractor subjects appear in one block."""
    sents = split_sentences(text)
    groups: list[list[str]] = []
    for s in sents:
        m = AWARD_VERB_RE.search(s)
        opens = False
        if m and m.start() > 3 and groups:
            subj = s[: m.start()]
            toks = [_strip_parens(t)[0] for t in _split_tokens(subj)]
            # "The Boeing Co., Seattle, Washington, is being awarded ..." opens a new award; only "The"
            # followed by a generic noun ("The contract/modification/award ...") continues the current one.
            # (audit 2026-11-19: excluding every "The ..." sentence merged 2 awards into one record)
            opens = (len(toks) >= 3 and any(is_region(t) for t in toks[1:])
                     and not re.match(r"^(?:This|Each|All|It|These)\b", s)
                     and not re.match(r"^The\s+(?:contract|modification|award|order|work|option|action|"
                                      r"agreement|companies|contractor|government|total|cumulative|U\.S\.\s+Army)\b",
                                      s, re.I))
        if not groups or opens:
            groups.append([s])
        else:
            groups[-1].append(s)
    return [" ".join(g) for g in groups]


_PERIOD_TYPO_RE = re.compile(r"\b([A-Za-z]+)\.\s+([A-Z][A-Za-z .'-]{2,40}),\s+([A-Z][A-Za-z .]{1,30}?),\s")
# Words whose period is an abbreviation, never a typo for a comma ("St. Louis", "Ft. Worth", "Co. Inc.")
_PERIOD_KEEP = {"st", "ft", "mt", "pt", "co", "corp", "inc", "ltd", "jr", "sr", "bros", "no", "dr", "mr", "mrs", "ms"}


def repair_period_typos(text: str) -> str:
    """'Northrop Grumman Systems Corp., Aerospace Systems. Melbourne, Florida, is awarded' -> comma.
    Only rewritten when the words after the period are 'City, <US state or country>,' and an award
    verb follows, and the word before the period is not an abbreviation ('St. Louis')."""
    def fix(m: re.Match) -> str:
        if m.group(1).lower() in _PERIOD_KEEP or len(m.group(1)) <= 2 or m.group(1)[0].islower():
            return m.group(0)
        if is_region(m.group(3)) and AWARD_VERB_RE.search(text[m.end(): m.end() + 60]):
            return f"{m.group(1)}, {m.group(2)}, {m.group(3)}, "
        return m.group(0)
    return _PERIOD_TYPO_RE.sub(fix, text)


def extract_block(text: str, segment_type: str = "award", segmentation_confidence: float = 0.95) -> list[ExtractedAward]:
    flat = repair_period_typos(clean_ws(text))
    parts = split_independent_awards(flat) if segment_type == "award" else [flat]
    awards = [extract_award(p, i, segment_type) for i, p in enumerate(parts)]
    for a in awards:
        a.confidence = round(max(0.05, min(1.0, a.confidence * (0.5 + 0.5 * float(segmentation_confidence)) / 0.975)), 3)
        if len(awards) > 1:
            a.review_reasons.append(("segmentation", "multiple_awards_in_block",
                                     f"Block split into {len(awards)} independent awards; verify the split."))
    return awards


def extract_award(text: str, sub_order: int = 0, segment_type: str = "award") -> ExtractedAward:
    text = clean_ws(text)
    a = ExtractedAward(sub_order=sub_order, raw_text=text)
    sentences = split_sentences(text)
    first = sentences[0] if sentences else text
    conf = 1.0

    # --- correction --------------------------------------------------------
    awardee_added = bool(AWARDEE_ADDED_RE.search(text))
    a.is_correction = (segment_type == "correction" or bool(CORRECTION_RE.search(text[:300]))) and not awardee_added
    if a.is_correction:
        ref = re.search(r"\b(?:announced|published|released)\s+(?:on\s+)?([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})", text)
        if ref:
            d, _, _ = parse_date_phrase(ref.group(1))
            a.corrected_reference_date = d
        a.corrected_reference_text = first
        a.evidence["corrected_reference"] = first

    # --- companies -----------------------------------------------------------
    m = AWARD_VERB_RE.search(text)
    subject = ""
    clause = first
    if m and m.start() > 3:
        subject = text[: m.start()]
        if a.is_correction:
            subject = re.sub(r"^\s*\**\s*(?:CORRECTION|UPDATE|CLARIFICATION)\s*:?\s*", "", subject, flags=re.I)
            subject = re.sub(r"^.*?\b(?:for|to)\s+(?=[A-Z])", "", subject) if re.search(r"announced on", subject) else subject
        # award clause: from verb to end of its sentence
        clause_start = m.start()
        rest = text[clause_start:]
        rs = split_sentences(rest)
        clause = rs[0] if rs else rest
    if subject and re.search(r"\b(?:the following|each of the following)\b", subject, re.I) is None:
        companies, notes = parse_company_list(subject)
    elif subject:
        # "The following companies were awarded ...: A, City, ST; B, City, ST."
        colon = text.find(":", m.end() if m else 0)
        companies, notes = parse_company_list(split_sentences(text[colon + 1:])[0]) if colon > 0 else ([], [])
    else:
        companies, notes = [], []
    if not companies and a.is_correction:
        cm_ = re.search(r"\bfor\s+(?P<s>\*?[A-Z].+?)(?=,?\s+for\s+\$|,?\s+(?:was|were|is|has|had)\b)", text)
        if cm_:
            subject = cm_.group("s")
            companies, notes = parse_company_list(subject)
            if not all(c.city for c in companies):
                companies, notes = [], []   # a sentence fragment, not "Company, City, State"
    a.companies = companies
    if companies:
        a.evidence["companies"] = subject.strip() or clause
    for n in notes:
        a.review_reasons.append(("companies", "company_location_missing", n))
        conf -= 0.08
    if not companies:
        a.missing_fields.append("company")
        conf -= 0.4 if not a.is_correction else 0.1

    # --- structure flags (from the award clause only) ------------------------
    head = clause if clause else first
    a.is_modification = bool(MOD_RE.search(head))
    a.is_option_exercise = bool(OPTION_RE.search(head))
    tm, dm_ = TASK_ORDER_RE.search(head), DELIVERY_ORDER_RE.search(head)
    a.is_order = bool(tm or dm_)
    first_contract = re.search(r"\bcontract\b", head, re.I)
    # An order is the action only if it is named before any "contract" in the clause
    is_task = bool(tm and (not first_contract or tm.start() < first_contract.start()))
    is_delivery = bool(dm_ and (not first_contract or dm_.start() < first_contract.start()))
    a.is_idiq = bool(IDIQ_RE.search(text))
    a.is_multiple_award = bool(MULTI_AWARD_RE.search(text)) or (len(companies) > 1)
    plural = bool(PLURAL_VERB_RE.search(text[: (m.end() if m else 0) + 5])) if m else False
    each = bool(EACH_RE.search(text))
    a.is_collective = len(companies) > 1
    if a.is_correction:
        a.action_type = "correction"
    elif awardee_added:
        a.action_type = "awardee_added"
    elif a.is_option_exercise:
        a.action_type = "option_exercise"
    elif a.is_modification:
        a.action_type = "modification"
    elif is_task:
        a.action_type = "task_order"
    elif is_delivery:
        a.action_type = "delivery_order"
    elif m:
        a.action_type = "new_award"
    else:
        a.action_type = "other"
        a.ambiguous_fields.append("action_type")
        conf -= 0.15
    a.evidence["action_type"] = head

    # --- contract type ---------------------------------------------------------
    types_found: list[tuple[int, str]] = []
    for name, rx in CONTRACT_TYPE_RES:
        for mm in rx.finditer(text):
            if not any(abs(mm.start() - p) < 3 for p, _ in types_found):
                types_found.append((mm.start(), name))
    types_found.sort()
    seen: list[str] = []
    for _, n in types_found:
        if n not in seen:
            seen.append(n)
    if seen:
        a.contract_type = "; ".join(seen)
        first_pos = types_found[0][0]
        a.evidence["contract_type"] = text[max(0, first_pos - 40): first_pos + 60]
    else:
        a.missing_fields.append("contract_type")

    # --- amounts -----------------------------------------------------------------
    amounts = find_amounts(text)
    a.amounts = amounts
    verb_pos = m.start() if m else 0
    clause_end = verb_pos + len(clause)
    primary: Amount | None = None
    for am in amounts:
        if verb_pos <= am.start <= clause_end and am.amount_type not in ("obligated", "cumulative", "funding"):
            primary = am
            break
    if primary is None and a.action_type == "new_award" and not (a.is_modification or a.is_option_exercise):
        # "was awarded a firm-fixed-price contract with a cumulative total of $20,000,000,000": on a
        # new award there is no earlier total to accumulate onto, so this is the award's own ceiling.
        for am in amounts:
            if (am.amount_type == "cumulative" and verb_pos <= am.start <= clause_end
                    and CUMULATIVE_AS_AWARD_RE.search(text[max(0, am.start - 80):am.start])):
                am.amount_type = "ceiling"
                primary = am
                a.review_reasons.append(("announced_value", "cumulative_total_as_award_value",
                                         f"New award published only as a 'cumulative total' ({am.raw_phrase}); "
                                         "counted as the award ceiling. Verify against the source."))
                break
    if primary is None:
        for am in amounts:
            if am.amount_type not in ("obligated", "cumulative", "funding", "total_with_options"):
                primary = am
                break
    for am in amounts:
        if am.amount_type == "obligated" and a.obligated_value is None:
            a.obligated_value = am.value
            a.evidence["obligated_value"] = am.evidence_text
        elif am.amount_type == "ceiling" and a.ceiling_value is None:
            a.ceiling_value = am.value
        elif am.amount_type == "cumulative" and a.cumulative_value is None:
            a.cumulative_value = am.value
            a.evidence["cumulative_value"] = am.evidence_text
        elif am.amount_type == "total_with_options" and a.total_with_options_value is None:
            a.total_with_options_value = am.value

    allocs = [c.allocation_amount for c in companies if c.allocation_amount is not None]
    if (primary is not None and not a.is_correction and len(companies) > 1 and len(allocs) == len(companies)
            and primary.start < verb_pos):
        # Every contractor has its own published amount and no total follows the verb:
        # the action's value is the sum of those published amounts (never a single company's).
        a.announced_value = sum(allocs, Decimal(0))
        a.value_type = "sum_of_allocations"
        a.announced_value_text = None
        a.is_collective = True
        a.evidence["announced_value"] = "sum of company-specific amounts: " + ", ".join(f"${x:,.0f}" for x in allocs)
    elif primary is not None and not a.is_correction:
        a.announced_value = primary.value
        a.currency = primary.currency
        if primary.scale_conflict:
            a.ambiguous_fields.append("announced_value")
            a.review_reasons.append(("announced_value", "amount_scale_conflict",
                                     f"'{primary.raw_phrase}' combines a full number with a scale word; "
                                     "the scale word was ignored. Verify against the source."))
        if primary.currency != "USD":
            a.review_reasons.append(("announced_value", "non_usd_currency",
                                     f"Amount published in {primary.currency}; excluded from USD totals."))
        a.announced_value_text = primary.raw_phrase
        a.evidence["announced_value"] = primary.evidence_text
        pt = primary.amount_type
        if pt == "announced" and a.is_modification and re.search(r"^\s*(?:[\w-]+\s+){0,3}modification", text[primary.end:primary.end + 60], re.I):
            pt = "modification"
            primary.amount_type = "modification"
        shared = a.is_collective or bool(SHARED_RE.search(clause))
        shared_words = bool(re.search(r"\baggregate\b|\bcombined\b|for all (?:contracts|awards|awardees)|\bsharing\b|\bshared\b", text, re.I))
        if each and len(companies) > 1 and not shared_words:
            a.value_type = "per_contractor_each"
            a.review_reasons.append(("announced_value", "per_contractor_each",
                                     "Amount stated as awarded to each contractor; verify whether it is a shared ceiling."))
            conf -= 0.05
        elif a.is_collective:
            a.value_type = "collective_ceiling" if (pt == "ceiling" or a.is_idiq or a.is_multiple_award) else "collective_announced"
        elif pt == "option" or (a.is_option_exercise and pt in ("announced", "modification")):
            a.value_type = "option_amount"
        elif pt == "modification":
            a.value_type = "modification_amount"
        elif pt == "order" or (a.is_order and pt == "announced"):
            a.value_type = "order_amount"
        elif pt == "ceiling":
            a.value_type = "maximum"
        elif pt == "estimated":
            a.value_type = "estimated"
        elif pt == "total_with_options":
            a.value_type = "total_with_options"
        else:
            a.value_type = "single_award"
        a.is_value_shared = shared and len(companies) > 1
        primary_candidates = [x for x in amounts if verb_pos <= x.start <= clause_end and x.amount_type == "announced"]
        if len(primary_candidates) > 1:
            a.ambiguous_fields.append("announced_value")
            a.review_reasons.append(("announced_value", "multiple_primary_amounts",
                                     f"{len(primary_candidates)} untyped amounts in award clause; first one used."))
            conf -= 0.1
    elif a.is_correction:
        a.value_type = "correction_reference" if amounts else None
    else:
        a.missing_fields.append("announced_value")
        conf -= 0.2
        a.review_reasons.append(("announced_value", "missing_amount", "No contract amount found in the award text."))

    # --- funding ----------------------------------------------------------------
    fund_sents = [s for s in sentences if re.search(r"\bfunds?\b|\bfunding\b|\bobligated\b", s, re.I)]
    if fund_sents:
        a.funding_text = " ".join(fund_sents)
        fys = fiscal_years(a.funding_text)
        if fys:
            a.funding_fiscal_years = ",".join(str(y) for y in fys)
        a.evidence["funding_text"] = a.funding_text

    # --- identifiers ----------------------------------------------------------
    # Company names must not be mistaken for program designators (e.g. "L-3").
    masked = text.replace(subject, " " * len(subject)) if subject else text
    seen_ids: set[tuple[str, str]] = set()
    company_by_piid = {c.company_contract_number: c.published_name for c in companies if c.company_contract_number}
    parent = None
    pm = PARENT_RE.search(text)
    if pm:
        mm = PIID_RE.search(pm.group(1).upper())
        if mm:
            parent = format_piid(mm)
    for mm in PIID_RE.finditer(text):
        ident = format_piid(mm)
        norm = normalize_contract_number(ident)
        typ = "solicitation" if mm.group(3) in SOLICITATION_LETTERS else "piid"
        if typ == "piid" and mm.group(5) and (a.is_order or re.search(r"order", text[max(0, mm.start() - 40):mm.start()], re.I)):
            typ = "order"
        key = (norm, typ)
        if key in seen_ids:
            continue
        seen_ids.add(key)
        s0 = max(0, mm.start() - 80)
        a.identifiers.append(ExtractedIdentifier(ident, norm, typ, company_by_piid.get(ident),
                                                 text[s0: mm.end() + 20]))
        masked = masked.replace(mm.group(0), " " * len(mm.group(0)))
    if a.action_type in ("modification", "option_exercise", "task_order", "delivery_order"):
        modm = MOD_NUM_RE.search(text)
        if modm:
            a.modification_number = modm.group(1)
            a.identifiers.append(ExtractedIdentifier(modm.group(1), modm.group(1), "modification", None,
                                                     text[max(0, modm.start() - 60): modm.end() + 20]))
            a.evidence["modification_number"] = text[max(0, modm.start() - 60): modm.end() + 20]
        om = ORDER_NUM_RE.search(text)
        if om and not PIID_RE.fullmatch(om.group(1).upper()):
            a.identifiers.append(ExtractedIdentifier(om.group(1), normalize_contract_number(om.group(1)), "order",
                                                     None, om.group(0)))
        piids = [i for i in a.identifiers if i.identifier_type == "piid"]
        a.parent_contract_number = parent or (piids[0].identifier if len(piids) == 1 else None)
        if a.parent_contract_number:
            a.evidence["parent_contract_number"] = (pm.group(0) if pm else piids[0].evidence_text)
        elif piids:
            a.ambiguous_fields.append("parent_contract_number")
    if not any(i.identifier_type in ("piid", "order") for i in a.identifiers):
        a.missing_fields.append("contract_number")
        conf -= 0.1
    if len(companies) > 1:
        per = [c for c in companies if c.company_contract_number]
        if per and len(per) != len(companies):
            a.ambiguous_fields.append("company_contract_numbers")
            a.review_reasons.append(("contract_number", "partial_company_numbers",
                                     f"{len(per)} of {len(companies)} contractors have a published contract number."))

    # --- program ----------------------------------------------------------------
    desc_sentence = head
    for name, ptype, pats in load_programs():
        hit = None
        for pat in pats:
            hit = pat.search(masked)
            if hit:
                break
        if hit:
            a.program_name, a.program_platform_type = name, ptype
            a.evidence["program_name"] = masked[max(0, hit.start() - 50): hit.end() + 50].strip()
            break
    if a.program_name is None:
        for dm in DESIGNATOR_RE.finditer(masked):
            tok = dm.group(1)
            if DESIGNATOR_EXCLUDE.match(tok) or PIID_RE.search(tok):
                continue
            a.program_name = tok
            a.evidence["program_name"] = masked[max(0, dm.start() - 50): dm.end() + 50].strip()
            a.ambiguous_fields.append("program_name")
            break

    # --- description ------------------------------------------------------------
    dm = _first_match(DESCRIPTION_RES, desc_sentence)
    desc = None
    if dm:
        desc = dm.group(1).strip().rstrip(".")
        # stop the description before trailing location / completion boilerplate
        desc = re.split(r"\.\s+(?:Work will be|Bids were|This contract|Fiscal|Funds)\b", desc)[0]
    if (not desc or len(desc) < 15) and len(sentences) > 1:
        for s in sentences[1:6]:
            sm = SECONDARY_DESC_RE.search(s)
            if sm:
                desc = (desc + "; " if desc else "") + sm.group(1).rstrip(".")
                break
    if desc:
        a.description = desc
        a.evidence["description"] = desc_sentence
    else:
        a.missing_fields.append("description")

    # --- work locations & completion ---------------------------------------------
    for s in sentences:
        wm = WORK_RE.search(s)
        if wm:
            loc_text = wm.group(1)
            if not re.match(r"(?:various|multiple|several)\b|(?:will be determined|to be determined)", loc_text, re.I):
                a.locations.extend(parse_locations(loc_text))
            else:
                a.locations.append(ExtractedLocation("work", loc_text, None, None, None, None))
            a.evidence["work_locations"] = s
            break
    for c in companies:
        if c.published_location:
            a.locations.append(ExtractedLocation("contractor", c.published_location, c.city, c.state, c.country, None))
    pcts = [l.work_percentage for l in a.locations if l.location_type == "work" and l.work_percentage is not None]
    if pcts and abs(sum(pcts) - 100) > Decimal("1.5"):
        a.ambiguous_fields.append("work_percentage")
        a.review_reasons.append(("work_locations", "work_percentage_sum",
                                 f"Work percentages sum to {sum(pcts)}, not 100."))

    cm = _first_match(COMPLETION_RES, text)
    if cm:
        d, prec, matched = parse_date_phrase(cm.group(1))
        a.completion_text = cm.group(0)
        a.completion_date_precision = prec
        a.completion_date = d if prec == "day" else None
        a.evidence["completion_date"] = cm.group(0)
    else:
        a.missing_fields.append("completion_date")

    # --- competition ------------------------------------------------------------
    bm = _first_match(BID_RES, text)
    if bm:
        n = word_to_int(bm.group(1))
        if n is not None:
            a.bid_count = n
            a.bid_text = bm.group(0)
            a.evidence["bid_count"] = next((s for s in sentences if bm.group(0) in s), bm.group(0))
    if SOLE_SOURCE_RE.search(text):
        a.is_sole_source = True
    elif COMPETED_RE.search(text):
        a.is_sole_source = False

    # --- contracting office -----------------------------------------------------
    office, office_ev = None, None
    for s in sentences:
        om = OFFICE_RES[0].search(s) or OFFICE_RES[1].search(s)
        if om:
            office, office_ev = om.group(1).strip(), s
            break
    if office:
        if len(office) > 100 and ". " in office:
            office = office.rsplit(". ", 1)[1]
        office = re.sub(r"^(?:The|the)\s+", "", office)
        a.contracting_office, a.contracting_office_location = _split_office(office)
        a.evidence["contracting_office"] = office_ev
        if a.contracting_office_location:
            st, co = classify_region(_split_tokens(a.contracting_office_location)[-1])
            city = _split_tokens(a.contracting_office_location)[0]
            a.locations.append(ExtractedLocation("contracting_office", a.contracting_office_location, city, st, co, None))
    else:
        a.missing_fields.append("contracting_office")

    if a.is_correction:
        a.missing_fields = [f for f in a.missing_fields if f == "company"]
    a.confidence = round(max(0.05, min(1.0, conf)), 3)
    return a
