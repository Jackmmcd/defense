"""USPTO weekly bulk XML (Open Data Portal) -> the `patents` schema, for documents after the PatentsView release.

Products: PTGRXML (grants, every Tuesday) and APPXML (pre-grant publications, every Thursday). Each weekly zip holds
one file of concatenated XML documents. A corrected re-release (`..._r1.zip`) replaces the original for that week.

Field mapping mirrors the PatentsView tables already loaded, so analytics and flags run unchanged:
  documents      doc number (zero padding removed, as in PatentsView), application number, type, dates, title, claims
  cpc_first/cpc  main CPC first (sequence 0), then further CPCs; full rows only for defense/topic prefixes
  assignees      <assignees>; for applications without one, organisation applicants (the assignee-to-be). The
                 XML has no disambiguated assignee ID, so a deterministic name key stands in for it.
  gov_interest   grants: text between the <?GOVINT?> markers; applications: paragraphs under a federal-interest
                 heading or a "made with government support" sentence. "Not applicable" is dropped.
Each weekly file is loaded atomically and can be reloaded (its rows are replaced, keyed by documents.source_file).
"""
from __future__ import annotations

import hashlib
import html
import logging
import re
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator

import httpx
from lxml import etree
from sqlalchemy import text

from backend.config import PROJECT_ROOT, get_settings
from backend.db import get_engine
from backend.normalization.companies import normalize_company_name
from backend.patents import gov_statement
from backend.patents.load import copy_rows, cpc_prefixes

log = logging.getLogger("patents.uspto_bulk")
API = "https://api.uspto.gov/api/v1/datasets/products"
DIR = PROJECT_ROOT / "storage" / "patents" / "uspto_weekly"
PRODUCTS = {"g": "PTGRXML", "p": "APPXML"}
PATENTSVIEW_END = date(2024, 12, 31)
_FILE_RE = re.compile(r"^(ip[ga])(\d{6})(?:_r(\d+))?\.zip$")
_PARSER = etree.XMLParser(recover=True, resolve_entities=False, load_dtd=False, no_network=True, huge_tree=True)
GOV_HEADING = re.compile(r"(?i)government|federal(ly)?[- ]+(sponsored|funded|funding|support)|sponsored research|"
                         r"rights? (in|to) (the )?invention|contractual origin|license rights")
GOV_SENTENCE = re.compile(r"(?i)(made|developed|supported|funded)[^.]{0,80}\b(government|federal)\b[^.]{0,40}"
                          r"\b(support|funding|grant|contract)|government has certain rights|"
                          r"(manufactured|made)[, ]+(and )?used[, ]+(and licensed )?(and )?(by or for|by and for)[^;]{0,40}government|"
                          r"without (the )?payment of (any )?royalt|"
                          r"government\b[^.;]{0,40}\b(retains|has|shall have|may have) certain rights|"
                          r"funds provided by the (united states|u\.?s\.?) government|"
                          r"Cooperative Research and Development Agreement with|\bCRADA\b")


def _headers() -> dict:
    key = get_settings().uspto_api_key
    if not key:
        raise SystemExit("USPTO_API_KEY is not set (add it to .env; free key at data.uspto.gov)")
    return {"X-API-KEY": key}


# ------------------------------------------------------------------------------------------- listing & download
def list_files(kind: str, start: date, end: date) -> list[dict]:
    """Weekly zips for the product, latest re-release per week only, oldest first."""
    r = httpx.get(f"{API}/{PRODUCTS[kind]}", headers=_headers(), timeout=120,
                  params={"fileDataFromDate": start.isoformat(), "fileDataToDate": end.isoformat(), "includeFiles": "true"})
    r.raise_for_status()
    files = r.json()["bulkDataProductBag"][0]["productFileBag"]["fileDataBag"]
    best: dict[str, tuple[int, dict]] = {}
    for f in files:
        m = _FILE_RE.match(f["fileName"])
        if not m:
            continue                                   # DTDs and other auxiliaries
        rev = int(m.group(3) or 0)
        if m.group(2) not in best or rev > best[m.group(2)][0]:
            best[m.group(2)] = (rev, f)
    out = [f for _, f in best.values() if start <= date.fromisoformat(f["fileDataFromDate"]) <= end]
    return sorted(out, key=lambda f: f["fileDataFromDate"])


def download(f: dict, retries: int = 5) -> Path:
    path = DIR / PRODUCTS["g" if f["fileName"].startswith("ipg") else "p"] / f["fileName"]
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size == f.get("fileSize"):
        return path
    part = path.with_suffix(".zip.part")
    for attempt in range(1, retries + 1):
        try:
            have = part.stat().st_size if part.exists() else 0
            hdrs = _headers() | ({"Range": f"bytes={have}-"} if have else {})
            with httpx.stream("GET", f["fileDownloadURI"], headers=hdrs, timeout=httpx.Timeout(60, read=300),
                              follow_redirects=True) as r:
                if r.status_code == 416:
                    break
                r.raise_for_status()
                with open(part, "ab" if have and r.status_code == 206 else "wb") as fh:
                    for chunk in r.iter_bytes(1 << 20):
                        fh.write(chunk)
            break
        except (httpx.HTTPError, OSError) as e:
            log.warning("%s: %s (attempt %d)", f["fileName"], e, attempt)
            time.sleep(min(60, 2 ** attempt))
    else:
        raise RuntimeError(f"download failed: {f['fileName']}")
    if f.get("fileSize") and part.stat().st_size != f["fileSize"]:
        part.unlink()
        raise RuntimeError(f"size mismatch for {f['fileName']}")
    part.replace(path)
    return path


# ------------------------------------------------------------------------------------------------------ parsing
def _docs(path: Path) -> Iterator[str]:
    """Split the concatenated weekly file into XML documents (streamed, no full read)."""
    sep = b"<?xml version="
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as fh:
        buf = b""
        while chunk := fh.read(1 << 24):
            parts = (buf + chunk).split(sep)
            buf = parts.pop()                          # last part may be incomplete
            for p in parts:
                if p.strip():
                    yield (sep + p).decode("utf-8", "replace")
        if buf.strip():
            yield (sep + buf).decode("utf-8", "replace")


def norm_doc_id(num: str) -> str:
    """PP037848 -> PP37848, RE051125 -> RE51125, D1157163 / 12796578 unchanged (PatentsView form)."""
    m = re.match(r"^([A-Z]*)0*(\d+)$", num.strip())
    return f"{m.group(1)}{m.group(2)}" if m else num.strip()


def _date(v: str | None) -> str | None:
    if v and re.fullmatch(r"\d{8}", v) and 1790 <= int(v[:4]) <= 2035 and v[4:] != "0000":
        try:
            return date(int(v[:4]), int(v[4:6]), int(v[6:])).isoformat()
        except ValueError:
            return None
    return None


def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


GOV_PREFILTER = re.compile(r"(?i)government\W+(support|interest|rights|has certain|funding|license)|federally\W+(sponsored|funded)|"
                           r"federal\W+(funding|support|grant|contract|sponsor)|GOVINT|made with\W+(u\.?s\.?\W+)?government|"
                           r"certain rights|royalt|by or for the|provided by the (united states|u\.?s\.?) government|"
                           r"Cooperative Research and Development Agreement|\bCRADA\b")
DENIAL = re.compile(r"(?i)\b(made|developed|conceived|created)\s+without\s+(any\s+)?(u\.?s\.?\s+|united states\s+)?"
                    r"(federal|government)|\bno\s+(u\.?s\.?\s+)?(federal|government)\s+(funds|funding|support|money)\s+(was|were)")
NEGATIVE = re.compile(r"(?i)\b(no|not|without|neither|nor|none)\b[^.]{0,60}\b(federal|government)")


def _acceptable(s: str) -> bool:
    """A real federal-interest statement: affirmative support language or a named agency, and not a denial
    ('did not use federal money')."""
    if not s or len(s) <= 25 or gov_statement.NOT_APPLICABLE.match(s):
        return False
    if DENIAL.search(s):
        return False
    affirmative = bool(GOV_SENTENCE.search(s)) or bool(gov_statement.classify(s))
    return affirmative and not (NEGATIVE.search(s) and not GOV_SENTENCE.search(s))


def _mentions_support(raw: str) -> bool:
    """Fast pre-check: plain substring search, then the regex only in a window around each hit (a case-insensitive
    regex over whole documents was the dominant cost)."""
    if "GOVINT" in raw:
        return True
    for needle in ("overnment", "OVERNMENT", "ederal", "EDERAL", "CRADA", "Cooperative Research and Development"):
        i = raw.find(needle)
        while i != -1:
            if GOV_PREFILTER.search(raw, max(0, i - 40), i + 160):
                return True
            i = raw.find(needle, i + 1)
    return False


def gov_statement_text(raw: str, kind: str) -> str | None:
    if not _mentions_support(raw):
        return None
    if kind == "g":
        m = re.search(r'<\?GOVINT[^>]*end="lead"\?>(.*?)<\?GOVINT[^>]*end="tail"\?>', raw, re.S)
        if m:
            s = _strip_tags(m.group(1))
            if s and not gov_statement.NOT_APPLICABLE.match(s):
                return s[:4000]
    # applications (and grants without markers): heading-delimited section, else a support sentence
    desc = raw[raw.find("<description"):] if "<description" in raw else ""
    for hm in re.finditer(r"<heading[^>]*>(.*?)</heading>(.*?)(?=<heading|</description>)", desc, re.S):
        if GOV_HEADING.search(_strip_tags(hm.group(1))):
            s = _strip_tags(hm.group(2))[:4000]
            if _acceptable(s):
                return s
    for pm in re.finditer(r"<p[ >].*?</p>", desc[:60000], re.S):
        if not GOV_PREFILTER.search(pm.group(0)):
            continue
        s = _strip_tags(pm.group(0))
        if GOV_SENTENCE.search(s) and _acceptable(s):
            return s[:4000]
    return None


# The weekly XML often gives US federal owners role 02 (US company); PatentsView recoded them as type 6.
US_GOV_ORG = re.compile(
    r"(?i)^(the\s+)?(government\s+of\s+)?(the\s+)?united\s+states(\s+of\s+america)?\s*(,|\(|as\s+represented|represented|"
    r"acting|by|through|$)|^(the\s+)?government\s+of\s+the\s+united\s+states|^u\.?\s?s\.?\s+(government|army|navy|air\s+force)\b|"
    r"^(the\s+)?(department|secretary)\s+of\s+the\s+(army|navy|air\s+force)\b")


def assignee_type(role: str | None, org: str | None, country: str | None) -> int:
    if org and US_GOV_ORG.search(org.strip()) and (not role or role in ("02", "2")):
        return 6
    if role and role.isdigit():
        return int(role)
    return (2 if country == "US" else 3) if org else (4 if country == "US" else 5)


def _assignee_key(org: str | None, first: str | None, last: str | None) -> str:
    if org:
        k = normalize_company_name(re.sub(r"\s*\(.*?\)\s*", " ", org)).match_key or org.upper()
        return "xml-org:" + k
    return "xml-ind:" + f"{(last or '').upper()}|{(first or '').upper()}"


def parse(raw: str, kind: str, prefixes: tuple[str, ...]) -> dict | None:
    root_tag = "us-patent-grant" if kind == "g" else "us-patent-application"
    if f"<{root_tag}" not in raw[:3000]:
        return None                                    # sequence listings etc.
    bib_tag = "us-bibliographic-data-grant" if kind == "g" else "us-bibliographic-data-application"
    end = raw.find(f"</{bib_tag}>")
    if end < 0:
        return None
    start = raw.find(f"<{bib_tag}")
    bib = etree.fromstring(raw[start:end + len(bib_tag) + 3].encode("utf-8"), _PARSER)   # bibliographic part only
    if bib is None:
        return None
    pub =bib.find("publication-reference/document-id")
    app = bib.find("application-reference")
    doc_id = norm_doc_id(pub.findtext("doc-number") or "")
    if not doc_id:
        return None
    claims = bib.findtext("number-of-claims")
    out = {
        "doc": (kind, doc_id, (app.findtext("document-id/doc-number") or None) if app is not None else None,
                app.get("appl-type") if app is not None else None,
                _date(app.findtext("document-id/date")) if app is not None else None,
                _date(pub.findtext("date")), _text(bib.find("invention-title")) or None,
                int(claims) if claims and claims.isdigit() else None, None),
        "cpc": [], "assignees": [], "statement": None,
    }
    seq = 0
    for path in ("classifications-cpc/main-cpc/classification-cpc", "classifications-cpc/further-cpc/classification-cpc"):
        for c in bib.findall(path):
            sec, cls, sub = c.findtext("section") or "", c.findtext("class") or "", c.findtext("subclass") or ""
            mg, sg = c.findtext("main-group") or "", c.findtext("subgroup") or ""
            if not (sec and cls and sub):
                continue
            group = f"{sec}{cls}{sub}{mg}/{sg}" if mg else None
            ctype = "inventional" if c.findtext("classification-value") == "I" else "additional"
            out["cpc"].append((seq, sec, f"{sec}{cls}", f"{sec}{cls}{sub}", group, ctype))
            seq += 1
    # <assignees> only, as PatentsView did (applicant fallback would raise application coverage from ~34% to ~90%
    # and break the owner series at 2025)
    entries = bib.findall("assignees/assignee") or bib.findall("us-parties/assignees/assignee")
    seen = set()
    for i, a in enumerate(entries):
        ab = a.find("addressbook")
        if ab is None:
            continue
        org, first, last = ab.findtext("orgname"), ab.findtext("first-name"), ab.findtext("last-name")
        role = ab.findtext("role") or a.findtext("addressbook/role")
        atype = assignee_type(role, org, ab.findtext("address/country"))
        key = _assignee_key(org, first, last)
        if key in seen:
            continue
        seen.add(key)
        out["assignees"].append((i, key, org, first, last, atype))
    out["statement"] = gov_statement_text(raw, kind)
    out["gov_applicants"] = gov_applicants(raw[:end])
    out["has_prefix"] = any((g or "").startswith(prefixes) for _, _, _, _, g, _ in out["cpc"])
    return out


# ------------------------------------------------------------------------------------------------------ loading
def load_file(path: Path, kind: str, file_date: date, file_size: int | None = None) -> dict:
    prefixes = cpc_prefixes()
    docs, cpc_first, cpc, assignees, gov, gov_ct, coded, gapp = [], [], [], [], [], [], [], []
    for raw in _docs(path):
        d = parse(raw, kind, prefixes)
        if d is None:
            continue
        k, doc_id = d["doc"][0], d["doc"][1]
        docs.append(d["doc"] + (path.name,))
        if d["cpc"]:
            _, sec, cls, sub, grp, _ = d["cpc"][0]
            cpc_first.append((k, doc_id, sec, cls, sub, grp))
            if d["has_prefix"]:
                cpc.extend((k, doc_id, *row) for row in d["cpc"])
        assignees.extend((k, doc_id, *row) for row in d["assignees"])
        gapp.extend((k, doc_id, o, "uspto_xml") for o in d["gov_applicants"])
        if d["statement"]:
            gov.append((k, doc_id, d["statement"]))
            gov_ct.extend((k, doc_id, r, n) for r, n in gov_statement.contracts(d["statement"]))
            coded.extend((k, doc_id, l1, l2, "statement_rules") for l1, l2 in gov_statement.classify(d["statement"]))
    eng = get_engine()
    raw_conn = eng.raw_connection()
    try:
        conn = raw_conn.driver_connection
        with conn.cursor() as cur:
            # documents already present from PatentsView are never duplicated or overwritten
            cur.execute("SELECT doc_id FROM patents.documents WHERE kind = %s AND source_file IS NULL AND doc_id = ANY(%s)",
                        (kind, [d[1] for d in docs]))
            pv = {r[0] for r in cur.fetchall()}
        if pv:
            log.warning("%s: %d documents already in the PatentsView release; skipped", path.name, len(pv))
            docs, cpc_first, cpc, assignees, gov, gov_ct, coded, gapp = (
                [r for r in rows if r[1] not in pv] for rows in (docs, cpc_first, cpc, assignees, gov, gov_ct, coded, gapp))
        with conn.cursor() as cur:
            # replace this file's earlier load and any other weekly file carrying the same documents (a corrected
            # re-release such as ipg261117_r1.zip supersedes ipg261117.zip)
            cur.execute("""CREATE TEMP TABLE _old ON COMMIT DROP AS SELECT kind, doc_id FROM patents.documents
                           WHERE source_file = %s OR (kind = %s AND source_file IS NOT NULL AND doc_id = ANY(%s))""",
                        (path.name, kind, [d[1] for d in docs]))
            week = _FILE_RE.match(path.name)
            if week:
                cur.execute("DELETE FROM patents.bulk_files WHERE file_name LIKE %s AND file_name <> %s",
                            (f"{week.group(1)}{week.group(2)}%", path.name))
            for t in ("cpc_first", "cpc", "assignees", "gov_interest", "gov_interest_contracts", "gov_interest_coded",
                      "doc_flags", "gov_applicants"):
                cur.execute(f"DELETE FROM patents.{t} x USING _old o WHERE x.kind = o.kind AND x.doc_id = o.doc_id")
            cur.execute("DELETE FROM patents.documents x USING _old o WHERE x.kind = o.kind AND x.doc_id = o.doc_id")
        copy_rows(conn, "patents.documents", ["kind", "doc_id", "application_id", "patent_type", "filing_date",
                                              "issue_date", "title", "num_claims", "withdrawn", "source_file"], docs)
        copy_rows(conn, "patents.cpc_first", ["kind", "doc_id", "section", "cpc_class", "subclass", "cpc_group"], cpc_first)
        copy_rows(conn, "patents.cpc", ["kind", "doc_id", "seq", "section", "cpc_class", "subclass", "cpc_group",
                                        "cpc_type"], cpc)
        copy_rows(conn, "patents.assignees", ["kind", "doc_id", "seq", "assignee_id", "organization", "individual_first",
                                              "individual_last", "assignee_type"], assignees)
        copy_rows(conn, "patents.gov_interest", ["kind", "doc_id", "statement"], gov)
        copy_rows(conn, "patents.gov_interest_contracts", ["kind", "doc_id", "contract_number", "normalized"], gov_ct)
        copy_rows(conn, "patents.gov_interest_coded", ["kind", "doc_id", "level_one", "level_two", "evidence"], coded)
        copy_rows(conn, "patents.gov_applicants", ["kind", "doc_id", "organization", "source"], gapp)
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO patents.bulk_files (file_name, product, file_date, file_size, documents, gov_statements)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON CONFLICT (file_name) DO UPDATE SET documents = excluded.documents,
                               gov_statements = excluded.gov_statements, file_size = excluded.file_size, loaded_at = now()""",
                        (path.name, PRODUCTS[kind], file_date, file_size, len(docs), len(gov)))
        conn.commit()
    finally:
        raw_conn.close()
    return {"file": path.name, "documents": len(docs), "gov_statements": len(gov), "assignees": len(assignees)}


def code_statements() -> int:
    """(Re)code every federal-interest statement, all years and both sources, with the current rules, so a rule
    change never leaves the series coded by two rule versions."""
    eng = get_engine()
    raw_conn = eng.raw_connection()
    try:
        conn = raw_conn.driver_connection
        with conn.cursor() as cur:
            cur.execute("TRUNCATE patents.gov_interest_coded")
            cur.execute("SELECT kind, doc_id, statement FROM patents.gov_interest")
            rows = cur.fetchall()

        def gen():
            for k, doc_id, stmt in rows:
                for l1, l2 in gov_statement.classify(stmt or ""):
                    yield (k, doc_id, l1, l2, "statement_rules")
        n = copy_rows(conn, "patents.gov_interest_coded", ["kind", "doc_id", "level_one", "level_two", "evidence"], gen())
        conn.commit()
        return n
    finally:
        raw_conn.close()


def run(kinds: list[str], start: date, end: date, download_only: bool = False) -> dict:
    start = max(start, PATENTSVIEW_END + timedelta(days=1))   # never overlap the PatentsView release
    loaded = {r[0] for r in get_engine().connect().execute(text("select file_name from patents.bulk_files"))}
    stats = {"downloaded": 0, "loaded": 0, "skipped_loaded": 0, "documents": 0, "gov_statements": 0}
    for kind in kinds:
        for f in list_files(kind, start, end):
            path = download(f)
            stats["downloaded"] += 1
            if download_only:
                continue
            if f["fileName"] in loaded:
                stats["skipped_loaded"] += 1
                continue
            r = load_file(path, kind, date.fromisoformat(f["fileDataFromDate"]), f.get("fileSize"))
            stats["loaded"] += 1
            stats["documents"] += r["documents"]
            stats["gov_statements"] += r["gov_statements"]
            log.info("loaded %s: %d documents, %d federal-interest statements", r["file"], r["documents"], r["gov_statements"])
    return stats


# ------------------------------------------------------------------------------- CPC Master Classification File
MCF_PRODUCTS = {"g": "CPCMCPT", "p": "CPCMCAPP"}
# fixed width: kind(2) application(8) document number (8 grants / 11 publications), then subclass, group, version
# date, position (F first / L later) and value (I inventional / A additional)
_MCF_RE = {
    "g": re.compile(r"^(.{2})(.{8})(.{8})([A-HY]\d\d[A-Z])\s*(\d+)/(\d+)\s+(\d{8})([FL])([IA])"),
    "p": re.compile(r"^(.{2})(.{8})(\d{11})([A-HY]\d\d[A-Z])\s*(\d+)/(\d+)\s+(\d{8})([FL])([IA])"),
}


def latest_mcf(kind: str) -> dict:
    today = date.today()
    r = httpx.get(f"{API}/{MCF_PRODUCTS[kind]}", headers=_headers(), timeout=120,
                  params={"fileDataFromDate": date(today.year - 1, today.month, 1).isoformat(),
                          "fileDataToDate": today.isoformat(), "includeFiles": "true"})
    r.raise_for_status()
    files = [f for f in r.json()["bulkDataProductBag"][0]["productFileBag"]["fileDataBag"]
             if "_Text_" in f["fileName"] and f["fileName"].endswith(".zip")]
    return max(files, key=lambda f: f["fileName"])


def _mcf_rows(path: Path, kind: str) -> Iterator[tuple]:
    rx = _MCF_RE[kind]
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if n.endswith(".txt")):
            cur, seq = None, 0
            with z.open(name) as fh:
                for line in fh:
                    m = rx.match(line.decode("ascii", "replace"))
                    if not m:
                        continue
                    doc = norm_doc_id(m.group(3))
                    seq = seq + 1 if doc == cur else 0
                    cur = doc
                    sub = m.group(4)
                    yield (doc, seq, m.group(8), sub[0], sub[:3], sub, f"{sub}{int(m.group(5))}/{m.group(6)}",
                           "inventional" if m.group(9) == "I" else "additional")


def load_mcf(kinds: list[str] = ("g", "p")) -> dict:
    """Replace CPC rows with one Master Classification File vintage for every document it covers (all years).
    Documents it does not cover yet (the newest weeks) keep their weekly-XML classes."""
    prefixes = cpc_prefixes()
    pref = " or ".join("grp like '" + x.replace("'", "''") + "%%'" for x in prefixes) or "false"
    out = {}
    for kind in kinds:
        f = latest_mcf(kind)
        path = DIR / "CPCMCF" / f["fileName"]
        if not (path.exists() and path.stat().st_size == f.get("fileSize")):
            f = dict(f)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = download(f)                              # lands under the product folder; move into CPCMCF
            tmp.replace(path)
        raw_conn = get_engine().raw_connection()
        try:
            conn = raw_conn.driver_connection
            with conn.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS patents.mcf_stage")
                cur.execute("CREATE UNLOGGED TABLE patents.mcf_stage (doc_id text, seq int, pos char(1), sec text, "
                            "cls text, sub text, grp text, typ text)")
                cur.execute("SET work_mem = '512MB'")
            n = copy_rows(conn, "patents.mcf_stage", ["doc_id", "seq", "pos", "sec", "cls", "sub", "grp", "typ"],
                          _mcf_rows(path, kind))
            log.info("staged %d %s MCF rows from %s", n, kind, path.name)
            with conn.cursor() as cur:
                cur.execute("""CREATE UNLOGGED TABLE patents.mcf_docs AS
                               SELECT DISTINCT s.doc_id FROM patents.mcf_stage s
                               JOIN patents.documents d ON d.kind = %s AND d.doc_id = s.doc_id""", (kind,))
                cur.execute("CREATE INDEX ON patents.mcf_docs (doc_id)")
                cur.execute("DELETE FROM patents.cpc_first f USING patents.mcf_docs m WHERE f.kind = %s AND f.doc_id = m.doc_id",
                            (kind,))
                cur.execute("DELETE FROM patents.cpc c USING patents.mcf_docs m WHERE c.kind = %s AND c.doc_id = m.doc_id",
                            (kind,))
                cur.execute("""INSERT INTO patents.cpc_first (kind, doc_id, section, cpc_class, subclass, cpc_group)
                               SELECT DISTINCT ON (s.doc_id) %s, s.doc_id, s.sec, s.cls, s.sub, s.grp
                               FROM patents.mcf_stage s JOIN patents.mcf_docs m ON m.doc_id = s.doc_id
                               ORDER BY s.doc_id, (s.pos = 'F') DESC, s.seq""", (kind,))
                first = cur.rowcount
                cur.execute(f"""INSERT INTO patents.cpc (kind, doc_id, seq, section, cpc_class, subclass, cpc_group, cpc_type)
                               SELECT DISTINCT ON (s.doc_id, s.seq) %s, s.doc_id, s.seq, s.sec, s.cls, s.sub, s.grp, s.typ
                               FROM patents.mcf_stage s JOIN patents.mcf_docs m ON m.doc_id = s.doc_id
                               WHERE s.doc_id IN (SELECT doc_id FROM patents.mcf_stage WHERE {pref})
                               ORDER BY s.doc_id, s.seq""", (kind,))
                full = cur.rowcount
                cur.execute("SELECT count(*) FROM patents.mcf_docs")
                docs = cur.fetchone()[0]
                cur.execute("DROP TABLE patents.mcf_docs")
                cur.execute("DROP TABLE patents.mcf_stage")
                cur.execute("INSERT INTO patents.load_log (table_name, source_file, md5, rows_loaded) VALUES (%s, %s, %s, %s)",
                            (f"patents.cpc ({kind})", path.name, "", first + full))
            conn.commit()
            out[kind] = {"file": path.name, "documents_reclassified": docs, "cpc_first": first, "cpc_rows": full}
            log.info("MCF %s: %s", kind, out[kind])
        finally:
            raw_conn.close()
    return out


# ------------------------------------------------------------------------------------ government applicants
_APPLICANTS_RE = re.compile(r"<us-applicants>(.*?)</us-applicants>", re.S)
_ORGNAME_RE = re.compile(r"<orgname>(.*?)</orgname>", re.S)
_PUBNUM_RE = re.compile(r"<publication-reference>\s*<document-id>\s*<country>[A-Z]+</country>\s*<doc-number>([^<]+)</doc-number>")


def gov_applicants(raw: str) -> list[str]:
    """US federal government organisations named as applicants (owner may appear only here since the AIA)."""
    m = _APPLICANTS_RE.search(raw)
    if not m:
        return []
    out = []
    for org in _ORGNAME_RE.findall(m.group(1)):
        org = html.unescape(org).strip()
        if US_GOV_ORG.search(org) and org not in out:
            out.append(org)
    return out


def extract_gov_applicants() -> dict:
    """Pass over every loaded weekly file (bibliographic text only, no full parse) to fill gov_applicants."""
    eng = get_engine()
    with eng.connect() as c:
        files = c.execute(text("select file_name, product from patents.bulk_files order by file_date")).all()
    raw_conn = eng.raw_connection()
    total = 0
    try:
        conn = raw_conn.driver_connection
        with conn.cursor() as cur:
            cur.execute("DELETE FROM patents.gov_applicants WHERE source = 'uspto_xml'")
        conn.commit()
        for name, product in files:
            kind = "g" if product == "PTGRXML" else "p"
            path = DIR / product / name
            if not path.exists():
                log.warning("missing weekly file %s; skipped", name)
                continue
            rows = []
            for raw in _docs(path):
                head = raw[:raw.find("</us-bibliographic-data-")] if "</us-bibliographic-data-" in raw else ""
                if "<us-applicants>" not in head:
                    continue
                orgs = gov_applicants(head)
                if orgs:
                    m = _PUBNUM_RE.search(head)
                    if m:
                        rows.extend((kind, norm_doc_id(m.group(1)), o, "uspto_xml") for o in orgs)
            copy_rows(conn, "patents.gov_applicants", ["kind", "doc_id", "organization", "source"], rows)
            conn.commit()
            total += len(rows)
            log.info("%s: %d government applicant rows", name, len(rows))
    finally:
        raw_conn.close()
    return {"uspto_xml_rows": total}
