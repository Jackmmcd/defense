"""Load the PatentsView final-release tables (storage/patents/raw/*.tsv.zip) into the `patents` schema.

Streams each zip member directly into PostgreSQL with COPY (no unzip to disk). Each table is
truncated and reloaded, so the load is idempotent. Classification rows are kept in full only for
documents that carry at least one defense/topic CPC prefix; every document's primary CPC is kept
for denominators.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import sys
import zipfile
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

import yaml
from sqlalchemy import text

from backend.config import CONFIG_DIR, PROJECT_ROOT
from backend.db import get_engine

log = logging.getLogger("patents.load")
RAW = PROJECT_ROOT / "storage" / "patents" / "raw"
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


@lru_cache
def config() -> dict:
    return yaml.safe_load((CONFIG_DIR / "defense_patents.yaml").read_text(encoding="utf-8"))


def cpc_prefixes() -> tuple[str, ...]:
    c = config()
    p = set(c["defense_cpc_core"]) | set(c["defense_cpc_dual"])
    for t in c["topics"].values():
        p |= set(t.get("cpc", []))
    return tuple(sorted(p))


def clean_date(v: str | None) -> str | None:
    if not v:
        return None
    m = _DATE.match(v.strip())
    if not m:
        return None
    y, mo, d = (int(x) for x in m.groups())
    try:
        date(y, mo, d)
    except ValueError:
        return None
    return v if 1790 <= y <= 2035 else None   # e.g. "1074-08-14" in g_application -> NULL


def norm_contract(v: str | None) -> str | None:
    if not v:
        return None
    n = re.sub(r"[^A-Z0-9]", "", v.upper())
    return n or None


def rows(table: str) -> Iterator[dict]:
    path = RAW / f"{table}.tsv.zip"
    if not path.exists():
        log.warning("%s not downloaded yet - skipped (re-run patents-load after the download finishes)", path.name)
        return
    with zipfile.ZipFile(path) as z:
        name = z.namelist()[0]
        with z.open(name) as fh:
            reader = csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace", newline=""),
                                    delimiter="\t", quotechar='"')
            yield from reader


def nz(v):
    return v if v not in ("", None) else None


def copy_rows(conn, table: str, columns: list[str], data: Iterable[tuple]) -> int:
    n = 0
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as cp:
            for r in data:
                cp.write_row(r)
                n += 1
                if n % 1_000_000 == 0:
                    log.info("%s: %d rows", table, n)
    return n


# ----------------------------------------------------------------------- per-table loaders
def _documents(kind: str):
    """Filing dates for grants come from g_application, joined in SQL (see _apply_grant_filing_dates)."""
    if kind == "g":
        for r in rows("g_patent"):
            yield ("g", r["patent_id"], None, nz(r["patent_type"]), None, clean_date(r["patent_date"]),
                   nz(r["patent_title"]), int(r["num_claims"]) if r["num_claims"].isdigit() else None,
                   r.get("withdrawn") == "1")
    else:
        for r in rows("pg_published_application"):
            yield ("p", r["pgpub_id"], nz(r["application_id"]), nz(r["patent_type"]), clean_date(r["filing_date"]),
                   clean_date(r["published_date"]), nz(r["application_title"]), None, None)


def _applications():
    for r in rows("g_application"):
        yield (r["patent_id"], nz(r["application_id"]), clean_date(r["filing_date"]))


def _apply_grant_filing_dates(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("CREATE UNLOGGED TABLE IF NOT EXISTS patents.g_application_stage "
                    "(patent_id text, application_id text, filing_date date)")
        cur.execute("TRUNCATE patents.g_application_stage")
    n = copy_rows(conn, "patents.g_application_stage", ["patent_id", "application_id", "filing_date"], _applications())
    with conn.cursor() as cur:
        cur.execute("""UPDATE patents.documents d SET application_id = s.application_id, filing_date = s.filing_date
                       FROM (SELECT DISTINCT ON (patent_id) * FROM patents.g_application_stage ORDER BY patent_id) s
                       WHERE d.kind = 'g' AND d.doc_id = s.patent_id""")
        cur.execute("DROP TABLE patents.g_application_stage")
    return n


def _stage(conn, name: str, cols: str, kind: str, data) -> int:
    """Copy raw rows into an UNLOGGED staging table; source files are not reliably ordered by document."""
    with conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS patents.{name}")
        cur.execute(f"CREATE UNLOGGED TABLE patents.{name} ({cols})")
        cur.execute("SET work_mem = '512MB'")
    names = [c.split()[0] for c in cols.split(",")]
    return copy_rows(conn, f"patents.{name}", [n.strip() for n in names], data)


def _cpc_raw(kind: str):
    table = "g_cpc_current" if kind == "g" else "pg_cpc_current"
    idcol = "patent_id" if kind == "g" else "pgpub_id"
    for r in rows(table):
        yield (r[idcol], int(r["cpc_sequence"] or 0), nz(r["cpc_section"]), nz(r["cpc_class"]), nz(r["cpc_subclass"]),
               nz(r["cpc_group"]), nz(r["cpc_type"]))


def _load_cpc(conn) -> int:
    """cpc_first: lowest-sequence CPC per document. cpc: all CPCs, only for documents with a defense/topic prefix."""
    # '%%' because the statement also carries a psycopg %s parameter
    pref = " or ".join("grp like '" + x.replace("'", "''") + "%%'" for x in cpc_prefixes()) or "false"
    with conn.cursor() as cur:
        cur.execute("TRUNCATE patents.cpc_first, patents.cpc")
    total = 0
    for kind in ("g", "p"):
        n = _stage(conn, "cpc_stage", "doc_id text, seq int, sec text, cls text, sub text, grp text, typ text", kind, _cpc_raw(kind))
        log.info("staged %d %s CPC rows", n, kind)
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO patents.cpc_first (kind, doc_id, section, cpc_class, subclass, cpc_group)
                           SELECT DISTINCT ON (doc_id) %s, doc_id, sec, cls, sub, grp FROM patents.cpc_stage
                           ORDER BY doc_id, seq""", (kind,))
            total += cur.rowcount
            cur.execute(f"""INSERT INTO patents.cpc (kind, doc_id, seq, section, cpc_class, subclass, cpc_group, cpc_type)
                            SELECT DISTINCT ON (s.doc_id, s.seq) %s, s.doc_id, s.seq, s.sec, s.cls, s.sub, s.grp, s.typ
                            FROM patents.cpc_stage s
                            WHERE s.doc_id IN (SELECT doc_id FROM patents.cpc_stage WHERE {pref})
                            ORDER BY s.doc_id, s.seq""", (kind,))
            total += cur.rowcount
            cur.execute("DROP TABLE patents.cpc_stage")
        conn.commit()
    return total


def _assignees_raw(kind: str):
    table = "g_assignee_disambiguated" if kind == "g" else "pg_assignee_disambiguated"
    idcol = "patent_id" if kind == "g" else "pgpub_id"
    for r in rows(table):
        t = r["assignee_type"]
        yield (r[idcol], int(r["assignee_sequence"] or 0), nz(r["assignee_id"]),
               nz(r["disambig_assignee_organization"]), nz(r["disambig_assignee_individual_name_first"]),
               nz(r["disambig_assignee_individual_name_last"]), int(float(t)) if t not in ("", None) else None)


def _load_assignees(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE patents.assignees")
    total = 0
    for kind in ("g", "p"):
        _stage(conn, "assignee_stage", "doc_id text, seq int, aid text, org text, fn text, ln text, typ int", kind,
               _assignees_raw(kind))
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO patents.assignees (kind, doc_id, seq, assignee_id, organization, individual_first,
                                                          individual_last, assignee_type)
                           SELECT DISTINCT ON (doc_id, seq) %s, doc_id, seq, aid, org, fn, ln, typ
                           FROM patents.assignee_stage ORDER BY doc_id, seq""", (kind,))
            total += cur.rowcount
            cur.execute("DROP TABLE patents.assignee_stage")
        conn.commit()
    return total


def _gov(kind: str, part: str):
    pre = "g_" if kind == "g" else "pg_"
    idcol = "patent_id" if kind == "g" else "pgpub_id"
    if part == "statement":
        seen = set()
        for r in rows(pre + "gov_interest"):
            if r[idcol] in seen:
                continue
            seen.add(r[idcol])
            yield (kind, r[idcol], nz(r["gi_statement"]))
    elif part == "org":
        for r in rows(pre + "gov_interest_org"):
            oid = r["gi_organization_id"]
            yield (kind, r[idcol], int(oid) if oid.isdigit() else None, nz(r["fedagency_name"]), nz(r["level_one"]),
                   nz(r["level_two"]), nz(r["level_three"]))
    else:
        for r in rows(pre + "gov_interest_contracts"):
            c = nz(r["contract_award_number"])
            yield (kind, r[idcol], c, norm_contract(c))


def _cpc_titles():
    seen = set()
    for r in rows("pg_cpc_title"):
        for level, code, title in (("class", r["cpc_class"], r["cpc_class_title"]),
                                   ("subclass", r["cpc_subclass"], r["cpc_subclass_title"]),
                                   ("group", r["cpc_group"], r["cpc_group_title"])):
            if code and (level, code) not in seen:
                seen.add((level, code))
                yield (level, code, (title or "").strip() or None)


STEPS = {
    "gov": [
        ("patents.gov_interest", ["kind", "doc_id", "statement"], lambda: [*_gov("g", "statement"), *_gov("p", "statement")]),
        ("patents.gov_interest_org", ["kind", "doc_id", "organization_id", "agency", "level_one", "level_two", "level_three"],
         lambda: [*_gov("g", "org"), *_gov("p", "org")]),
        ("patents.gov_interest_contracts", ["kind", "doc_id", "contract_number", "normalized"],
         lambda: [*_gov("g", "contracts"), *_gov("p", "contracts")]),
    ],
    "titles": [("patents.cpc_titles", ["level", "code", "title"], _cpc_titles)],
    "documents": [("patents.documents", ["kind", "doc_id", "application_id", "patent_type", "filing_date", "issue_date",
                                         "title", "num_claims", "withdrawn"],
                   lambda: (x for k in ("g", "p") for x in _documents(k)))],
    "cpc": [("patents.cpc_first+cpc", None, _load_cpc)],
    "assignees": [("patents.assignees", None, _load_assignees)],
}


TRUNCATING_STEPS = {"gov", "documents", "cpc", "assignees"}


def load(steps: list[str] | None = None, force: bool = False) -> dict:
    manifest = json.loads((RAW / "manifest.json").read_text()) if (RAW / "manifest.json").exists() else {}
    eng = get_engine()
    out = {}
    risky = TRUNCATING_STEPS & set(steps or STEPS)
    if risky and not force:
        with eng.connect() as c:
            weekly = c.execute(text("select count(*) from patents.bulk_files")).scalar()
        if weekly:
            raise SystemExit(f"steps {sorted(risky)} truncate tables that also hold {weekly} USPTO weekly files and the "
                             "Master Classification reload. Re-run with --force, then patents-bulk (after clearing "
                             "patents.bulk_files), patents-mcf, patents-load --steps raw_names, patents-code-statements "
                             "and patents-flags.")
    for step in steps or list(STEPS):
        for table, cols, gen in STEPS[step]:
            raw = eng.raw_connection()
            try:
                conn = raw.driver_connection
                if cols is None:
                    n = gen(conn)
                else:
                    with conn.cursor() as cur:
                        cur.execute(f"TRUNCATE {table}")
                    n = copy_rows(conn, table, cols, gen())
                if table == "patents.documents":
                    out["grant_filing_dates"] = _apply_grant_filing_dates(conn)
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO patents.load_log (table_name, source_file, md5, rows_loaded) VALUES (%s, %s, %s, %s)",
                                (table, step, json.dumps({k: v["md5"] for k, v in manifest.items()})[:4000], n))
                conn.commit()
                out[table] = n
                log.info("loaded %s: %d rows", table, n)
            finally:
                raw.close()
    with eng.begin() as c:
        c.execute(text("ANALYZE"))
    return out


def _raw_gov_names(conn) -> int:
    """Raw (as-printed) owner names for government-type owners (types 6-9 in the disambiguated table).
    Weekly-XML documents already store the raw name in `organization`, so they are copied across as-is."""
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS patents.raw_name_stage")
        cur.execute("CREATE UNLOGGED TABLE patents.raw_name_stage (kind char(1), doc_id text, seq int, org text)")

    def gen():
        for kind, table, idcol in (("g", "g_assignee_not_disambiguated", "patent_id"),
                                   ("p", "pg_assignee_not_disambiguated", "pgpub_id")):
            # raw-file types are unreliable for applications (government owners rarely coded 6 there), so every raw
            # name is staged and attached to owners the disambiguated table classes as government (types 6-9)
            for r in rows(table):
                if nz(r["raw_assignee_organization"]):
                    yield (kind, r[idcol], int(r["assignee_sequence"] or 0), r["raw_assignee_organization"].strip())
    n = copy_rows(conn, "patents.raw_name_stage", ["kind", "doc_id", "seq", "org"], gen())
    with conn.cursor() as cur:
        cur.execute("UPDATE patents.assignees SET raw_organization = NULL WHERE raw_organization IS NOT NULL")
        cur.execute("""UPDATE patents.assignees a SET raw_organization = s.org
                       FROM (SELECT DISTINCT ON (kind, doc_id, seq) * FROM patents.raw_name_stage) s
                       WHERE a.kind = s.kind AND a.doc_id = s.doc_id AND a.seq = s.seq AND a.assignee_type IN (6, 7, 8, 9)""")
        matched = cur.rowcount
        cur.execute("""UPDATE patents.assignees a SET raw_organization = a.organization
                       FROM patents.documents d WHERE d.kind = a.kind AND d.doc_id = a.doc_id
                       AND d.source_file IS NOT NULL AND a.assignee_type IN (6, 7, 8, 9)""")
        cur.execute("DROP TABLE patents.raw_name_stage")
    log.info("raw government owner names: %d staged, %d matched to assignee rows", n, matched)
    return matched


STEPS["raw_names"] = [("patents.assignees (raw government names)", None, _raw_gov_names)]


def _gov_applicants_pv(conn) -> int:
    """US federal government applicants from the PatentsView applicant tables (same name rule as the weekly XML)."""
    from backend.patents.uspto_bulk import US_GOV_ORG

    with conn.cursor() as cur:
        cur.execute("DELETE FROM patents.gov_applicants WHERE source = 'patentsview'")

    def gen():
        for kind, table, idcol in (("g", "g_applicant_not_disambiguated", "patent_id"),
                                   ("p", "pg_applicant_not_disambiguated", "pgpub_id")):
            seen = set()
            for r in rows(table):
                org = (r["raw_applicant_organization"] or "").strip()
                if org and US_GOV_ORG.search(org) and (r[idcol], org) not in seen:
                    seen.add((r[idcol], org))
                    yield (kind, r[idcol], org, "patentsview")
    return copy_rows(conn, "patents.gov_applicants", ["kind", "doc_id", "organization", "source"], gen())


STEPS["gov_applicants"] = [("patents.gov_applicants (PatentsView)", None, _gov_applicants_pv)]


def _applicants():
    """Organization applicants of every document (patents.applicants). Since the AIA the owning company is often
    named only as applicant; company patent pages use these next to assignees (patents-flags matches them)."""
    for kind, table, idcol in (("g", "g_applicant_not_disambiguated", "patent_id"),
                               ("p", "pg_applicant_not_disambiguated", "pgpub_id")):
        seen = set()
        for r in rows(table):
            org = (r.get("raw_applicant_organization") or "").strip()
            seq = int(r.get("applicant_sequence") or 0)
            if org and (kind, r[idcol], seq) not in seen:
                seen.add((kind, r[idcol], seq))
                yield (kind, r[idcol], seq, org, "patentsview")


STEPS["applicants"] = [("patents.applicants", ["kind", "doc_id", "seq", "organization", "source"], _applicants)]
