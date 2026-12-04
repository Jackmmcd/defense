"""Text helpers: whitespace, hashing, sentence splitting, dates and number words."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date

_WS = re.compile(r"\s+")


def clean_ws(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace(" ", " ").replace("​", "")
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-")
    return _WS.sub(" ", text).strip()


def sha256(text: str | bytes) -> str:
    if isinstance(text, str):
        text = text.encode("utf-8")
    return hashlib.sha256(text).hexdigest()


def block_hash(text: str) -> str:
    """Stable hash of a block's normalized text (keys caches and manual corrections)."""
    return sha256(clean_ws(text))


# --- sentence splitting -----------------------------------------------------
_ABBREVIATIONS = {
    "co", "corp", "inc", "ltd", "llc", "l.l.c", "l.p", "lp", "jr", "sr", "bros", "no", "nos",
    "st", "ft", "mt", "dr", "mr", "mrs", "ms", "u.s", "u.k", "d.c", "vs", "dept", "assn",
    "jan", "feb", "mar", "apr", "aug", "sep", "sept", "oct", "nov", "dec", "est", "approx",
    "a.g", "s.a", "s.p.a", "n.v", "b.v", "plc", "pty", "e.g", "i.e", "etc", "intl", "mfg",
    "ala", "ariz", "ark", "calif", "colo", "conn", "del", "fla", "ga", "ill", "ind", "kan",
    "ky", "la", "md", "mass", "mich", "minn", "miss", "mo", "mont", "neb", "nev", "okla",
    "ore", "pa", "tenn", "va", "vt", "wash", "wis", "wyo",
}

_SENT_END = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z(\"*$0-9])")


def split_sentences(text: str) -> list[str]:
    """Split on sentence boundaries without breaking on 'Co.', 'Dec.', 'U.S.' etc."""
    text = clean_ws(text)
    if not text:
        return []
    out: list[str] = []
    start = 0
    for m in _SENT_END.finditer(text):
        end = m.start()
        chunk = text[start:end].rstrip()
        # last token before the period
        tail = re.search(r"([A-Za-z.]+)\.[\"')\]]?$", chunk)
        if tail:
            tok = tail.group(1).lower().rstrip(".")
            # "Co.", "Dec.", single letters and dotted initials ("C.E.", "G.D.O.", "U.S.A.")
            if tok in _ABBREVIATIONS or len(tok) == 1 or re.fullmatch(r"(?:[a-z]\.)+[a-z]", tok):
                continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [s for s in out if s]


# --- dates ------------------------------------------------------------------
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9,
    "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_RE = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
DATE_FULL_RE = re.compile(rf"\b({_MONTH_RE})\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I)
DATE_MONTH_RE = re.compile(rf"\b({_MONTH_RE})\s+(\d{{4}})\b", re.I)
DATE_NUMERIC_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _month(tok: str) -> int | None:
    return MONTHS.get(tok.lower().rstrip("."))


def parse_date_phrase(text: str) -> tuple[date | None, str | None, str | None]:
    """Return (date, precision, matched_text). Month-only dates are NOT expanded to a day."""
    m = DATE_FULL_RE.search(text)
    if m:
        mo = _month(m.group(1))
        try:
            return date(int(m.group(3)), mo, int(m.group(2))), "day", m.group(0)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            pass
    m = DATE_NUMERIC_RE.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2))), "day", m.group(0)
        except ValueError:
            pass
    m = DATE_MONTH_RE.search(text)
    if m:
        return None, "month", m.group(0)
    return None, None, None


_SLUG_DATE = re.compile(r"(?:contracts?-for-)?([a-z]+)-(\d{1,2})-(\d{4})", re.I)


def date_from_slug_or_title(text: str | None) -> date | None:
    if not text:
        return None
    d, prec, _ = parse_date_phrase(text)
    if d:
        return d
    m = _SLUG_DATE.search(text)
    if m and _month(m.group(1)):
        try:
            return date(int(m.group(3)), _month(m.group(1)), int(m.group(2)))  # type: ignore[arg-type]
        except ValueError:
            return None
    return None


# --- number words -----------------------------------------------------------
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
}


def word_to_int(tok: str) -> int | None:
    tok = tok.lower().replace(",", "").strip()
    if tok.isdigit():
        return int(tok)
    if tok in NUMBER_WORDS:
        return NUMBER_WORDS[tok]
    if "-" in tok:
        a, _, b = tok.partition("-")
        if a in NUMBER_WORDS and b in NUMBER_WORDS:
            return NUMBER_WORDS[a] + NUMBER_WORDS[b]
    return None
