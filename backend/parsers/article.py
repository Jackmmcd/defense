"""Daily contract article parsing: metadata + ordered body blocks.

Body detection is heuristic and structure-tolerant: candidate containers are
scored by how many paragraphs look like contract award language, so the parser
does not hinge on one CSS class. Navigation, social links and footers are
removed before scoring and never become blocks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from bs4 import BeautifulSoup, NavigableString, Tag

from backend.parsers.archive import ARTICLE_PATH_RE
from backend.parsers.text_utils import clean_ws, date_from_slug_or_title

AWARD_LANGUAGE_RE = re.compile(
    r"\b(?:awarded|award|contract|modification|delivery order|task order|contracting activity)\b", re.I
)
# Always removed (never contain article text).
_STRIP_TAGS = ["script", "style", "noscript", "iframe", "svg", "button"]
# Removed only when they do not contain the award text: real DNN pages wrap the
# whole page in a single <form id="Form">, so stripping <form> blindly empties the page.
_STRIP_IF_NO_CONTENT = ["nav", "header", "footer", "form", "aside"]
_STRIP_CLASS_RE = re.compile(r"(?:share|social|breadcrumb|footer|header|nav|menu|related|subscribe|print|tags?$)", re.I)
_BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "td"}


@dataclass
class BodyBlock:
    index: int
    text: str
    tag: str
    is_bold: bool = False
    is_centered: bool = False


@dataclass
class ParsedArticle:
    title: str | None
    announcement_date: date | None
    canonical_url: str | None
    external_article_id: int | None
    blocks: list[BodyBlock] = field(default_factory=list)
    body_selector: str | None = None
    is_contract_announcement: bool = False

    @property
    def body_text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


def _meta(soup: BeautifulSoup, *names: str) -> str | None:
    for n in names:
        el = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if el and el.get("content"):
            return clean_ws(el["content"])
    return None


def _describe(el: Tag) -> str:
    cls = ".".join(el.get("class", []) or [])
    ident = f"#{el['id']}" if el.get("id") else ""
    return f"{el.name}{ident}{'.' + cls if cls else ''}"


def _strip_chrome(soup: BeautifulSoup) -> None:
    for t in soup(_STRIP_TAGS):
        t.decompose()
    for t in soup(_STRIP_IF_NO_CONTENT):
        if t.attrs is not None and len(AWARD_LANGUAGE_RE.findall(t.get_text(" "))) < 2:
            t.decompose()
    for el in soup.find_all(True):
        if el.attrs is None:
            continue
        classes = " ".join(el.get("class", []) or []) + " " + (el.get("id") or "")
        if classes.strip() and _STRIP_CLASS_RE.search(classes) and el.name not in ("p", "strong", "b", "body", "html"):
            # Only strip if it does not itself contain award language (avoid nuking content)
            txt = el.get_text(" ")
            if len(AWARD_LANGUAGE_RE.findall(txt)) < 2:
                el.decompose()


# Elements that start a new line of text. Everything else (strong, em, a, span, ...) is inline.
_BREAKING = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "table", "tbody", "tr", "td", "th",
             "blockquote", "pre", "section", "article", "header", "footer", "center", "hr"}


def _iter_blocks(container: Tag) -> list[BodyBlock]:
    """Lines of text in document order. A new line starts at every block-level element boundary and
    at every <br>, so <p>-per-paragraph pages, <div>-per-paragraph pages and older pages that separate
    entries with <br> inside one <div> all yield one block per paragraph."""
    blocks: list[BodyBlock] = []
    buf: list[tuple[str, bool]] = []          # (text, inside <strong>/<b>/<h*>)
    ctx: dict = {"tag": container.name, "centered": False}

    def flush() -> None:
        text = clean_ws("".join(t for t, _ in buf))
        if text:
            strong_text = clean_ws("".join(t for t, s in buf if s))
            is_bold = bool(strong_text) and strong_text == text
            blocks.append(BodyBlock(len(blocks), text, ctx["tag"], is_bold, ctx["centered"]))
        buf.clear()

    def walk(el: Tag, in_strong: bool) -> None:
        for child in el.children:
            if isinstance(child, NavigableString):
                if type(child).__name__ in ("Comment", "Declaration", "ProcessingInstruction", "Doctype"):
                    continue
                buf.append((str(child), in_strong))
            elif not isinstance(child, Tag):
                continue
            elif child.name == "br":
                flush()
            elif child.name in _BREAKING:
                flush()
                saved = dict(ctx)
                style = (child.get("style") or "").replace(" ", "").lower()
                ctx["tag"] = child.name
                ctx["centered"] = ctx["centered"] or "text-align:center" in style or \
                    (child.get("align") or "").lower() == "center"
                walk(child, in_strong or child.name.startswith("h") and len(child.name) == 2)
                flush()
                ctx.update(saved)
            else:
                walk(child, in_strong or child.name in ("strong", "b"))

    walk(container, False)
    flush()
    if blocks:
        return blocks
    return _iter_blocks_legacy(container)


def _iter_blocks_legacy(container: Tag) -> list[BodyBlock]:
    blocks: list[BodyBlock] = []
    for el in container.find_all(list(_BLOCK_TAGS)):
        # skip nested block tags (e.g. <p> inside <li>); the inner tag is visited itself
        if el.find(list(_BLOCK_TAGS)):
            continue
        text = clean_ws(el.get_text(" "))
        if not text:
            continue
        style = (el.get("style") or "").replace(" ", "").lower()
        centered = "text-align:center" in style or (el.get("align") or "").lower() == "center"
        strong = el.find(["strong", "b"])
        is_bold = el.name.startswith("h") or bool(strong and clean_ws(strong.get_text(" ")) == text)
        blocks.append(BodyBlock(len(blocks), text, el.name, is_bold, centered))

    if not blocks:
        # Fallback: text separated by <br> inside a bare div.
        raw = container.get_text("\n")
        for line in re.split(r"\n\s*\n|\n", raw):
            t = clean_ws(line)
            if t:
                blocks.append(BodyBlock(len(blocks), t, "text"))
    return blocks


def _score(container: Tag) -> int:
    score = 0
    for p in container.find_all(["p", "div", "li"], recursive=True):
        if p.find(["p", "div", "li"]):
            continue
        t = p.get_text(" ")
        if "$" in t and AWARD_LANGUAGE_RE.search(t):
            score += 3
        elif AWARD_LANGUAGE_RE.search(t):
            score += 1
    return score


def find_body(soup: BeautifulSoup) -> tuple[Tag, str]:
    preferred = [
        {"itemprop": "articleBody"},
        {"class": re.compile(r"\b(?:body|article-body|content-body|ntext|article-content)\b", re.I)},
    ]
    best: tuple[int, Tag] | None = None
    for attrs in preferred:
        for el in soup.find_all(True, attrs=attrs):
            s = _score(el)
            if s > 0 and (best is None or s > best[0] or (s == best[0] and len(el.get_text()) < len(best[1].get_text()))):
                best = (s, el)
        if best:
            return best[1], _describe(best[1])
    # Generic fallback: the smallest container holding most of the award language.
    candidates = soup.find_all(["article", "main", "section", "div"])
    total = _score(soup.body or soup)
    chosen: Tag | None = None
    for el in candidates:
        s = _score(el)
        if total and s >= 0.8 * total:
            if chosen is None or len(el.get_text()) < len(chosen.get_text()):
                chosen = el
    if chosen is not None:
        return chosen, _describe(chosen)
    return soup.body or soup, "body"


def parse_article_html(html: str, url: str | None = None) -> ParsedArticle:
    soup = BeautifulSoup(html, "lxml")
    title = _meta(soup, "og:title", "twitter:title")
    h1 = soup.find("h1")
    if h1 and clean_ws(h1.get_text(" ")):
        title = clean_ws(h1.get_text(" "))
    if not title and soup.title:
        title = clean_ws(soup.title.get_text(" ")).split(" > ")[0]
    if title:
        title = re.sub(r"\s*[|>]\s*U\.S\. Department of (?:Defense|War).*$", "", title)

    canon = None
    link = soup.find("link", rel="canonical")
    if link and link.get("href"):
        canon = link["href"]
    canon = canon or _meta(soup, "og:url") or url
    ext_id = None
    for cand in (canon, url):
        if cand:
            m = ARTICLE_PATH_RE.search(cand)
            if m:
                ext_id = int(m.group(1))
                break

    ann = date_from_slug_or_title(title)
    if not ann:
        pub = _meta(soup, "article:published_time", "DC.date.issued", "date")
        if pub and re.match(r"\d{4}-\d{2}-\d{2}", pub):
            y, mth, d = pub[:10].split("-")
            ann = date(int(y), int(mth), int(d))
    if not ann and canon:
        ann = date_from_slug_or_title(canon.rstrip("/").split("/")[-1])

    _strip_chrome(soup)
    body, selector = find_body(soup)
    # Remove the title heading from the body if present.
    blocks = [b for b in _iter_blocks(body) if not (title and b.text == title)]
    for i, b in enumerate(blocks):
        b.index = i

    is_contract = bool(title and re.match(r"\s*contracts?\s+for\b", title, re.I)) or (
        sum(1 for b in blocks if "$" in b.text and AWARD_LANGUAGE_RE.search(b.text)) >= 1
        and bool(canon and "/News/Contracts/" in canon)
    )
    return ParsedArticle(title, ann, canon, ext_id, blocks, selector, is_contract)
