"""Phase 2 audit: independent inventory of daily contract announcements (writes files only).

Discovery method deliberately differs from the production scraper (which stitched archive listing
pages 1-250 from whatever snapshot of each page number existed):

  * for every calendar month in the range, ask the Internet Archive capture index (exact-URL lookups,
    fast) when the MAIN contracts listing - which always shows the newest announcements - was captured,
    on both www.war.gov and www.defense.gov;
  * download about one archived copy per week (each lists ~2 weeks of announcements);
  * record every daily announcement listed, with the listing's own publication metadata
    (publish-date-jss / publish-date-ap attributes) and how many independent snapshots listed it;
  * where weekly sampling leaves a hole, repeat with page-2 and page-3 captures.

Snapshots are cached under storage/audit/snapshots so the run is resumable. No database table is
written; the comparison with the production database is done by `inventory_report`.
"""
from __future__ import annotations

import csv
import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from backend.config import PROJECT_ROOT, get_settings
from backend.crawler.backfill import cdx_capture_url, choose_spaced, parse_timestamps
from backend.crawler.http import FetchError, NotFound, PoliteClient
from backend.crawler.wayback import WaybackClient

log = logging.getLogger("audit.inventory")
ARTICLE_RE = re.compile(r"/News/Contracts/(?:Contract/)?Article/(\d{4,9})(?:/([A-Za-z0-9\-_.%]*))?", re.I)
HOSTS = ("www.war.gov", "www.defense.gov")
CACHE = PROJECT_ROOT / "storage" / "audit" / "snapshots"


def parse_listing(html: str) -> list[dict]:
    """Announcements listed on a listing page, from widget attributes and plain links (independent parser)."""
    soup = BeautifulSoup(html, "lxml")
    found: dict[int, dict] = {}
    for el in soup.find_all(True):
        url = el.get("article-url") or el.get("href") or ""
        m = ARTICLE_RE.search(url) if isinstance(url, str) else None
        if not m:
            continue
        aid = int(m.group(1))
        title = el.get("article-title") or el.get_text(" ", strip=True) or None
        rec = found.setdefault(aid, {"article_id": aid, "slug": (m.group(2) or "").strip("/") or None,
                                     "title": None, "publish_date_meta": None, "publish_date_ap": None})
        if title and (rec["title"] is None or el.get("article-title")):
            rec["title"] = title
        if el.get("publish-date-jss"):
            rec["publish_date_meta"] = el.get("publish-date-jss")[:10]
        if el.get("publish-date-ap"):
            rec["publish_date_ap"] = el.get("publish-date-ap")
    return [r for r in found.values() if r["slug"] and r["slug"].lower().startswith("contract")
            or (r["title"] or "").lower().startswith("contract")]


def months(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        yield d, min(nxt - timedelta(days=1), end)
        d = nxt


def build_inventory(start: date, end: date, out_dir: Path, spacing_days: int = 6) -> dict:
    s = get_settings()
    inner = PoliteClient(s)
    wb = WaybackClient(s, inner=inner)
    inv: dict[int, dict] = {}
    stats = {"index_queries": 0, "snapshots_downloaded": 0, "snapshots_cached": 0, "errors": 0}

    def take(listing: str, ts: str):
        cache = CACHE / listing.replace("/", "_").replace("?", "_") / f"{ts}.html"
        if cache.exists():
            html = cache.read_text(encoding="utf-8", errors="replace")
            stats["snapshots_cached"] += 1
        else:
            try:
                html = wb.get(f"https://{listing}", timestamp=ts).text
            except NotFound:
                return
            except FetchError as e:
                stats["errors"] += 1
                log.warning("snapshot failed %s %s: %s", listing, ts, e)
                return
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(html, encoding="utf-8")
            stats["snapshots_downloaded"] += 1
        for r in parse_listing(html):
            rec = inv.setdefault(r["article_id"], {**r, "seen_in": 0, "first_snapshot": ts, "listings": set()})
            rec["seen_in"] += 1
            rec["listings"].add(listing)
            for k in ("title", "publish_date_meta", "publish_date_ap"):
                rec[k] = rec[k] or r[k]

    try:
        for suffix in ("", "?Page=2", "?Page=3"):
            for m_start, m_end in months(start, end):
                if suffix and not _has_hole(inv, m_start, m_end):
                    continue
                lag = 14 * (1 if not suffix else int(suffix[-1]))
                for host in HOSTS:
                    listing = f"{host}/News/Contracts/{suffix}"
                    q = cdx_capture_url(listing, m_start, min(m_end + timedelta(days=lag), date.today()))
                    stats["index_queries"] += 1
                    try:
                        stamps = parse_timestamps(inner.get(q).text)
                    except (FetchError, ValueError) as e:
                        stats["errors"] += 1
                        log.warning("index lookup failed %s %s: %s", listing, m_start, e)
                        continue
                    for ts in choose_spaced(stamps, spacing_days):
                        take(listing, ts)
                log.info("%s %s: %d announcements in inventory", suffix or "page1", m_start.strftime("%Y-%m"), len(inv))
    finally:
        inner.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for r in inv.values():
        rows.append({k: (";".join(sorted(v)) if isinstance(v, set) else v) for k, v in r.items()})
    with open(out_dir / "inventory.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["article_id", "slug", "title", "publish_date_meta", "publish_date_ap",
                                          "seen_in", "first_snapshot", "listings"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["publish_date_meta"] or "", r["article_id"])))
    stats["announcements"] = len(inv)
    (out_dir / "inventory_stats.json").write_text(json.dumps(stats, indent=1))
    return stats


def _date_of(r: dict) -> date | None:
    for v in (r.get("publish_date_meta"),):
        if v:
            try:
                return date.fromisoformat(v[:10])
            except ValueError:
                pass
    return None


def _has_hole(inv: dict, m_start: date, m_end: date, max_gap: int = 4) -> bool:
    days = sorted({d for d in (_date_of(r) for r in inv.values()) if d and m_start <= d <= m_end})
    if not days:
        return True
    pts = [m_start - timedelta(days=1)] + days + [m_end + timedelta(days=1)]
    return any((b - a).days > max_gap for a, b in zip(pts, pts[1:]))
