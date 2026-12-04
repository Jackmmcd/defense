"""Monetary phrase detection and semantic typing.

Every dollar amount found in a block is returned with an explicit semantic type.
The parser never selects "the largest" number; the primary announced amount is
the first amount in the award-opening clause.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

AMOUNT_RE = re.compile(
    r"(?P<cur>[$€£])\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d+)?)(?:\s*(?P<mult>million|billion|thousand)\b)?",
    re.I,
)
CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}
_MULT = {"thousand": Decimal(1_000), "million": Decimal(1_000_000), "billion": Decimal(1_000_000_000)}
FISCAL_RE = re.compile(
    r"\b(?:fiscal(?:\s+year)?|FY)\s*((?:\d{4}|\d{2})(?:\s*(?:,|and|through|-)\s*(?:(?:fiscal(?:\s+year)?|FY)\s*)?(?:\d{4}|\d{2}))*)",
    re.I,
)


@dataclass
class Amount:
    position: int
    start: int
    end: int
    value: Decimal
    raw_phrase: str
    amount_type: str
    evidence_text: str
    fiscal_year: int | None = None
    currency: str = "USD"
    scale_conflict: bool = False


def parse_amount(num: str, mult: str | None) -> Decimal:
    v = Decimal(num.replace(",", ""))
    if mult:
        v *= _MULT[mult.lower()]
    return v.quantize(Decimal("0.01"))


def fiscal_years(text: str) -> list[int]:
    years: list[int] = []
    for m in FISCAL_RE.finditer(text):
        found = [int(y) if len(y) == 4 else 2000 + int(y) for y in re.findall(r"\d{4}|\d{2}", m.group(1))]
        if len(found) == 2 and re.search(r"through|-", m.group(1)) and 0 < found[1] - found[0] <= 10:
            found = list(range(found[0], found[1] + 1))
        for yi in found:
            if 1990 <= yi <= 2100 and yi not in years:
                years.append(yi)
    return years


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    s = max(text.rfind(". ", 0, start), text.rfind("; ", 0, start))
    s = 0 if s < 0 else s + 2
    e_candidates = [i for i in (text.find(". ", end), text.find("; ", end)) if i >= 0]
    e = min(e_candidates) + 1 if e_candidates else len(text)
    return s, e


def classify_amount(text: str, start: int, end: int) -> str:
    pre = text[max(0, start - 90):start].lower()
    near_pre = text[max(0, start - 30):start].lower()
    s, e = _sentence_bounds(text, start, end)
    post_sentence = text[end:e].lower()
    post = text[end:end + 60].lower()
    sentence = text[s:e].lower()

    # Clause after the amount up to the next amount
    nxt = text.find("$", end)
    post_until_next = text[end: nxt if 0 <= nxt < e else e].lower()

    if "obligated" in post_until_next or ("obligated" in near_pre):
        return "obligated"
    if re.search(r"cumulative|brings? the total|bringing the total|total (?:contract )?value (?:of the contract )?to\b|total face value", pre[-70:]):
        return "cumulative"
    if re.search(r"if all options are exercised|including (?:all )?options|with options", post_sentence[:80] + " " + pre[-60:]):
        return "total_with_options"
    if re.search(r"\b(?:maximum|ceiling|not-to-exceed|not to exceed|up to)\b(?:\s+(?:of|value|amount))?\s*$", near_pre):
        return "ceiling"
    if re.search(r"^\s*(?:contract\s+)?modification\b|^\s*(?:firm-fixed-price|cost-plus[\w-]*|fixed-price[\w-]*)\s+modification\b", post) or re.search(r"modification\s+(?:\([^)]*\)\s*)?(?:in the amount of|valued at|worth|for)\s*$", near_pre):
        return "modification"
    if re.search(r"^\s*(?:[\w-]+\s+){0,3}option\b", post) or re.search(r"option[s]?\s+(?:in the amount of|valued at|worth)\s*$", near_pre):
        return "option"
    if re.search(r"^\s*(?:[\w-]+\s+){0,3}(?:task|delivery) order\b", post) or re.search(r"(?:task|delivery) order\s+(?:in the amount of|valued at|worth)?\s*$", near_pre):
        return "order"
    if re.search(r"\bfunds in the amount of\s*$", near_pre) or re.search(r"^\s*(?:in|of)?\s*(?:fiscal|fy)\b", post):
        return "funding"
    if re.search(r"\bestimated\s*$", near_pre):
        return "estimated"
    if re.search(r"(?:combined|shared|collective|aggregate)\s*(?:maximum|ceiling|value|total)?\s*(?:of)?\s*$", near_pre):
        return "ceiling"
    del sentence
    return "announced"


def find_amounts(text: str) -> list[Amount]:
    out: list[Amount] = []
    for i, m in enumerate(AMOUNT_RE.finditer(text)):
        try:
            # "$49,000,000 million" (a source typo): a number written in full with thousands
            # separators is never multiplied again; the record is flagged instead.
            conflict = bool(m.group("mult")) and "," in m.group("num")
            val = parse_amount(m.group("num"), None if conflict else m.group("mult"))
        except Exception:  # pragma: no cover - defensive
            continue
        s, e = _sentence_bounds(text, m.start(), m.end())
        evidence = text[s:e].strip()
        typ = classify_amount(text, m.start(), m.end())
        fy = None
        if typ in ("obligated", "funding"):
            fys = fiscal_years(evidence)
            fy = fys[0] if len(fys) == 1 else None
        out.append(Amount(i, m.start(), m.end(), val, m.group(0), typ, evidence, fy, CURRENCY[m.group("cur")],
                          conflict))
    return out
