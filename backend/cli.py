"""Command-line interface: independent, resumable pipeline stages.

    python -m backend.cli discover --start 250 --end 300
    python -m backend.cli fetch --resume
    python -m backend.cli segment --all
    python -m backend.cli extract --all
    python -m backend.cli normalize --all
    python -m backend.cli enrich --limit 100                  (USAspending/FPDS lookup by PIID)
    python -m backend.cli fpds-ot --since 2023-10-01          (DoD Other Transactions from FPDS)
    python -m backend.cli validate
    python -m backend.cli publish
    python -m backend.cli ingest --start 250 --end 300 --resume
    python -m backend.cli export --format csv
    python -m backend.cli import-html path/to/saved_pages/   (offline; no web requests)
    python -m backend.cli process-article --id 606695         (debug one article)
    python -m backend.cli status
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import func, select

from backend.config import PARSER_VERSION, get_settings
from backend.db import SessionLocal
from backend.models import ArchivePage, Article, AwardAction, CrawlError, PipelineRun


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)r}',
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _resolve_ids(session, args) -> list[int] | None:
    ids: list[int] = []
    if getattr(args, "id", None):
        for x in args.id:
            art = session.scalar(select(Article).where(Article.external_article_id == x)) or session.get(Article, x)
            if art:
                ids.append(art.id)
    if getattr(args, "url", None):
        from backend.parsers.archive import ARTICLE_PATH_RE
        for u in args.url:
            m = ARTICLE_PATH_RE.search(u)
            if m:
                art = session.scalar(select(Article).where(Article.external_article_id == int(m.group(1))))
                if art:
                    ids.append(art.id)
    return ids or None


def post_fetch_stages(session, article_ids=None, force=False) -> dict:
    from backend.services.extractor import extract
    from backend.services.normalizer import normalize
    from backend.services.publish import publish
    from backend.services.segmenter import segment
    from backend.validation.validate import validate
    out = {}
    out["segment"] = segment(session, force=force, article_ids=article_ids)
    out["extract"] = extract(session, force=force, article_ids=article_ids)
    out["normalize"] = normalize(session, force=force, article_ids=article_ids)
    out["validate"] = validate(session)
    out["publish"] = publish(session)
    return out


def status(session) -> dict:
    def count(model, *where):
        q = select(func.count()).select_from(model)
        for w in where:
            q = q.where(w)
        return session.scalar(q)
    pages = dict(session.execute(select(ArchivePage.crawl_status, func.count()).group_by(ArchivePage.crawl_status)).all())
    arts_c = dict(session.execute(select(Article.crawl_status, func.count()).group_by(Article.crawl_status)).all())
    arts_p = dict(session.execute(select(Article.parse_status, func.count()).group_by(Article.parse_status)).all())
    last = session.execute(select(PipelineRun.stage, PipelineRun.status, PipelineRun.finished_at, PipelineRun.message)
                           .order_by(PipelineRun.id.desc()).limit(8)).all()
    return {
        "parser_version": PARSER_VERSION,
        "archive_pages": pages, "articles_by_crawl_status": arts_c, "articles_by_parse_status": arts_p,
        "award_actions": count(AwardAction), "synthetic_articles": count(Article, Article.is_synthetic.is_(True)),
        "open_crawl_errors": count(CrawlError, CrawlError.resolved.is_(False)),
        "recent_runs": [dict(stage=s, status=st, finished=f, message=m) for s, st, f, m in last],
    }


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    p = argparse.ArgumentParser(prog="python -m backend.cli", description="Defense procurement ingestion pipeline")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="JOB A: crawl archive pages and record article URLs")
    d.add_argument("--start", type=int, default=s.archive_start_page)
    d.add_argument("--end", type=int, default=s.archive_end_page)
    d.add_argument("--no-resume", action="store_true", help="re-fetch pages already fetched")
    d.add_argument("--source", choices=["live", "wayback"], help="override SOURCE_MODE")

    f = sub.add_parser("fetch", help="JOB B: download and preserve article HTML")
    f.add_argument("--resume", action="store_true", default=True)
    f.add_argument("--limit", type=int)
    f.add_argument("--id", type=int, nargs="*")
    f.add_argument("--url", nargs="*")
    f.add_argument("--source", choices=["live", "wayback"], help="override SOURCE_MODE")

    for name, help_ in (("segment", "JOB C: segment stored HTML (offline)"),
                        ("extract", "JOB D: deterministic extraction"),
                        ("normalize", "JOB E: companies/agencies/contracts/classification")):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--all", action="store_true", default=True)
        sp.add_argument("--force", action="store_true", help="re-run even if current")
        sp.add_argument("--id", type=int, nargs="*")
        sp.add_argument("--url", nargs="*")

    en = sub.add_parser("enrich", help="JOB E2: look up contracts on USAspending.gov (FPDS) by PIID")
    en.add_argument("--limit", type=int, help="max contracts to look up this run")
    en.add_argument("--force", action="store_true", help="re-fetch even if recently looked up")
    en.add_argument("--piid", nargs="*", help="only these contract numbers (dashes optional)")

    ot = sub.add_parser("fpds-ot", help="JOB E3: harvest DoD Other Transaction agreements from FPDS (separate source)")
    ot.add_argument("--since", type=date.fromisoformat, help="first signature date (default 2023-10-01, FY2024)")
    ot.add_argument("--until", type=date.fromisoformat, help="last signature date (default today)")
    ot.add_argument("--force", action="store_true", help="re-read windows already complete")
    ot.add_argument("--refresh-days", type=int, default=120, help="always re-read windows ending within N days")
    ot.add_argument("--max-pages", type=int, help="stop after N feed pages (resume later)")
    ot.add_argument("--relink", action="store_true", help="only re-match companies for unlinked rows (no network)")

    sub.add_parser("validate", help="JOB F: data-quality checks and review queue")
    sub.add_parser("publish", help="JOB G: publish validated records")

    i = sub.add_parser("ingest", help="run A-G end to end")
    i.add_argument("--start", type=int, default=s.archive_start_page)
    i.add_argument("--end", type=int, default=s.archive_end_page)
    i.add_argument("--resume", action="store_true", default=True)
    i.add_argument("--limit", type=int, help="max articles to fetch")
    i.add_argument("--source", choices=["live", "wayback"], help="override SOURCE_MODE")

    e = sub.add_parser("export", help="export normalized data")
    e.add_argument("--format", choices=["csv", "json"], default="csv")
    e.add_argument("--out", type=Path)

    im = sub.add_parser("import-html", help="import locally saved article HTML files (no web requests)")
    im.add_argument("paths", nargs="+", type=Path)
    im.add_argument("--url", help="canonical URL when importing a single file lacking one")
    im.add_argument("--synthetic", action="store_true", help="mark as synthetic test fixtures")

    pa = sub.add_parser("process-article", help="reparse one article from stored HTML (debug)")
    pa.add_argument("--id", type=int, nargs="*")
    pa.add_argument("--url", nargs="*")
    pa.add_argument("--show", action="store_true", help="print extracted awards")

    bf = sub.add_parser("backfill", help="find announcements missing from date gaps via the Internet Archive index")
    bf.add_argument("--min-gap-days", type=int, default=5, help="report gaps longer than this many calendar days")
    bf.add_argument("--since", type=lambda v: __import__("datetime").date.fromisoformat(v), help="only gaps after YYYY-MM-DD")

    cc = sub.add_parser("capture-counts", help="diagnose a gap: archive capture counts per listing-URL variant")
    cc.add_argument("start", type=lambda v: __import__("datetime").date.fromisoformat(v))
    cc.add_argument("end", type=lambda v: __import__("datetime").date.fromisoformat(v))

    ai = sub.add_parser("audit-inventory", help="AUDIT: independent announcement inventory from weekly archived "
                                               "copies of the main listing (writes reports/audit only)")
    ai.add_argument("--start", type=lambda v: __import__("datetime").date.fromisoformat(v), default="2015-11-01")
    ai.add_argument("--end", type=lambda v: __import__("datetime").date.fromisoformat(v), default="2026-09-30")
    ar = sub.add_parser("audit-report", help="AUDIT: compare inventory with the database; coverage tables (read-only)")
    ar.add_argument("--start", type=lambda v: __import__("datetime").date.fromisoformat(v), default="2015-11-25")
    ar.add_argument("--end", type=lambda v: __import__("datetime").date.fromisoformat(v), default="2026-09-30")

    pd = sub.add_parser("patents-download", help="download the USPTO final PatentsView release (Zenodo, CC-BY-4.0)")
    pd.add_argument("--tables", nargs="*", help="table names (default: core set)")
    pd.add_argument("--optional", action="store_true", help="also citations and abstracts (~5 GB more)")
    pd.add_argument("--workers", type=int, default=1, help="parallel downloads (Zenodo throttles bursts; keep at 1)")

    pl = sub.add_parser("patents-load", help="load downloaded patent tables into the patents schema (offline)")
    pl.add_argument("--steps", nargs="*", choices=["gov", "titles", "documents", "cpc", "assignees", "raw_names", "gov_applicants"])
    pl.add_argument("--force", action="store_true", help="allow truncating steps when weekly USPTO data is loaded")
    sub.add_parser("patents-flags", help="match contractors and build defense flags/topics per patent document")
    pb = sub.add_parser("patents-bulk", help="download and load USPTO weekly XML (2025+; needs USPTO_API_KEY)")
    pb.add_argument("--kinds", nargs="*", default=["g", "p"], choices=["g", "p"])
    pb.add_argument("--start", type=lambda v: __import__("datetime").date.fromisoformat(v), default="2025-01-01")
    pb.add_argument("--end", type=lambda v: __import__("datetime").date.fromisoformat(v),
                    default=__import__("datetime").date.today().isoformat())
    pb.add_argument("--download-only", action="store_true")
    sub.add_parser("patents-mcf", help="reload CPC for all years from the latest USPTO Master Classification File")
    sub.add_parser("patents-code-statements", help="code every federal-interest statement with the agency rules")
    tb = sub.add_parser("tech-build", help="technology lens over patents and contracts (config/tech_areas.yaml)")
    tb.add_argument("--steps", nargs="*", choices=["cpc", "abstracts", "patents", "baseline", "contracts", "terms", "themes", "links", "missions"])
    nf = sub.add_parser("neo-fetch", help="USAspending DoD obligations/awards for the neo-prime cohort and benchmark primes")
    nf.add_argument("--only", nargs="*", help="entity keys from config/neo_primes.yaml")
    ib = sub.add_parser("ib-procurement", help="RESEARCH: DoD obligations by recipient per fiscal year and PSC scope (USAspending)")
    ib.add_argument("--first", type=int, default=2016)
    ib.add_argument("--scopes", nargs="*", choices=["all", "rd", "product", "service"])
    ipa = sub.add_parser("ib-pilot", help="RESEARCH: pilot market awards, subawards and relationship edges")
    ipa.add_argument("--market", default="directed_energy")
    ipa.add_argument("--steps", nargs="*", default=["awards", "edges", "subawards", "citations"],
                     choices=["awards", "edges", "subawards", "citations"])
    sub.add_parser("ib-citations-load", help="RESEARCH: load PatentsView citations of defense-relevant grants (offline)")
    sub.add_parser("ib-portfolio", help="RESEARCH: patent portfolios of covered companies (neo-primes vs traditional primes) -> CSV")
    sub.add_parser("ib-report", help="RESEARCH: recompute the research answer snapshot served by /api/research/report")
    sub.add_parser("ib-pricing", help="RESEARCH: DoD obligations by contract pricing type (USAspending) -> storage/research/pricing.json")
    ob = sub.add_parser("ontology-build", help="PLATFORM: entity/relationship graph served by /api/ontology (no database needed)")
    ob.add_argument("--snapshot", help="static API export to enrich from (storage/static_snapshot/data)")

    sub.add_parser("audit-gaps", help="report article-ID and date gaps (no requests)")
    sub.add_parser("status", help="ingestion status summary")
    sub.add_parser("sync-reference", help="load agencies/categories/tags from config")
    sub.add_parser("purge-synthetic", help="delete synthetic fixture articles and derived records")

    args = p.parse_args(argv)
    _setup_logging(args.verbose)
    if args.cmd == "ib-pricing":                     # USAspending only; works without PostgreSQL
        from backend.industrial_base.pricing import fetch as fetch_pricing, fetch_counts
        _print({"dollars": fetch_pricing(), "deals": fetch_counts()})
        return 0
    if args.cmd == "ontology-build":                 # reads files only; works without PostgreSQL
        from backend.ontology.build import run as build_ontology
        _print(build_ontology(args.snapshot))
        return 0
    session = SessionLocal()
    try:
        if args.cmd == "discover":
            from backend.crawler.discovery import discover
            _print(discover(session, args.start, args.end, resume=not args.no_resume, source=args.source))
        elif args.cmd == "fetch":
            from backend.crawler.fetch import fetch
            _print(fetch(session, resume=True, limit=args.limit, article_ids=_resolve_ids(session, args), source=args.source))
        elif args.cmd == "segment":
            from backend.services.segmenter import segment
            _print(segment(session, force=args.force, article_ids=_resolve_ids(session, args)))
        elif args.cmd == "extract":
            from backend.services.extractor import extract
            _print(extract(session, force=args.force, article_ids=_resolve_ids(session, args)))
        elif args.cmd == "normalize":
            from backend.services.normalizer import normalize
            _print(normalize(session, force=args.force, article_ids=_resolve_ids(session, args)))
        elif args.cmd == "enrich":
            from backend.services.enricher import enrich
            _print(enrich(session, force=args.force, limit=args.limit, piids=args.piid))
        elif args.cmd == "fpds-ot":
            from backend.services import fpds_ot
            if args.relink:
                _print(fpds_ot.relink(session))
            else:
                _print(fpds_ot.harvest(session, since=args.since or fpds_ot.DEFAULT_SINCE, until=args.until,
                                       force=args.force, refresh_days=args.refresh_days, max_pages=args.max_pages))
        elif args.cmd == "validate":
            from backend.validation.validate import validate
            _print(validate(session))
        elif args.cmd == "publish":
            from backend.services.publish import publish
            _print(publish(session))
        elif args.cmd == "ingest":
            from backend.crawler.discovery import discover
            from backend.crawler.fetch import fetch
            out = {"discover": discover(session, args.start, args.end, resume=args.resume, source=args.source)}
            out["fetch"] = fetch(session, resume=True, limit=args.limit, source=args.source)
            out.update(post_fetch_stages(session))
            out["status"] = status(session)
            _print(out)
        elif args.cmd == "export":
            from backend.services.export import export
            _print([str(x) for x in export(session, args.format, args.out)])
        elif args.cmd == "import-html":
            from backend.crawler.fetch import import_html_file
            files: list[Path] = []
            for path in args.paths:
                files.extend(sorted(path.glob("*.htm*")) if path.is_dir() else [path])
            ids = []
            for fp in files:
                art = import_html_file(session, fp, "synthetic_fixture" if args.synthetic else "imported_file",
                                       args.url if len(files) == 1 else None)
                session.commit()
                ids.append(art.id)
                print(f"imported {fp} -> article {art.id} ({art.external_article_id}) {art.parse_status}")
            _print(post_fetch_stages(session, ids, force=True))
        elif args.cmd == "process-article":
            ids = _resolve_ids(session, args)
            if not ids:
                print("article not found", file=sys.stderr)
                return 1
            _print(post_fetch_stages(session, ids, force=True))
            if args.show:
                for a in session.scalars(select(AwardAction).where(AwardAction.article_id.in_(ids))
                                         .order_by(AwardAction.article_id, AwardAction.action_order)):
                    _print({"order": a.action_order, "action": a.action_type, "value": a.announced_value,
                            "value_type": a.value_type, "companies": [c.published_name for c in a.companies],
                            "contracts": [i.identifier for i in a.identifiers], "program": a.program_name,
                            "review": a.review_status})
        elif args.cmd == "backfill":
            from backend.crawler.backfill import backfill
            _print(backfill(session, args.min_gap_days, args.since))
            print("Next: run `python -m backend.cli fetch --source wayback`, then segment/extract/normalize/validate/publish "
                  "(or `ingest --start 1 --end 250 --source wayback --resume`).")
        elif args.cmd == "capture-counts":
            from backend.crawler.backfill import capture_counts
            for variant, n, first, last in capture_counts(args.start, args.end):
                print(f"{n:>5} captures  {first or '-':>8} .. {last or '-':<8}  {variant}")
        elif args.cmd == "audit-inventory":
            from backend.audit.inventory import build_inventory
            d = args.start if not isinstance(args.start, str) else __import__("datetime").date.fromisoformat(args.start)
            e = args.end if not isinstance(args.end, str) else __import__("datetime").date.fromisoformat(args.end)
            _print(build_inventory(d, e, Path("reports/audit")))
            print("Next: python -m backend.cli audit-report")
        elif args.cmd == "audit-report":
            from backend.audit.inventory_report import report
            d = args.start if not isinstance(args.start, str) else __import__("datetime").date.fromisoformat(args.start)
            e = args.end if not isinstance(args.end, str) else __import__("datetime").date.fromisoformat(args.end)
            _print(report(session, d, e, Path("reports/audit")))
            print("Wrote reports/audit/coverage_by_year.csv, coverage_by_month.csv, missing_announcements.csv, "
                  "announcement_inventory.csv, business_days_without_announcement.csv")
        elif args.cmd == "patents-load":
            from backend.patents.load import load
            _print(load(args.steps, args.force))
        elif args.cmd == "patents-flags":
            from backend.patents.flags import build_flags
            _print(build_flags(session))
        elif args.cmd == "patents-bulk":
            from backend.patents.uspto_bulk import run
            _print(run(args.kinds, args.start, args.end, args.download_only))
        elif args.cmd == "patents-mcf":
            from backend.patents.uspto_bulk import load_mcf
            _print(load_mcf())
        elif args.cmd == "patents-code-statements":
            from backend.patents.uspto_bulk import code_statements
            _print({"coded_rows": code_statements()})
        elif args.cmd == "tech-build":
            from backend.tech.build import build
            _print(build(args.steps))
        elif args.cmd == "neo-fetch":
            from backend.neo.fetch import fetch
            _print(fetch(args.only))
        elif args.cmd == "ib-procurement":
            from backend.industrial_base.procurement import fetch as ib_fetch
            _print(ib_fetch(first=args.first, scopes=args.scopes))
        elif args.cmd == "ib-portfolio":
            from backend.industrial_base.portfolio import portfolio, write_csv
            from backend.industrial_base.report import SNAPSHOT
            pf = portfolio(session)
            _print({"csv": write_csv(pf, SNAPSHOT.parent / "portfolio_companies.csv"),
                    "cohorts": {k: {x: v[x] for x in ("companies", "companies_patenting", "inventions", "growth_pct",
                                                      "defense_core_share", "defense_inventions_per_billion")}
                                for k, v in pf["cohorts"].items()}})
        elif args.cmd == "ib-report":
            from backend.industrial_base.report import save as save_report
            _print(save_report(session))
        elif args.cmd == "ib-citations-load":
            from backend.industrial_base.citations import load as load_citations
            _print(load_citations())
        elif args.cmd == "ib-pilot":
            from backend.industrial_base import pilot as ibp, relationships as ibr
            out = {}
            if "awards" in args.steps:
                out["awards"] = ibp.fetch_awards(args.market)
            if "edges" in args.steps:
                out["edges"] = ibr.build(args.market)
            if "subawards" in args.steps:
                out["subawards"] = ibr.fetch_subawards(args.market)
            if "citations" in args.steps:
                out["citations"] = ibr.add_citation_edges(args.market)
            _print(out)
        elif args.cmd == "patents-download":
            from backend.patents.download import download
            _print(download(args.tables, args.optional, args.workers))
        elif args.cmd == "audit-gaps":
            from backend.crawler.discovery import audit_gaps
            _print(audit_gaps(session))
        elif args.cmd == "status":
            _print(status(session))
        elif args.cmd == "sync-reference":
            from backend.services.reference import sync_reference
            _print(sync_reference(session))
            session.commit()
        elif args.cmd == "purge-synthetic":
            from sqlalchemy import delete
            n = session.execute(delete(Article).where(Article.is_synthetic.is_(True))).rowcount
            session.commit()
            print(f"deleted {n} synthetic articles (derived records cascade)")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
