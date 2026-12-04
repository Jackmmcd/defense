"""Compare the independent announcement inventory (reports/audit/inventory.csv, if present) with the
production database, and write coverage tables, missing lists and date/ID anomaly lists (read-only)."""
from __future__ import annotations

import collections
import csv
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import get_settings


def _nth(y, m, wd, n):
    if n > 0:
        d = date(y, m, 1)
        d += timedelta(days=(wd - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = (date(y, m + 1, 1) if m < 12 else date(y + 1, 1, 1)) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - wd) % 7)


def _obs(d):
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def federal_holidays(y: int) -> set[date]:
    h = {_obs(date(y, 1, 1)), _nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _nth(y, 5, 0, -1), _obs(date(y, 7, 4)),
         _nth(y, 9, 0, 1), _nth(y, 10, 0, 2), _obs(date(y, 11, 11)), _nth(y, 11, 3, 4), _obs(date(y, 12, 25))}
    if y >= 2021:
        h.add(_obs(date(y, 6, 19)))
    return h


def business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in federal_holidays(d.year):
            out.append(d)
        d += timedelta(days=1)
    return out


def report(session: Session, start: date, end: date, out_dir: Path) -> dict:
    base = get_settings().source_base_url.rstrip("/")
    db = {}
    for r in session.execute(text("""
        select a.external_article_id, a.announcement_date, a.title, a.canonical_url, a.crawl_status, a.parse_status,
               (select count(*) from award_actions w where w.article_id = a.id) n
        from articles a where a.external_article_id is not null""")).mappings():
        db[r["external_article_id"]] = dict(r)
    inv_path = out_dir / "inventory.csv"
    inv = {}
    if inv_path.exists():
        for r in csv.DictReader(open(inv_path, encoding="utf-8")):
            inv[int(r["article_id"])] = r
    union = set(db) | set(inv)
    rows = []
    for aid in union:
        d_db = db.get(aid, {}).get("announcement_date")
        d_meta = inv.get(aid, {}).get("publish_date_meta") or None
        d = date.fromisoformat(d_meta) if d_meta else d_db
        if not d or not (start <= d <= end):
            continue
        rec = db.get(aid, {})
        title = rec.get("title") or inv.get(aid, {}).get("title")
        rows.append({
            "article_id": aid, "date": d, "date_in_db": d_db, "date_publication_meta": d_meta,
            "date_mismatch": bool(d_meta and d_db and str(d_db) != d_meta),
            "title": title, "kind": "correction" if title and "correct" in title.lower() else "daily announcement",
            "url": rec.get("canonical_url") or f"{base}/News/Contracts/Contract/Article/{aid}/{inv.get(aid, {}).get('slug') or ''}",
            "in_independent_inventory": aid in inv, "in_database": aid in db,
            "db_crawl_status": rec.get("crawl_status"), "db_parse_status": rec.get("parse_status"),
            "award_records": rec.get("n", 0),
            "scraped": rec.get("crawl_status") == "fetched" and rec.get("n", 0) > 0,
        })
    rows.sort(key=lambda r: (r["date"], r["article_id"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with open(out_dir / "announcement_inventory.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(out_dir / "missing_announcements.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows([r for r in rows if not r["scraped"]])
    have_dates = {r["date"] for r in rows}
    bdays = business_days(start, end)
    no_announcement = [d for d in bdays if d not in have_dates]
    with open(out_dir / "business_days_without_announcement.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "weekday"])
        w.writerows([(d, d.strftime("%A")) for d in no_announcement])

    def table(keyf):
        t = collections.OrderedDict()
        for r in rows:
            k = keyf(r["date"])
            e = t.setdefault(k, collections.Counter())
            e["found"] += 1
            e["scraped"] += int(r["scraped"])
            e["records"] += r["award_records"] if r["scraped"] else 0
        for d in bdays:
            t.setdefault(keyf(d), collections.Counter())["business_days"] += 1
        return t
    yearly, monthly = table(lambda d: str(d.year)), table(lambda d: d.strftime("%Y-%m"))
    for name, t in (("coverage_by_year.csv", yearly), ("coverage_by_month.csv", monthly)):
        with open(out_dir / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["period", "official_announcements_found", "announcements_scraped", "missing", "coverage_pct",
                        "business_days", "award_records_scraped"])
            for k in sorted(t):
                e = t[k]
                cov = round(100 * e["scraped"] / e["found"], 1) if e["found"] else None
                w.writerow([k, e["found"], e["scraped"], e["found"] - e["scraped"], cov, e["business_days"], e["records"]])
    by_date = sorted((r for r in rows if r["in_database"]), key=lambda r: (r["date"], r["article_id"]))
    inversions = sum(1 for a, b in zip(by_date, by_date[1:]) if b["article_id"] < a["article_id"] and b["date"] > a["date"])
    same_day = collections.Counter(r["date"] for r in rows)
    return {
        "independent_inventory_present": bool(inv),
        "independent_inventory_size": len(inv),
        "announcements_in_range": len(rows),
        "scraped": sum(r["scraped"] for r in rows),
        "not_scraped": sum(not r["scraped"] for r in rows),
        "found_only_by_independent_inventory": sum(r["in_independent_inventory"] and not r["in_database"] for r in rows),
        "in_db_not_in_inventory": sum(r["in_database"] and not r["in_independent_inventory"] for r in rows) if inv else None,
        "date_mismatches": sum(r["date_mismatch"] for r in rows),
        "business_days": len(bdays),
        "business_days_without_announcement": len(no_announcement),
        "dates_with_more_than_one_announcement": sum(1 for v in same_day.values() if v > 1),
        "article_id_order_inversions": inversions,
    }
