"""Independent, parser-free enumeration of award entries in stored source HTML (audit use only).

Deliberately shares NO code with backend.parsers: it re-reads the original HTML with
BeautifulSoup's plain text (line breaks from <p>, <div> and <br> alike) and anchors each
award entry on the sentence that closes virtually every DoD contract entry:
"..., is the contracting activity" / "The contracting activity is ...".

Each anchor sentence is then looked for in the database records of that article:
  matched once          -> entry captured (recall)
  matched by >1 record  -> one entry split across records
  record with >1 anchor -> several entries merged into one record
  anchor not matched    -> entry missing from the database
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

ANCHOR_RE = re.compile(
    r"(?:\b(?:is|are|was|were)\s+the\s+contracting\s+(?:activity|agency|office|activities|command)\b"
    r"|\b[Tt]he\s+contracting\s+(?:activity|agency|office|activities)\s+(?:is|are|was|were)\b"
    r"|\bcontracting\s+activit(?:y|ies)\s+(?:is|are)\b)",
)
CORRECTION_LINE_RE = re.compile(r"^\W*(?:CORRECTION|UPDATE|CLARIFICATION)\b", re.I)


def norm(s: str) -> str:
    s = s.replace(" ", " ").replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()


def body_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    body = soup.find(attrs={"itemprop": "articleBody"}) or soup.find("div", class_="body")
    if body is None:
        return ""
    return body.get_text("\n")


@dataclass
class SourceEntry:
    index: int
    anchor_sentence: str      # normalized sentence containing the anchor
    context: str              # the line (entry text) containing the anchor
    is_correction: bool


@dataclass
class SourceInventory:
    entries: list[SourceEntry] = field(default_factory=list)
    text_chars: int = 0
    correction_lines: int = 0


def _anchor_sentence(line: str, pos: int) -> str:
    """The sentence around position `pos` (boundaries: '. ' followed by a capital, or line edges)."""
    start = 0
    for m in re.finditer(r"\.\s+(?=[A-Z])", line[:pos]):
        start = m.end()
    end_m = re.search(r"\.(?:\s|$)|\)\.?(?:\s|$)", line[pos:])
    end = pos + end_m.end() if end_m else len(line)
    return norm(line[start:end])


def enumerate_entries(html: str) -> SourceInventory:
    text = body_text(html)
    inv = SourceInventory(text_chars=len(text))
    lines = [norm(l) for l in text.split("\n")]
    lines = [l for l in lines if l]
    for line in lines:
        is_corr = bool(CORRECTION_LINE_RE.match(line))
        inv.correction_lines += int(is_corr)
        for m in ANCHOR_RE.finditer(line):
            inv.entries.append(SourceEntry(len(inv.entries), _anchor_sentence(line, m.start()), line[:600], is_corr))
    return inv


def key(s: str) -> str:
    """Comparison key robust to whitespace/asterisk/punctuation differences."""
    return re.sub(r"[^a-z0-9$]", "", norm(s).lower())


@dataclass
class ArticleCheck:
    article_id: int
    external_id: int | None
    date: str | None
    url: str
    source_entries: int
    db_records: int
    matched: int = 0
    missing: list[SourceEntry] = field(default_factory=list)
    split: list[tuple[SourceEntry, list[int]]] = field(default_factory=list)
    merged: list[tuple[int, int]] = field(default_factory=list)          # (award_id, anchors inside)
    no_anchor_records: list[int] = field(default_factory=list)


def reconcile(article_id: int, external_id: int | None, date: str | None, url: str, html: str,
              records: list[tuple[int, str]]) -> ArticleCheck:
    """One-to-one assignment of source anchor sentences to records, in source order.
    records: [(award_action_id, raw_text)] for this article, in action order."""
    inv = enumerate_entries(html)
    chk = ArticleCheck(article_id, external_id, date, url, len(inv.entries), len(records))
    rec = [(rid, key(t), len(ANCHOR_RE.findall(norm(t)))) for rid, t in records]
    capacity = {rid: n for rid, _, n in rec}
    used: dict[int, int] = {rid: 0 for rid, _, _ in rec}
    # Most specific anchors first (e.g. those carrying a contract number), so a generic
    # "..., is the contracting activity." cannot claim a record that belongs to a specific one.
    for e in sorted(inv.entries, key=lambda x: -len(key(x.anchor_sentence))):
        k = key(e.anchor_sentence)
        k_short = k[-120:] if len(k) > 120 else k
        cand = [rid for rid, rk, _ in rec if k_short and k_short in rk and used[rid] < max(capacity[rid], 1)]
        if cand:
            used[cand[0]] += 1
            chk.matched += 1
        else:
            chk.missing.append(e)
    for rid, rk, n in rec:
        if n == 0:
            chk.no_anchor_records.append(rid)
        elif n > 1:
            chk.merged.append((rid, n))
    return chk


def load_html(path: str, root: Path) -> str:
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    return p.read_text(encoding="utf-8", errors="replace")
