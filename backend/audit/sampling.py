"""Phase 3 audit: full-month and stratified validation of extraction against source text.

Reproducible (fixed seed). Uses backend.audit.independent for the source-side count, which shares
no code with the production parser. Field checks compare each database record with the source
entry text it claims to come from.
"""
from __future__ import annotations

import collections
import csv
import random
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.audit.independent import ANCHOR_RE, body_text, enumerate_entries, key, norm, reconcile
from backend.config import PROJECT_ROOT

SEED = 20261119
HEADING_RE = re.compile(r"^[A-Z][A-Z .,'&\-/()]{2,80}$")


def independent_headings(html: str) -> tuple[str, list[tuple[int, str]]]:
    """Flat source text (normalized non-empty lines joined by single spaces) and (offset, heading)
    pairs computed on that same text, so offsets are directly comparable with str.find on it."""
    parts, heads, pos = [], [], 0
    for line in body_text(html).split("\n"):
        l = norm(line)
        if not l:
            continue
        if HEADING_RE.match(l) and "$" not in l and not ANCHOR_RE.search(l) and l != "CONTRACTS":
            heads.append((pos, l.strip("* ")))
        parts.append(l)
        pos += len(l) + 1
    return " ".join(parts), heads


@dataclass
class FieldResult:
    record_id: int
    company_ok: bool
    amount_ok: bool
    agency_ok: bool | None
    detail: str


def field_checks(html: str, records: list[dict]) -> list[FieldResult]:
    flat, heads = independent_headings(html)
    src = flat
    src_key = key(src)
    out = []
    for r in records:
        t = norm(r["raw_text"])
        comp_ok = all(key(c) in src_key for c in r["companies"]) if r["companies"] else r["action_type"] == "correction"
        amt_ok = True if r["announced_value_text"] is None else (r["announced_value_text"] in src)
        agency_ok = None
        prior: list[str] = []
        anchor = t[:80]
        p = flat.find(anchor)
        if p >= 0 and heads:
            prior = [h for off, h in heads if off <= p]
            if prior:
                agency_ok = (prior[-1].upper() == (r["heading"] or "").upper())
        detail = "" if comp_ok and amt_ok and agency_ok is not False else \
            f"companies={r['companies']} amount={r['announced_value_text']} heading={r['heading']} expected={prior[-1] if p >= 0 and heads and prior else None}"
        out.append(FieldResult(r["id"], comp_ok, amt_ok, agency_ok, detail))
    return out


def load(session: Session):
    arts = session.execute(text("""
        select a.id, a.external_article_id, a.announcement_date, a.canonical_url, a.raw_html_path,
               (select count(*) from award_actions w where w.article_id=a.id) n,
               (select count(*) from award_actions w where w.article_id=a.id and w.company_count > 1) multi,
               (select count(*) from award_actions w where w.article_id=a.id and w.action_type in ('modification','option_exercise')) mods,
               (select count(*) from award_actions w where w.article_id=a.id and w.action_type='correction') corr,
               (select count(*) from award_actions w where w.article_id=a.id and
                   (select count(*) from award_amounts m where m.award_action_id=w.id) > 2) multi_amount
        from articles a where a.crawl_status='fetched' and a.raw_html_path is not null
          and exists (select 1 from award_actions w where w.article_id = a.id)""")).mappings().all()
    return list(arts)


def select_sample(arts: list[dict]) -> dict[str, list[dict]]:
    rnd = random.Random(SEED)
    by_month: dict[str, list[dict]] = collections.defaultdict(list)
    for a in arts:
        if a["announcement_date"]:
            by_month[a["announcement_date"].strftime("%Y-%m")].append(a)
    strata: dict[str, list[dict]] = collections.defaultdict(list)
    strata["full_month_2016-03"] = sorted(by_month.get("2016-03", []), key=lambda a: a["announcement_date"])
    strata["full_month_2025-08"] = sorted(by_month.get("2025-08", []), key=lambda a: a["announcement_date"])
    for m in sorted(by_month):
        strata["random_2_per_month"].extend(rnd.sample(by_month[m], min(2, len(by_month[m]))))
    ranked = sorted(arts, key=lambda a: a["n"])
    strata["most_contracts"] = ranked[-8:]
    strata["fewest_contracts"] = [a for a in ranked if a["n"] > 0][:8]
    for name, col in (("multi_contractor", "multi"), ("mods_options", "mods"), ("corrections", "corr"),
                      ("multiple_amounts", "multi_amount")):
        pool = [a for a in arts if a[col] > 0]
        strata[name] = rnd.sample(pool, min(10, len(pool)))
    old = [a for a in arts if a["announcement_date"] and a["announcement_date"].year <= 2017]
    new = [a for a in arts if a["announcement_date"] and a["announcement_date"].year >= 2025]
    strata["older_format_2015_2017"] = rnd.sample(old, min(10, len(old)))
    strata["newer_format_2025_2026"] = rnd.sample(new, min(10, len(new)))
    return strata


def run(session: Session, out_dir: Path) -> dict:
    arts = load(session)
    strata = select_sample(arts)
    recs = collections.defaultdict(list)
    for r in session.execute(text("""
        select a.article_id, a.id, a.raw_text, a.action_type, a.announced_value_text, a.original_agency_heading heading,
               coalesce((select array_agg(published_name order by company_order) from award_companies c where c.award_action_id=a.id), '{}') companies
        from award_actions a""")).mappings():
        recs[r["article_id"]].append(dict(r))
    summary = {}
    rows = []
    seen_fields: dict[int, FieldResult] = {}
    for stratum, items in strata.items():
        s = collections.Counter()
        for a in items:
            html = (PROJECT_ROOT / a["raw_html_path"]).read_text(encoding="utf-8", errors="replace")
            rr = recs[a["id"]]
            c = reconcile(a["id"], a["external_article_id"], str(a["announcement_date"]), a["canonical_url"], html,
                          [(r["id"], r["raw_text"]) for r in rr])
            fr = field_checks(html, rr)
            for f in fr:
                seen_fields[f.record_id] = f
            s["announcements"] += 1
            s["source_entries"] += c.source_entries
            s["db_records"] += c.db_records
            s["matched"] += c.matched
            s["missing"] += len(c.missing)
            s["merged"] += len(c.merged)
            s["exact_count_match"] += int(c.source_entries == c.db_records - sum(1 for r in rr if r["action_type"] == "correction" and not ANCHOR_RE.search(norm(r["raw_text"]))))
            s["company_errors"] += sum(not f.company_ok for f in fr)
            s["amount_errors"] += sum(not f.amount_ok for f in fr)
            s["agency_errors"] += sum(f.agency_ok is False for f in fr)
            s["agency_checked"] += sum(f.agency_ok is not None for f in fr)
            rows.append([stratum, a["announcement_date"], a["external_article_id"], a["canonical_url"], c.source_entries,
                         c.db_records, c.matched, len(c.missing), len(c.merged), sum(not f.company_ok for f in fr),
                         sum(not f.amount_ok for f in fr), sum(f.agency_ok is False for f in fr),
                         " | ".join(e.anchor_sentence[:160] for e in c.missing)])
        s["recall"] = round(s["matched"] / s["source_entries"], 4) if s["source_entries"] else None
        summary[stratum] = dict(s)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "sample_validation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["stratum", "date", "external_id", "url", "source_entries", "db_records", "matched", "missing",
                    "merged_records", "company_errors", "amount_errors", "agency_errors", "missing_anchor_sentences"])
        w.writerows(rows)
    return summary
