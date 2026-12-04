"""Conservative company-name normalization.

* normalized_name: upper-case, punctuation/whitespace cleaned, leading "THE"
  dropped, legal suffixes standardized (COMPANY -> CO, CORPORATION -> CORP ...).
* match_key: normalized_name without its trailing legal suffix.
* suffix_class: the legal-form family of that suffix.

Two published names resolve to the same company only when
  - their normalized names are identical            (exact_normalized, 1.0), or
  - their match keys are identical AND their suffix classes are the same or one
    side has no suffix                               (suffix_equivalent, 0.9).
Different legal forms (e.g. "X Inc." vs "X LLC"), joint ventures, divisions and
subsidiaries are never merged automatically. Near matches are only *suggested*
for human review. Merges are never automatic; grouping for rolled-up views is separate
(backend/normalization/families.py) and never changes which entity an award belongs to.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

_SUFFIX_MAP = [
    (r"INCORPORATED", "INC"), (r"CORPORATION", "CORP"), (r"COMPANY", "CO"), (r"LIMITED", "LTD"),
    (r"L L C", "LLC"), (r"L P", "LP"), (r"L L P", "LLP"), (r"P L C", "PLC"), (r"JOINT VENTURE", "JV"),
    (r"J V", "JV"), (r"S A", "SA"), (r"N V", "NV"), (r"B V", "BV"), (r"G M B H", "GMBH"), (r"A G", "AG"),
]
SUFFIX_CLASSES = {
    "CO": "company", "CORP": "corporation", "INC": "incorporated", "LLC": "llc", "LTD": "limited",
    "LP": "lp", "LLP": "llp", "PLC": "plc", "JV": "jv", "SA": "sa", "NV": "nv", "BV": "bv",
    "GMBH": "gmbh", "AG": "ag", "PLLC": "pllc", "LC": "llc",
}


@dataclass
class NormalizedName:
    published: str
    display: str
    normalized: str
    match_key: str
    suffix_class: str | None
    is_joint_venture: bool


def display_name(published: str) -> str:
    s = re.sub(r"\s+", " ", published.strip().lstrip("*").strip())
    return s.strip(" ,;")


def normalize_company_name(published: str) -> NormalizedName:
    disp = display_name(published)
    s = disp.upper()
    s = s.replace("&", " AND ")
    s = re.sub(r"(?<=\b[A-Z])\.(?=[A-Z]\b)", " ", s)        # L.L.C -> L L C
    s = re.sub(r"[.,'\"()]", " ", s)
    s = re.sub(r"[/\-]", " ", s) if not re.search(r"\b[A-Z]-\d", s) else re.sub(r"/", " ", s)  # keep L-3
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^THE\s+", "", s)
    for pat, rep in _SUFFIX_MAP:
        s = re.sub(rf"\b{pat}\b", rep, s)
    s = re.sub(r"\s+", " ", s).strip()
    tokens = s.split(" ")
    suffix_class = None
    key_tokens = list(tokens)
    # strip trailing suffix tokens (can be several, e.g. "CO INC")
    while len(key_tokens) > 1 and key_tokens[-1] in SUFFIX_CLASSES:
        tok = key_tokens.pop()
        if suffix_class is None:
            suffix_class = SUFFIX_CLASSES[tok]
    match_key = " ".join(key_tokens)
    is_jv = bool(re.search(r"\bJV\b", s))
    return NormalizedName(published, disp, s, match_key, suffix_class, is_jv)


def compatible_suffix(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return True
    if "jv" in (a, b):
        return a == b
    return a == b


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()
