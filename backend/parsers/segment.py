"""Article segmentation: agency sections -> candidate award blocks.

Rules (in order) for each body block:
1. An agency heading (short, upper-case, no dollar sign) opens a new section.
2. Boilerplate (small-business footnotes, publication notes) is dropped as 'note'.
3. If the previous award block is "open" (ends with ';' ',' 'and' ':' or is a
   bare company-list fragment), the block is merged into it (multi-paragraph
   contractor lists).
4. A block containing award-opening language (company + awarded/modification
   verb) starts a new award block.
5. Otherwise the block is a continuation of the current award block (e.g. a
   separate "Work will be performed..." paragraph).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.config import PARSER_VERSION
from backend.parsers.article import BodyBlock
from backend.parsers.text_utils import block_hash, clean_ws

AWARD_VERB_RE = re.compile(
    r"\b(?:(?:was|were|is|are|has|have)\s+(?:each\s+)?(?:been\s+)?(?:being\s+)?"
    r"(?:awarded|issued|modified|selected|exercised|granted)|"
    r"(?:has|have|was|were)\s+received|received\s+an?\s+|"
    r"(?:is|are)\s+awarded|awarded\s+an?\s+|"
    r"(?:has|have)\s+(?:been\s+)?(?:exercised|definitized)|"
    # real-world multi-award phrasing: "A; B; and C will compete for each order of the $X contract"
    r"will\s+compete\s+for\s+(?:each|all|individual|future)\s+(?:task\s+|delivery\s+)?orders?|"
    # "UPDATE: X has been added as an awardee to the multiple award contract ..."
    r"(?:has|have)\s+been\s+added\s+as\s+(?:an\s+)?awardees?|"
    # "A; and B, are sharing an estimated $9,000,000 ... contract"
    r"(?:is|are)\s+sharing|"
    r"will\s+be\s+awarded|will\s+share|"
    # the source's own typo: "has been award a maximum $90,590,940 ..."
    r"(?:was|were|is|are|has|have)\s+(?:been\s+)?award(?=\s+an?\s)|"
    # found by the independent audit (entries previously dropped):
    #   "is receiving $17,228,710 for modification P00058", "are each receiving a modification (P00007)"
    r"(?:is|are)\s+(?:each\s+)?receiving|will\s+receive\s+an?\b|"
    #   "issued a contract modification (HDTRA1-17-C-0019-P00021)"
    r"issued\s+an?\s+(?:contract\s+)?modification|"
    #   "is competitively awarded", "have collectively/both been awarded", "was a awarded" (source typo)
    r"(?:is|are|was|were)\s+(?:competitively|non-competitively|sole-source)\s+awarded|"
    r"(?:has|have)\s+(?:both|collectively|jointly|all|each)\s+been\s+awarded|was\s+a\s+awarded|"
    #   "Dynetics Inc., Huntsville, Alabama, been awarded" (missing auxiliary in the source)
    r"(?<=,\s)been\s+awarded|"
    #   "X (PIID); and Y (PIID), have been added to a previously awarded multiple-award contract"
    r"(?:has|have)\s+been\s+added\s+to|"
    #   "Dawson Federal Inc., San Antonio, Texas, will exercise a $7,351,162 third option year contract"
    #   "Chenega Reliable Services LLC, San Antonio, Texas, has been a warded a ceiling $45,000,000" (source typo)
    r"will\s+exercise\s+an?\b|been\s+a\s+warded)\b",
    re.I,
)
AWARDEE_ADDED_RE = re.compile(r"\b(?:has|have)\s+been\s+added\s+as\s+(?:an\s+)?awardees?\b", re.I)
CORRECTION_RE = re.compile(r"^\s*\**\s*(?:CORRECTION|UPDATE|CLARIFICATION)\b|\bwas (?:incorrectly|erroneously)\b|"
                           r"\bcontract (?:announced|published) on\b.*\b(?:should have|was incorrect)", re.I)
NOTE_RE = re.compile(
    r"^(?:\*+\s*small[- ]business|\*+\s*(?:woman|women|veteran|service-disabled|hubzone|8\(a\))|"
    r"contracts valued at \$?[\d.,]+ (?:million )?or more|"
    r"no contracts? (?:were|was) (?:announced|awarded)|"
    r"\(?\*?\s*denotes)",
    re.I,
)
CONTINUATION_RE = re.compile(r"\b(?:work will be|is the contracting|contracting activity|funds|completion|were solicited|offers? (?:were )?received)\b", re.I)
OPEN_END_RE = re.compile(r"(?:;|,|:|\band;?|\bor)\s*$", re.I)


@dataclass
class CandidateBlock:
    block_order: int
    agency_heading: str | None
    paragraphs: list[str]
    paragraph_start: int
    paragraph_end: int
    segment_type: str = "award"
    confidence: float = 0.95
    notes: list[str] = field(default_factory=list)

    @property
    def raw_text(self) -> str:
        return "\n\n".join(self.paragraphs)

    @property
    def flat_text(self) -> str:
        return clean_ws(" ".join(self.paragraphs))

    @property
    def hash(self) -> str:
        return block_hash(self.flat_text)


def is_agency_heading(b: BodyBlock) -> bool:
    t = b.text.strip().strip("*").strip()
    if not t or "$" in t or len(t) > 90:
        return False
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 3:
        return False
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio < 0.9:
        return False
    if re.search(r"\d{3,}", t):
        return False
    if AWARD_VERB_RE.search(t):
        return False
    if t.upper().startswith(("CORRECTION", "UPDATE")):
        return False
    return True


def starts_award(text: str) -> bool:
    m = AWARD_VERB_RE.search(text[:8000])
    if not m or m.start() <= 3:
        # Award-opening sentences put the verb after the contractor/location.
        return False
    if m.start() <= 600:
        return True
    # Long multi-contractor lists push the verb far into the paragraph. Accept a late
    # verb only when what precedes it is a "Company, City, State (...); ..." list.
    prefix = text[: m.start()]
    if ";" not in prefix:
        return False
    from backend.parsers.geo import is_region
    tokens = [re.sub(r"\([^)]*\)?", "", t).strip(" *") for t in re.split(r"[;,]", prefix)]
    return sum(1 for t in tokens if is_region(t)) >= 2


def segment_blocks(blocks: list[BodyBlock]) -> list[CandidateBlock]:
    out: list[CandidateBlock] = []
    heading: str | None = None
    current: CandidateBlock | None = None
    pending: list[tuple[int, str]] = []  # contractor-list fragments awaiting their award verb

    def close() -> None:
        nonlocal current
        if current is not None:
            out.append(current)
            current = None

    def flush_pending() -> None:
        nonlocal pending
        for p_idx, p in pending:
            out.append(CandidateBlock(len(out), heading, [p], p_idx, p_idx, "note", 0.4, ["dangling list fragment"]))
        pending = []

    for b in blocks:
        text = b.text.strip()
        if is_agency_heading(b):
            close()
            flush_pending()
            heading = text.strip("*").strip()
            continue
        if NOTE_RE.search(text):
            close()
            flush_pending()
            out.append(CandidateBlock(len(out), heading, [text], b.index, b.index, "note", 1.0))
            continue
        award_start = starts_award(text)
        is_correction = bool(CORRECTION_RE.search(text)) and not AWARDEE_ADDED_RE.search(text)
        if is_correction and not award_start:
            close()
            flush_pending()
            out.append(CandidateBlock(len(out), heading, [text], b.index, b.index, "correction", 0.8,
                                      ["correction notice"]))
            continue

        # 1) previous award paragraph is open-ended (e.g. ends with ':' or ';') -> merge
        if current is not None and OPEN_END_RE.search(current.paragraphs[-1]) and not award_start:
            current.paragraphs.append(text)
            current.paragraph_end = b.index
            current.confidence = min(current.confidence, 0.8)
            current.notes.append("merged paragraph following open-ended paragraph")
            continue

        # 2) a new award opens
        if award_start:
            close()
            if pending:
                paras = [p for _, p in pending] + [text]
                current = CandidateBlock(len(out), heading, paras, pending[0][0], b.index, "award", 0.75,
                                         ["contractor list preceded award paragraph"])
                pending = []
            else:
                kind = "correction" if is_correction else "award"
                current = CandidateBlock(len(out), heading, [text], b.index, b.index, kind, 0.95)
            continue

        # 3) verb-less paragraph
        looks_like_list = bool(OPEN_END_RE.search(text)) and not CONTINUATION_RE.search(text)
        if looks_like_list or pending:
            close()
            pending.append((b.index, text))
            continue
        if current is not None:
            current.paragraphs.append(text)
            current.paragraph_end = b.index
            current.confidence = min(current.confidence, 0.85)
            current.notes.append("continuation paragraph appended")
            continue
        out.append(CandidateBlock(len(out), heading, [text], b.index, b.index, "note", 0.5,
                                  ["unattached paragraph without award language"]))
    close()
    flush_pending()
    for i, c in enumerate(out):
        c.block_order = i
    return out


__all__ = ["CandidateBlock", "segment_blocks", "is_agency_heading", "starts_award", "PARSER_VERSION"]
