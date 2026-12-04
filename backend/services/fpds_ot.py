"""Stage E3 (fpds-ot): harvest DoD Other Transaction records from FPDS.

    python -m backend.cli fpds-ot --since 2023-10-01 [--until 2026-11-19] [--force] [--max-pages N]
    python -m backend.cli fpds-ot --relink          (re-match companies; no network)

Why: OTAs are frequently absent from the daily announcements and USAspending does not carry
them, so companies funded mainly through OTAs (Saronic, for example) were invisible. FPDS is
queried by contract type and date window, not by company, so OT-only companies are found too.

Rules:
* A separate source. Rows live in fpds_ot_transactions; nothing in the announcement or
  interpretation layers is modified, and FPDS values are never added into announced values.
* Harvest windows are calendar months of signature dates. Progress is saved per page, so an
  interrupted run resumes; windows inside the last `refresh_days` are re-read on every run
  because DoD reports late and corrects records.
* Companies: an FPDS UEI already linked to a company reuses that link; otherwise the vendor
  name goes through the same deterministic normalization as announcement names (alias cache,
  exact / suffix-equivalent match, otherwise a new company). Nothing is merged on similarity.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from xml.etree.ElementTree import ParseError

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.crawler.http import AccessBlocked, FetchError, PoliteClient
from backend.enrichment.fpds import PAGE_SIZE, feed_url, ot_query, parse_entry, parse_feed
from backend.models import FpdsHarvestWindow, FpdsOtTransaction
from backend.services.normalizer import resolve_company
from backend.services.runs import now, record_error, tracked_run

log = logging.getLogger("fpds_ot")

DEFAULT_SINCE = date(2023, 10, 1)       # FY2024
REFRESH_DAYS = 120
SPLIT_THRESHOLD_OFFSET = 5000           # > 500 pages in one month: split into smaller windows
MAX_CONSECUTIVE_NETWORK_ERRORS = 3      # e.g. laptop offline/asleep: stop instead of failing every window


def month_windows(since: date, until: date) -> list[tuple[date, date]]:
    out = []
    cur = since.replace(day=1)
    while cur <= until:
        nxt = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
        out.append((max(cur, since), min(nxt - timedelta(days=1), until)))
        cur = nxt
    return out


def split_window(start: date, end: date) -> list[tuple[date, date]]:
    out, cur = [], start
    while cur <= end:
        stop = min(cur + timedelta(days=6), end)
        out.append((cur, stop))
        cur = stop + timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# company matching
# ---------------------------------------------------------------------------
class CompanyMatcher:
    def __init__(self, session: Session):
        self.session = session
        self.by_uei: dict[str, int] = {}
        for uei, cid in session.execute(text("""
                SELECT DISTINCT ON (uei) uei, company_id FROM fpds_ot_transactions
                WHERE uei IS NOT NULL AND company_id IS NOT NULL ORDER BY uei, harvested_at""")):
            self.by_uei[uei] = cid
        # USAspending enrichment: a contract with one announced contractor ties its UEI to that company.
        for uei, cid in session.execute(text("""
                SELECT e.recipient_uei, min(ac.company_id)
                FROM contract_enrichments e
                JOIN award_actions a ON a.contract_id = e.contract_id
                JOIN award_companies ac ON ac.award_action_id = a.id
                WHERE e.match_status = 'matched' AND e.recipient_uei IS NOT NULL
                  AND e.recipient_matches_announcement IS TRUE AND a.company_count = 1
                GROUP BY e.recipient_uei HAVING count(DISTINCT ac.company_id) = 1""")):
            self.by_uei.setdefault(uei, cid)
        self.created = 0

    def match(self, row: dict) -> tuple[int | None, str | None]:
        uei = row.get("uei")
        if uei and uei in self.by_uei:
            return self.by_uei[uei], "uei"
        name = row.get("vendor_name") or row.get("uei_legal_name")
        if not name:
            return None, None
        company, method, _, _ = resolve_company(self.session, name, _title(row.get("vendor_city")),
                                                row.get("vendor_state"), row.get("vendor_country"),
                                                row.get("signed_date"))
        if method == "new_entity":
            self.created += 1
        if uei:
            self.by_uei[uei] = company.id
        return company.id, method


def _title(v: str | None) -> str | None:
    return v.title() if v else v


# ---------------------------------------------------------------------------
# harvest
# ---------------------------------------------------------------------------
def upsert_page(session: Session, page, matcher: CompanyMatcher, stats: dict) -> int:
    rows = []
    for i, entry in enumerate(page.entries):
        r = parse_entry(entry)
        if r is None:
            stats["skipped_entries"] += 1
            continue
        r["raw_xml"] = page.entry_xml[i] if page.entry_xml else None
        rows.append(r)
    if not rows:
        return 0
    existing = {t.natural_key: t for t in session.scalars(
        select(FpdsOtTransaction).where(FpdsOtTransaction.natural_key.in_([r["natural_key"] for r in rows])))}
    for r in rows:
        t = existing.get(r["natural_key"])
        if t is None:
            t = FpdsOtTransaction(**r)
            session.add(t)
            existing[r["natural_key"]] = t
            stats["new"] += 1
        else:
            for k, v in r.items():
                setattr(t, k, v)
            t.harvested_at = now()
            stats["updated"] += 1
        if t.company_id is None or (r.get("uei") and t.match_method != "uei" and r["uei"] in matcher.by_uei):
            t.company_id, t.match_method = matcher.match(r)
    session.flush()
    return len(rows)


def harvest_window(session: Session, client: PoliteClient, matcher: CompanyMatcher, start: date, end: date,
                   refresh: bool, stats: dict, max_pages: int | None) -> str:
    q = ot_query(start, end)
    w = session.scalar(select(FpdsHarvestWindow).where(FpdsHarvestWindow.query == q))
    if w is None:
        w = FpdsHarvestWindow(query=q, window_start=start, window_end=end, status="running", next_offset=0, entries=0)
        session.add(w)
    elif w.status == "complete" and not refresh:
        stats["windows_skipped"] += 1
        return "skipped"
    elif w.status == "complete":
        w.next_offset, w.entries = 0, 0
    w.status, w.error = "running", None
    session.commit()

    offset = w.next_offset or 0
    while True:
        if max_pages is not None and stats["pages"] >= max_pages:
            return "page_limit"
        page = parse_feed(client.get(feed_url(q, offset)).text)
        stats["pages"] += 1
        if offset == 0 and page.last_start is not None and page.last_start >= SPLIT_THRESHOLD_OFFSET \
                and (end - start).days > 7:
            # Too many pages for one query window: harvest it as weekly windows instead.
            w.status, w.error = "complete", f"split into weekly windows ({page.last_start // PAGE_SIZE + 1} pages)"
            session.commit()
            for s2, e2 in split_window(start, end):
                r = harvest_window(session, client, matcher, s2, e2, refresh, stats, max_pages)
                if r == "page_limit":
                    return r
            return "complete"
        n = upsert_page(session, page, matcher, stats)
        w.entries += n
        w.last_start_offset = page.last_start
        offset += PAGE_SIZE
        w.next_offset = offset
        session.commit()
        if not page.entries or page.last_start is None or offset > page.last_start:
            break
    w.status = "complete"
    session.commit()
    stats["windows_harvested"] += 1
    return "complete"


def harvest(session: Session, since: date = DEFAULT_SINCE, until: date | None = None, force: bool = False,
            refresh_days: int = REFRESH_DAYS, max_pages: int | None = None,
            client: PoliteClient | None = None) -> dict:
    until = until or date.today()
    own = client is None
    client = client or PoliteClient(get_settings())
    client.client.headers["Accept"] = "application/atom+xml, application/xml"
    try:
        with tracked_run(session, "fpds_ot") as (run, stats):
            stats.update(windows=0, windows_harvested=0, windows_skipped=0, window_errors=0, pages=0, new=0,
                         updated=0, skipped_entries=0, companies_created=0)
            matcher = CompanyMatcher(session)
            refresh_after = until - timedelta(days=refresh_days)
            windows = month_windows(since, until)
            stats["windows"] = len(windows)
            consecutive_network = 0
            for start, end in windows:
                key = f"fpds_ot:{start:%Y-%m}"
                try:
                    r = harvest_window(session, client, matcher, start, end, force or end >= refresh_after,
                                       stats, max_pages)
                    if r == "page_limit":
                        run.message = "stopped at --max-pages; rerun to continue"
                        break
                except AccessBlocked as e:
                    session.rollback()
                    record_error(session, key, "fpds_ot", e.error_type, str(e), e.status)
                    run.status, run.message = "blocked", str(e)
                    break
                except (FetchError, ParseError) as e:
                    session.rollback()
                    stats["window_errors"] += 1
                    consecutive_network = consecutive_network + 1 if getattr(e, "error_type", "") in (
                        "network", "timeout") else 0
                    w = session.scalar(select(FpdsHarvestWindow).where(FpdsHarvestWindow.query == ot_query(start, end)))
                    if w is not None:
                        w.status, w.error = "error", str(e)[:2000]
                    record_error(session, key, "fpds_ot", getattr(e, "error_type", "parse"), str(e),
                                 getattr(e, "status", None))
                    session.commit()
                    if consecutive_network >= MAX_CONSECUTIVE_NETWORK_ERRORS:
                        run.status = "failed"
                        run.message = (f"stopped after {consecutive_network} consecutive network errors "
                                       f"(is the machine offline?): {e}")
                        break
                else:
                    consecutive_network = 0
            stats["companies_created"] = matcher.created
            stats["requests"] = client.request_count
            if run.status == "running" and stats["window_errors"]:
                run.status = "partial"
        return stats
    finally:
        if own:
            client.close()


def relink(session: Session) -> dict:
    """Re-match rows without a company (e.g. after a manual company merge). No network."""
    with tracked_run(session, "fpds_ot_relink") as (run, stats):
        matcher = CompanyMatcher(session)
        stats.update(rows=0, linked=0)
        for t in session.scalars(select(FpdsOtTransaction).where(FpdsOtTransaction.company_id.is_(None))):
            stats["rows"] += 1
            cid, method = matcher.match({c: getattr(t, c) for c in (
                "uei", "vendor_name", "uei_legal_name", "vendor_city", "vendor_state", "vendor_country",
                "signed_date")})
            if cid:
                t.company_id, t.match_method = cid, method
                stats["linked"] += 1
        stats["companies_created"] = matcher.created
        session.commit()
    return stats

