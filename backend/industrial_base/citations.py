"""Patent citations as a knowledge-transfer SIGNAL (never proof of technology transfer).

Loads PatentsView g_us_patent_citation (granted patents citing earlier granted patents, through 2024) keeping only
citations OF defense-relevant granted patents (patents.doc_flags, kind 'g'), with the citation category
(cited by applicant / examiner / other) so applicant and examiner citations can be separated.

A citation documents a reference in the patent literature. It does not show that the cited invention was licensed,
incorporated into a product, or delivered under a DoD contract.
"""
from __future__ import annotations

import csv
import io
import logging
import zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.db import get_engine
from backend.industrial_base.cohorts import classify

log = logging.getLogger("industrial_base.citations")
RAW = Path(__file__).resolve().parents[2] / "storage" / "patents" / "raw" / "g_us_patent_citation.tsv.zip"


def load(path: Path = RAW, batch: int = 200_000) -> dict:
    eng = get_engine()
    with eng.connect() as conn:
        cited_set = set(conn.execute(text("SELECT doc_id FROM patents.doc_flags WHERE kind = 'g'")).scalars())
    log.info("citations: %d defense-relevant grants as cited targets", len(cited_set))
    stats = Counter()
    raw = eng.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("TRUNCATE research.citations")
        buf: list[str] = []

        def flush():
            if not buf:
                return
            with cur.copy("COPY research.citations (citing_patent, cited_patent, category, citation_date) FROM STDIN") as cp:
                cp.write("".join(buf))
            buf.clear()

        seen: set[str] = set()
        current = None
        with zipfile.ZipFile(path) as z:
            member = next(n for n in z.namelist() if n.endswith(".tsv"))
            with z.open(member) as fh:
                # PatentsView quotes every header and text value ("patent_id"\t"citation_patent_id" ...)
                rdr = csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", newline=""), delimiter="\t")
                for r in rdr:
                    stats["rows"] += 1
                    cited = (r.get("citation_patent_id") or "").strip().lstrip("0")
                    if cited not in cited_set:
                        continue
                    citing = (r.get("patent_id") or "").strip()
                    if citing != current:                  # the file is ordered by citing patent
                        current, seen = citing, set()
                    if cited in seen:
                        continue
                    seen.add(cited)
                    cat = (r.get("citation_category") or "").strip().replace("\t", " ") or "unknown"
                    d = (r.get("citation_date") or "").strip()
                    d = d if len(d) == 10 and d[4] == "-" and not d.endswith("-00") else "\\N"
                    buf.append(f"{citing}\t{cited}\t{cat}\t{d}\n")
                    stats["kept"] += 1
                    if len(buf) >= batch:
                        flush()
                        raw.commit()
                        log.info("citations: %d rows read, %d kept", stats["rows"], stats["kept"])
        flush()
        raw.commit()
    finally:
        raw.close()
    return dict(stats)


def flow_trend(session: Session, first: int = 2012, last: int = 2024) -> dict:
    """By citing year: citations received by defense-core patents owned by smaller organizations (cohort 'other' or
    neo-prime), excluding self-citations, and the share coming from traditional primes' patents, separately for
    applicant- and examiner-added citations. Normalized per cited patent so a growing stock of patents does not
    read as more transfer. A knowledge-flow signal, not evidence of technology transfer."""
    # NB: PatentsView citation_date is the CITED patent's date; the citing year is the citing patent's grant date.
    rows = session.execute(text("""
        SELECT c.cited_patent, extract(year FROM dg.issue_date)::int AS y, c.category, fc.first_assignee_name AS cited_owner,
               fc.filing_year, a.org AS citing_owner
        FROM research.citations c
        JOIN patents.doc_flags fc ON fc.kind = 'g' AND fc.doc_id = c.cited_patent
        JOIN patents.documents dg ON dg.kind = 'g' AND dg.doc_id = c.citing_patent
        LEFT JOIN LATERAL (SELECT coalesce(x.raw_organization, x.organization) AS org FROM patents.assignees x
                           WHERE x.kind = 'g' AND x.doc_id = c.citing_patent ORDER BY x.seq LIMIT 1) a ON true
        WHERE (fc.dod_funded OR fc.dod_owned OR fc.defense_cpc_core)
          AND dg.issue_date >= make_date(:a, 1, 1) AND dg.issue_date < make_date(:b + 1, 1, 1)"""), {"a": first, "b": last}).all()
    by_year: dict[int, Counter] = defaultdict(Counter)
    cited_per_year: dict[int, set] = defaultdict(set)
    for cited, y, cat, cowner, fy, gowner in rows:
        if not cowner or not gowner:
            continue
        a = classify(cowner, on=date(fy or 2010, 7, 1))
        if a.cohort not in ("other", "neo_prime"):
            continue
        b = classify(gowner, on=date(y, 7, 1))
        if a.group == b.group:
            continue
        kind = "examiner" if "examiner" in (cat or "") else "applicant" if "applicant" in (cat or "") else "other"
        by_year[y]["all"] += 1
        by_year[y][f"all_{kind}"] += 1
        cited_per_year[y].add(cited)
        if b.cohort == "traditional":
            by_year[y]["primes"] += 1
            by_year[y][f"primes_{kind}"] += 1
    out = []
    for y in range(first, last + 1):
        c = by_year.get(y, Counter())
        out.append({"year": y, "citations": c["all"], "cited_patents": len(cited_per_year.get(y, ())),
                    "prime_share": round(100 * c["primes"] / c["all"], 1) if c["all"] else None,
                    "prime_share_applicant": round(100 * c["primes_applicant"] / c["all_applicant"], 1) if c["all_applicant"] else None,
                    "prime_share_examiner": round(100 * c["primes_examiner"] / c["all_examiner"], 1) if c["all_examiner"] else None,
                    "prime_citations_per_cited_patent": round(c["primes"] / len(cited_per_year[y]), 3) if cited_per_year.get(y) else None})
    return {"years": out, "note": "citations to smaller organizations' defense-core patents by other organizations; "
                                   "a knowledge-flow signal, not evidence of licensing or use"}


def cross_cohort(session: Session, cited_docs: set[str] | None = None, min_year: int = 2010) -> dict:
    """Who cites whom, by cohort of the cited and citing owner (first-listed assignee as printed on each patent).

    Normalized by opportunity: citations per cited patent, and the share of each cited cohort's citations that come
    from traditional primes. Applicant and examiner citations are counted separately. Self-citations (same group)
    are excluded."""
    where = "AND c.cited_patent = ANY(:docs)" if cited_docs is not None else ""
    rows = session.execute(text(f"""
        SELECT c.cited_patent, c.citing_patent, c.category, fc.filing_year AS cited_year, fc.first_assignee_name AS cited_owner,
               (SELECT coalesce(a.raw_organization, a.organization) FROM patents.assignees a
                 WHERE a.kind = 'g' AND a.doc_id = c.citing_patent ORDER BY a.seq LIMIT 1) AS citing_owner,
               extract(year FROM c.citation_date)::int AS citing_year
        FROM research.citations c JOIN patents.doc_flags fc ON fc.kind = 'g' AND fc.doc_id = c.cited_patent
        WHERE fc.filing_year >= :y {where}"""), {"y": min_year, **({"docs": list(cited_docs)} if cited_docs is not None else {})}).all()
    pairs = Counter()
    by_cat = defaultdict(Counter)
    for cited, citing, cat, cyear, cowner, gowner, gyear in rows:
        if not cowner or not gowner:
            continue
        a = classify(cowner, on=date(cyear or 2015, 7, 1))
        b = classify(gowner, on=date(gyear, 7, 1) if gyear else None)
        if a.group == b.group:
            continue
        pairs[(a.cohort, b.cohort)] += 1
        by_cat[(a.cohort, b.cohort)]["examiner" if "examiner" in (cat or "") else "applicant" if "applicant" in (cat or "") else "other"] += 1
    return {"pairs": {f"{k[0]}->{k[1]}": v for k, v in pairs.items()},
            "by_category": {f"{k[0]}->{k[1]}": dict(v) for k, v in by_cat.items()}}
