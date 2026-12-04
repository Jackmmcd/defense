"""Deterministic coding of federal-interest statements (35 U.S.C. 202(c)(6)) into funding agencies.

PatentsView coded agencies for 1976-2024; the USPTO weekly XML (2025+) only carries the statement text. This
module reproduces the coding with explicit, ordered rules so the post-2024 series is built the same way every
time. Its agreement with PatentsView is measured on 2024 statements (see `validate`) and reported in the
methodology; the label vocabulary follows PatentsView (level_one = department, level_two = component).

Two kinds of evidence are used: agency names/acronyms in the text, and DoD contracting-office prefixes in contract
numbers (W* Army, N* Navy, FA* Air Force, HR0011 DARPA, ...), which statements often carry without naming the agency.
"""
from __future__ import annotations

import re

DOD = "Department of Defense"

# (level_one, level_two or None, pattern) - order matters only for readability; all matches are kept.
NAME_RULES: list[tuple[str, str | None, str]] = [
    (DOD, "Defense Advanced Research Projects Agency", r"Defen[cs]e Advanced? Research Projects? (Agency|Administration|Activity)|\bDARPA\b|"
                                                       r"\bAdvanced Research Projects Agency\b(?!\s*[-–]\s*Energy)(?!-E)"),
    (DOD, "Navy", r"\bNavy\b|\bNaval\b|Office of Naval Research|\bONR\b|\bNAVSEA\b|\bNAVAIR\b|\bNavAir\b|\bNavSea\b|\bSPAWAR\b|\bNAVWAR\b"),
    (DOD, "Marine Corps", r"\bMarine Corps\b"),
    (DOD, "Army", r"\bArmy\b|\bARO\b|\bDEVCOM\b|\bUSAMRAA\b|\bUSAMRMC\b|Medical Research and (Materiel|Development) Command|"
                  r"Congressionally Directed Medical Research|\bCDMRP\b|\bTATRC\b"),
    (DOD, "Air Force", r"\bAir ?Force\b|\bAFOSR\b|\bAFRL\b|\bUSAF\b"),
    (DOD, "Space Force", r"\bSpace Force\b|Space Development Agency|Space and Missile Systems Center"),
    (DOD, "Defense Threat Reduction Agency", r"Defense Threat Reduction Agency|\bDTRA\b|Defense Nuclear Agency|"
                                             r"Defense Special Weapons Agency"),   # DTRA's predecessors
    (DOD, "Defense Information Systems Agency", r"Defense Information Systems Agency|\bDISA\b|"
                                                r"Defense Communications Agency"),
    (DOD, "Missile Defense Agency", r"Missile Defense Agency|\bMDA\b(?=.{0,40}contract)"),
    (DOD, "National Security Agency", r"National Security Agency|\bNSA\b"),
    (DOD, "National Reconnaissance Office", r"National Reconnaissance Office|\bNRO\b"),
    (DOD, "National Geospatial-Intelligence Agency", r"National Geospatial[- ]Intelligence Agency|\bNGA\b"),
    (DOD, "Special Operations Command", r"Special Operations Command|\bSOCOM\b"),
    (DOD, "United States Transportation Command", r"Transportation Command|\bTRANSCOM\b"),
    (DOD, "Defense Logistics Agency", r"Defense Logistics Agency|\bDLA\b"),
    (DOD, "Combating Terrorism Technical Support Office", r"Combating Terrorism Technical Support Office|\bCTTSO\b|"
                                                          r"Technical Support Working Group|\bTSWG\b"),
    (DOD, "Defense Health Agency", r"Defense Health (Agency|Program)|\bDHA\b"),
    (DOD, "Strategic Environmental Research and Development Program", r"\bSERDP\b|Strategic Environmental Research"),
    (DOD, None, r"Department of Defen[cs]e|\bDoD\b|\bDOD\b|\bD\.O\.D\.|Secretary of Defense|"
                r"Defense Innovation Unit|Department of War\b"),
    ("Department of Health and Human Services", "National Institutes of Health",
     r"National Institutes? of Health|\bNIH\b|National Cancer Institute|\bNCI\b|National Institute of [A-Z][a-z]+|"
     r"\bNI[A-Z]{1,4}\b"),
    ("Department of Health and Human Services", None,
     r"Health and Human Services|\bHHS\b|Centers for Disease Control|\bCDC\b|Food and Drug Administration|\bFDA\b|"
     r"\bBARDA\b|Biomedical Advanced Research"),
    ("Department of Energy", None, r"Department of Energy|\bDOE\b|\bARPA-E\b|Advanced Research Projects Agency[- –]+Energy|"
                                   r"National Nuclear Security|\bNNSA\b|Sandia|Lawrence Livermore|Los Alamos|Oak Ridge|"
                                   r"Argonne|Brookhaven|National Renewable Energy Laboratory|Idaho National|"
                                   r"Pacific Northwest National|Lawrence Berkeley|Fermi|Ames Laboratory"),
    ("National Science Foundation", None, r"National Science Foundation|\bNSF\b"),
    ("National Aeronautics and Space Administration", None, r"National Aeronautics and Space Administration|\bNASA\b"),
    ("Department of Commerce", None, r"Department of Commerce|National Institute of Standards|\bNIST\b|\bNOAA\b|"
                                     r"National Oceanic and Atmospheric"),
    ("Department of Agriculture", None, r"Department of Agriculture|\bUSDA\b|\bNIFA\b"),
    ("Department of Homeland Security", None, r"Homeland Security|\bDHS\b"),
    ("Department of Veterans Affairs", None, r"Veterans Affairs|Veterans Administration|\bVA\b(?= )"),
    ("Department of Transportation", None, r"Department of Transportation|\bDOT\b|Federal (Aviation|Highway) Administration|\bFAA\b"),
    ("Environmental Protection Agency", None, r"Environmental Protection Agency|\bEPA\b"),
    ("Small Business Administration", None, r"Small Business Administration"),
    ("Office of the Director of National Intelligence", None, r"\bIARPA\b|Intelligence Advanced Research|"
                                                              r"Director of National Intelligence"),
    ("Department of Education", None, r"Department of Education"),
    ("Department of the Interior", None, r"Department of the Interior|Geological Survey|\bUSGS\b"),
    ("Department of Justice", None, r"Department of Justice|National Institute of Justice"),
]

# DoD contracting-office prefixes (start of a PIID / grant number).
CONTRACT_RULES: list[tuple[str, str]] = [
    (r"HR0011|HR001\d", "Defense Advanced Research Projects Agency"),
    (r"HDTRA", "Defense Threat Reduction Agency"),
    (r"HQ0147|HQ0276", "Missile Defense Agency"),
    (r"H98230", "National Security Agency"),
    (r"H92\d{3}", "Special Operations Command"),
    (r"HT94\d{2}|W81XWH", "Army"),        # medical research (USAMRAA / CDMRP) - coded Army as in PatentsView
    (r"DNA\d{3}|DSWA\d{2}", "Defense Threat Reduction Agency"),
    (r"DCA\d{3}", "Defense Information Systems Agency"),
    (r"FA\d{4}|F\d{5}", "Air Force"),               # F33615, F49620 ... before the FA prefix (~2001)
    (r"N\d{5}|N6\d{4}", "Navy"),
    (r"W\d{3}[A-Z0-9]{2}|W[A-Z]\d[A-Z0-9]{3}|DA[A-Z]{2}\d{2}", "Army"),   # DAAB07, DAAL03, DABT60 ...
]

def _compile(pattern: str) -> re.Pattern:
    """Agency names match case-insensitively ("U.S. ARMY"); all-caps acronym alternatives stay case-sensitive so
    'VA', 'DOT' or 'NSA' never match ordinary words."""
    names, acronyms = [], []
    for alt in pattern.split("|"):
        core = re.sub(r"\\b|\(\?[=!].*?\)|\\\.", "", alt)
        (acronyms if re.fullmatch(r"[A-Z0-9.\-]{2,8}", core) else names).append(alt)
    parts = []
    if names:
        parts.append("(?i:" + "|".join(names) + ")")
    if acronyms:
        parts.append("|".join(acronyms))
    return re.compile("|".join(parts))


_NAME = [(l1, l2, _compile(p)) for l1, l2, p in NAME_RULES]
# A contract token: office code (6) [sep] FY (2) [sep] type (1) [sep] serial (4+); separators optional.
CONTRACT_RE = re.compile(r"\b([A-Z][A-Z0-9]{5})[\s-]?(\d{2})[\s-]?([A-Z0-9])[\s-]?([A-Z0-9]{4,6})\b")
_CONTRACT_OFFICE = [(re.compile(p), comp) for p, comp in CONTRACT_RULES]
NOT_APPLICABLE = re.compile(r"(?i)^\W*(not applicable|none|n/?a|no federal(ly)? (funding|sponsored).*)\W*$")


def contracts(statement: str) -> list[tuple[str, str]]:
    """(raw, normalized) DoD-shaped contract/grant numbers. Normalized = uppercase alphanumerics."""
    out, seen = [], set()
    for m in CONTRACT_RE.finditer(statement.upper()):
        raw = m.group(0)
        norm = re.sub(r"[^A-Z0-9]", "", raw)
        if norm not in seen and any(rx.match(norm) for rx, _ in _CONTRACT_OFFICE):
            seen.add(norm)
            out.append((raw, norm))
    return out


def classify(statement: str) -> list[tuple[str, str | None]]:
    """Distinct (level_one, level_two) pairs. DoD with no component -> (DoD, None), like PatentsView's blank."""
    found: list[tuple[str, str | None]] = []
    for l1, l2, rx in _NAME:
        if rx.search(statement) and (l1, l2) not in found:
            found.append((l1, l2))
    # Contract prefixes identify the contracting office, which can act for another agency (an IARPA grant let
    # through a Navy office). Use them only when no agency is named, or when DoD is named without a component.
    dod_generic_only = (DOD, None) in found and not any(l1 == DOD and l2 for l1, l2 in found)
    for _, norm in (contracts(statement) if not found or dod_generic_only else []):
        for rx, comp in _CONTRACT_OFFICE:
            if rx.match(norm):
                if (DOD, comp) not in found:
                    found.append((DOD, comp))
                break
    # a generic DoD match is redundant once a specific component is known
    if (DOD, None) in found and any(l1 == DOD and l2 for l1, l2 in found):
        found.remove((DOD, None))
    return found


def validate(session, year: int = 2024) -> dict:
    """Agreement with PatentsView coding on `year` grants+applications: document-level DoD flag and components."""
    from sqlalchemy import text

    rows = session.execute(text("""
        select g.kind, g.doc_id, g.statement,
               bool_or(o.level_one = :dod) pv_dod,
               array_remove(array_agg(distinct nullif(o.level_two, '')) filter (where o.level_one = :dod), null) pv_comps
        from patents.gov_interest g
        join patents.documents d on d.kind = g.kind and d.doc_id = g.doc_id and extract(year from d.issue_date) = :y
        left join patents.gov_interest_org o on o.kind = g.kind and o.doc_id = g.doc_id
        group by 1, 2, 3"""), {"dod": DOD, "y": year}).all()
    tp = fp = fn = tn = 0
    comp_agree = comp_total = 0
    disagreements = []
    for kind, doc_id, stmt, pv_dod, pv_comps in rows:
        ours = classify(stmt or "")
        our_dod = any(l1 == DOD for l1, _ in ours)
        pv_dod = bool(pv_dod)
        tp += our_dod and pv_dod
        fp += our_dod and not pv_dod
        fn += pv_dod and not our_dod
        tn += not our_dod and not pv_dod
        if our_dod and pv_dod and pv_comps:
            comp_total += 1
            comp_agree += set(pv_comps) <= {l2 for l1, l2 in ours if l1 == DOD}
        if our_dod != pv_dod and len(disagreements) < 40:
            disagreements.append({"kind": kind, "doc_id": doc_id, "patentsview_dod": pv_dod, "ours": ours,
                                  "statement": (stmt or "")[:300]})
    n = tp + fp + fn + tn
    return {"year": year, "statements": n, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "component_agreement": round(comp_agree / comp_total, 4) if comp_total else None,
            "disagreement_examples": disagreements}
