"""Internet Archive (Wayback Machine) retrieval of the same official documents.

Used when the origin refuses automated clients (SOURCE_MODE=wayback). Requests
the *original archived bytes* (`id_` modifier) of the official URL, closest to
WAYBACK_TIMESTAMP, through the same polite client (honest User-Agent,
archive.org robots.txt, <= 1 request/second, backoff on 429/5xx).

Provenance: every result carries the mirror URL and snapshot timestamp, stored
on archive_pages / articles (retrieved_via='wayback'). Nothing is fabricated: a
missing capture is recorded as not found; an archived capture of an error page
(e.g. an origin "Access Denied" that the archive happened to save) is rejected
as unusable instead of being parsed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from backend.config import Settings, get_settings
from backend.crawler.http import AccessBlocked, FetchError, FetchResult, NotFound, PoliteClient, looks_blocked

SNAPSHOT_RE = re.compile(r"/web/(\d{4,14})(?:id_)?/")
ORIGIN_HOSTS = ("www.war.gov", "www.defense.gov")


@dataclass
class MirrorResult(FetchResult):
    original_url: str = ""
    mirror_url: str = ""
    snapshot_timestamp: str | None = None
    retrieved_via: str = "wayback"


def host_variants(url: str) -> list[str]:
    """The same path on war.gov and defense.gov (the archive keys captures by host)."""
    parts = urlsplit(url)
    out = [url]
    if parts.netloc.lower() in ORIGIN_HOSTS:
        for h in ORIGIN_HOSTS:
            if h != parts.netloc.lower():
                out.append(urlunsplit((parts.scheme or "https", h, parts.path, parts.query, "")))
    return out


class WaybackClient:
    """Drop-in replacement for PoliteClient.get(original_url) returning archived bytes."""

    retrieved_via = "wayback"

    def __init__(self, settings: Settings | None = None, transport=None, inner: PoliteClient | None = None):
        self.s = settings or get_settings()
        self.inner = inner or PoliteClient(self.s, transport=transport)

    def close(self) -> None:
        self.inner.close()

    def mirror_url(self, original: str, timestamp: str | None = None) -> str:
        ts = timestamp or self.s.wayback_timestamp
        return f"{self.s.wayback_base.rstrip('/')}/{ts}id_/{original}"

    def get(self, url: str, timestamp: str | None = None) -> MirrorResult:
        last: FetchError | None = None
        for candidate in host_variants(url):
            murl = self.mirror_url(candidate, timestamp)
            try:
                res = self.inner.get(murl)
            except NotFound as e:
                last = e
                continue
            except AccessBlocked as e:
                # A 403 that came back *through a snapshot URL* is an archived error page,
                # not archive.org refusing us. archive.org denying us = no snapshot in URL.
                if e.status == 403 and "robots.txt" not in str(e) and SNAPSHOT_RE.search(murl):
                    last = FetchError(f"archived capture of {candidate} is an access-denied page", "archived_error", 403)
                    continue
                raise
            m = SNAPSHOT_RE.search(res.final_url)
            if looks_blocked(res.status, res.text):
                last = FetchError(f"archived capture of {candidate} is an error page", "archived_error", res.status)
                continue
            return MirrorResult(url=url, final_url=res.final_url, status=res.status, text=res.text, content=res.content,
                                original_url=candidate, mirror_url=res.final_url,
                                snapshot_timestamp=m.group(1) if m else None)
        if isinstance(last, NotFound):
            raise NotFound(f"no archived capture for {url}")
        raise last or NotFound(f"no archived capture for {url}")


def make_client(source: str | None = None, settings: Settings | None = None):
    s = settings or get_settings()
    mode = (source or s.source_mode).lower()
    if mode == "wayback":
        return WaybackClient(s)
    if mode == "live":
        return PoliteClient(s)
    raise ValueError(f"unknown source mode {mode!r} (live | wayback)")
