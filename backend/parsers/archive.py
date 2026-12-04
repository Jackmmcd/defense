"""Archive listing page parsing (discovery of daily contract announcements).

The parser deliberately avoids depending on a single CSS class. It scans every
element attribute (href, but also data/custom attributes such as article-url
used by DNN/Vue listing widgets) for URLs that match the contract-article path
pattern, then verifies each candidate looks like a daily contracts announcement
using its title and/or slug. Navigation links never match the article pattern.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from backend.parsers.text_utils import clean_ws, date_from_slug_or_title

# /News/Contracts/Contract/Article/606695/contracts-for-sep-26-2014/
# /News/Contracts/Article/606695/contracts-for-sep-26-2014/
ARTICLE_PATH_RE = re.compile(
    r"/News/Contracts/(?:Contract/)?Article/(\d{4,9})(?:/([A-Za-z0-9\-_.%]*))?/?", re.I
)
CONTRACT_TITLE_RE = re.compile(r"^\s*contracts?\s+for\b", re.I)
CONTRACT_SLUG_RE = re.compile(r"^contracts?-for-", re.I)


@dataclass
class DiscoveredLink:
    url: str
    external_article_id: int
    slug: str | None
    title: str | None
    announcement_date: date | None
    verified: bool
    verification: str
    alias_urls: list[str] = field(default_factory=list)


@dataclass
class ArchivePageResult:
    links: list[DiscoveredLink] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

    @property
    def earliest(self) -> date | None:
        ds = [l.announcement_date for l in self.links if l.announcement_date]
        return min(ds) if ds else None

    @property
    def latest(self) -> date | None:
        ds = [l.announcement_date for l in self.links if l.announcement_date]
        return max(ds) if ds else None


def normalize_url(url: str, base: str) -> str:
    absu = urljoin(base, url.strip())
    parts = urlsplit(absu)
    path = parts.path
    if not path.endswith("/"):
        path += "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, "", ""))


def canonical_article_url(base: str, external_id: int, slug: str | None) -> str:
    root = base.rstrip("/")
    return f"{root}/News/Contracts/Contract/Article/{external_id}/" + (f"{slug}/" if slug else "")


def _text_near(el) -> str | None:
    for attr in ("title", "aria-label", "data-title"):
        if el.get(attr):
            return clean_ws(el.get(attr))
    t = clean_ws(el.get_text(" "))
    return t or None


def parse_archive_page(html: str, page_url: str) -> ArchivePageResult:
    soup = BeautifulSoup(html, "lxml")
    for bad in soup(["script", "style", "noscript"]):
        # Keep JSON-in-script out; listing widgets render real attributes.
        bad.decompose()
    found: dict[int, DiscoveredLink] = {}
    seen_urls: dict[int, list[str]] = {}
    result = ArchivePageResult()

    for el in soup.find_all(True):
        for attr, val in el.attrs.items():
            if not isinstance(val, str) or "Article/" not in val:
                continue
            m = ARTICLE_PATH_RE.search(val)
            if not m:
                continue
            ext_id = int(m.group(1))
            slug = (m.group(2) or "").strip("/") or None
            url = normalize_url(val[: m.end()] if val.startswith("/") or val.startswith("http") else m.group(0), page_url)
            title = _text_near(el) if attr == "href" else (el.get("title") or el.get("article-title"))
            title = clean_ws(title) if title else None
            listed_date_attr = el.get("publish-date-ap") or el.get("data-date") or el.get("datetime")
            ann_date = (
                date_from_slug_or_title(title)
                or date_from_slug_or_title(listed_date_attr)
                or date_from_slug_or_title(slug)
            )
            title_ok = bool(title and CONTRACT_TITLE_RE.search(title))
            slug_ok = bool(slug and CONTRACT_SLUG_RE.search(slug))
            if title_ok or slug_ok:
                verified, how = True, "title" if title_ok else "slug"
            else:
                # The path is under /News/Contracts/ but no evidence it is a daily
                # announcement; keep as unverified so the fetch stage can confirm.
                verified, how = False, "path_only"
            urls_for = seen_urls.setdefault(ext_id, [])
            if url not in urls_for:
                urls_for.append(url)
            prev = found.get(ext_id)
            link = DiscoveredLink(url, ext_id, slug, title if title_ok else (prev.title if prev else title),
                                  ann_date or (prev.announcement_date if prev else None), verified or bool(prev and prev.verified),
                                  how)
            if prev and prev.slug and not link.slug:
                link.slug = prev.slug
                link.url = prev.url
            found[ext_id] = link

    for ext_id, link in found.items():
        link.alias_urls = [u for u in seen_urls.get(ext_id, []) if u != link.url]
        if link.verified:
            result.links.append(link)
        else:
            result.rejected.append(link.url)
    result.links.sort(key=lambda l: (l.announcement_date or date.min, l.external_article_id), reverse=True)
    return result
