"""Build the technology lens over patents and contracts (`python -m backend.cli tech-build`).

Steps (each idempotent; run in this order the first time):
  cpc        every CPC code of each defense-relevant patent, from the Master Classification File (all years);
             documents newer than the MCF keep their weekly-XML codes from patents.cpc
  abstracts  patent abstracts for the same documents: PatentsView abstract tables (to 2024) + weekly XML (2025+)
  patents    tech.patent_areas / tech.patent_domains from CPC + title/abstract text rules
  baseline   tech.baseline_area_year: ALL US patents per area by first CPC (the comparison denominator)
  contracts  tech.award_areas / tech.award_profile from announcement + USAspending text, PSC R&D stage, category
  terms      tech.term_year: yearly document frequency of 1-3 word terms (emerging-term analysis)
  themes     tech.themes / theme_year / theme_examples / area_term_year: NMF topic themes inside each area, fitted
             jointly on patents and contracts (backend/tech/themes.py)
  links      tech.award_patent_links: most similar patents per technology award, overall and among the awardee's
             own patents (backend/tech/links.py)

"Defense-relevant patents" = patents.doc_flags (any defense definition: DoD-funded, government-owned, contractor-
owned, defense CPC). The term analysis uses a narrower, fixed set: defense CPC (core) OR DoD-funded OR
US-government-owned, so commercial filings of large contractors do not dominate the vocabulary.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from typing import Iterable, Iterator

from sqlalchemy import text

from backend.db import get_engine
from backend.patents.load import copy_rows, rows as pv_rows
from backend.patents.uspto_bulk import DIR as XML_DIR, _MCF_RE, _PUBNUM_RE, _docs, _strip_tags, norm_doc_id
from backend.tech import taxonomy as tx

log = logging.getLogger("tech.build")
STEPS = ("cpc", "abstracts", "patents", "baseline", "contracts", "terms", "themes", "links")
EXTRA_STEPS = ("missions",)  # re-tag missions only (not in the default run: patents/contracts already do it)
TERM_SCOPE_SQL = "(f.defense_cpc_core or f.dod_funded or f.us_gov_owned)"


def _raw():
    return get_engine().raw_connection()


def _universe(conn) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {"g": set(), "p": set()}
    with conn.cursor() as cur:
        cur.execute("SELECT kind, doc_id FROM patents.doc_flags")
        for k, d in cur:
            out[k].add(d)
    return out


# ------------------------------------------------------------------------------------------------------------ cpc
def _mcf_file(kind: str):
    files = sorted((XML_DIR / "CPCMCF").glob(("US_Grant" if kind == "g" else "US_PGPub") + "_CPC_MCF_Text_*.zip"))
    if not files:
        raise RuntimeError("no Master Classification File on disk; run `patents-mcf` first")
    return files[-1]


def _mcf_universe_rows(kind: str, docs: set[str]) -> Iterator[tuple]:
    import zipfile
    rx = _MCF_RE[kind]
    path = _mcf_file(kind)
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if n.endswith(".txt")):
            cur, seq = None, 0
            with z.open(name) as fh:
                for line in fh:
                    m = rx.match(line.decode("ascii", "replace"))
                    if not m:
                        continue
                    doc = norm_doc_id(m.group(3))
                    if doc not in docs:
                        continue
                    seq = seq + 1 if doc == cur else 0
                    cur = doc
                    sub = m.group(4)
                    yield (kind, doc, seq, f"{sub}{int(m.group(5))}/{m.group(6)}", m.group(8) == "F", path.name)


def build_cpc() -> dict:
    raw = _raw()
    out = {}
    try:
        conn = raw.driver_connection
        uni = _universe(conn)
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.patent_cpc")
        cols = ["kind", "doc_id", "seq", "cpc_group", "first", "source"]
        for kind in ("g", "p"):
            n = copy_rows(conn, "tech.patent_cpc", cols, _mcf_universe_rows(kind, uni[kind]))
            conn.commit()
            log.info("MCF %s: %d codes", kind, n)
            out[f"{kind}_mcf_codes"] = n
        with conn.cursor() as cur:
            # MCF rows can repeat a code (different version dates); keep one row per (doc, code)
            cur.execute("""DELETE FROM tech.patent_cpc a USING tech.patent_cpc b
                           WHERE a.kind = b.kind AND a.doc_id = b.doc_id AND a.cpc_group = b.cpc_group AND a.seq > b.seq""")
            out["duplicate_codes_removed"] = cur.rowcount
            # documents not in the MCF vintage (newest weeks): weekly-XML codes kept in patents.cpc / cpc_first
            cur.execute("""
                INSERT INTO tech.patent_cpc (kind, doc_id, seq, cpc_group, first, source)
                SELECT f.kind, f.doc_id, 1000 + coalesce(c.seq, 0), coalesce(c.cpc_group, cf.cpc_group),
                       c.seq IS NULL OR c.cpc_group = cf.cpc_group, 'patents.cpc'
                FROM patents.doc_flags f
                LEFT JOIN patents.cpc c ON c.kind = f.kind AND c.doc_id = f.doc_id
                LEFT JOIN patents.cpc_first cf ON cf.kind = f.kind AND cf.doc_id = f.doc_id
                WHERE NOT EXISTS (SELECT 1 FROM tech.patent_cpc t WHERE t.kind = f.kind AND t.doc_id = f.doc_id)
                  AND coalesce(c.cpc_group, cf.cpc_group) IS NOT NULL
                ON CONFLICT DO NOTHING""")
            out["fallback_codes"] = cur.rowcount
            cur.execute("SELECT count(DISTINCT (kind, doc_id)) FROM tech.patent_cpc")
            out["documents"] = cur.fetchone()[0]
        conn.commit()
    finally:
        raw.close()
    return out


# ------------------------------------------------------------------------------------------------------ abstracts
_ABSTRACT_RE = re.compile(r"<abstract[^>]*>(.*?)</abstract>", re.S)


def _pv_abstracts(kind: str, docs: set[str]) -> Iterator[tuple]:
    table = "g_patent_abstract" if kind == "g" else "pg_published_application_abstract"
    for r in pv_rows(table):
        doc = r.get("patent_id") or r.get("pgpub_id") or r.get("document_number")
        ab = r.get("patent_abstract") or r.get("abstract") or r.get("application_abstract")
        if doc and ab and doc in docs:
            docs.discard(doc)                                   # first occurrence wins
            yield (kind, doc, re.sub(r"\s+", " ", ab).strip(), "patentsview")


def _xml_files(conn) -> list[tuple[str, str]]:
    # fetched before COPY starts: a query on the same connection during COPY deadlocks
    with conn.cursor() as cur:
        cur.execute("SELECT file_name, product FROM patents.bulk_files ORDER BY file_date DESC")   # newest first
        return cur.fetchall()


def _xml_abstracts(files: list[tuple[str, str]], uni: dict[str, set[str]]) -> Iterator[tuple]:
    for name, product in files:
        kind = "g" if product == "PTGRXML" else "p"
        path = XML_DIR / product / name
        if not path.exists():
            log.warning("missing weekly file %s; skipped", name)
            continue
        n = 0
        for raw in _docs(path):
            m = _PUBNUM_RE.search(raw, 0, 4000)
            if not m:
                continue
            doc = norm_doc_id(m.group(1))
            if doc not in uni[kind]:
                continue
            a = _ABSTRACT_RE.search(raw)
            if a:
                uni[kind].discard(doc)
                n += 1
                yield (kind, doc, _strip_tags(a.group(1)), "uspto_xml")
        log.info("%s: %d abstracts", name, n)


def build_abstracts() -> dict:
    raw = _raw()
    out = {}
    try:
        conn = raw.driver_connection
        uni = _universe(conn)
        with conn.cursor() as cur:
            cur.execute("TRUNCATE patents.abstracts")
        cols = ["kind", "doc_id", "abstract", "source"]
        files = _xml_files(conn)
        out["uspto_xml"] = copy_rows(conn, "patents.abstracts", cols, _xml_abstracts(files, uni))   # 2025+ first
        conn.commit()
        for kind in ("g", "p"):
            out[f"patentsview_{kind}"] = copy_rows(conn, "patents.abstracts", cols, _pv_abstracts(kind, uni[kind]))
            conn.commit()
        out["documents_without_abstract"] = {k: len(v) for k, v in uni.items()}
    finally:
        raw.close()
    return out


# ------------------------------------------------------------------------------------------------------- patents
def classify_patent(title: str | None, abstract: str | None, groups: list[str], first: list[str]):
    """-> (area rows [(area, by_cpc, by_text, by_first_cpc, evidence)], domain keys)."""
    body = f"{title or ''}. {abstract or ''}"
    areas = []
    for a in tx.areas():
        c = tx.cpc_hit(a.cpc, groups) if a.cpc else None
        t = tx.text_hit(a, body)
        if c or t:
            fc = bool(a.cpc) and tx.cpc_hit(a.cpc, first) is not None
            areas.append((a.key, c is not None, t is not None, fc, "; ".join(x for x in (c, t and f'"{t}"') if x)))
    doms = [d.key for d in tx.domains() if tx.cpc_hit(d.cpc, groups)]
    return areas, doms


def classify_missions(body: str, groups: list[str], area_rows: list[tuple]) -> list[tuple]:
    """NSS/NSSTS missions -> [(mission, by_cpc, by_text, evidence)]. A mission defined as an area copies that area's
    match (same documents); the others use their own CPC/text rules."""
    by_area = {r[0]: r for r in area_rows}
    out = []
    for m in tx.missions():
        if m.area:
            r = by_area.get(m.area)
            if r:
                out.append((m.key, r[1], r[2], r[-1]))
            continue
        c = tx.cpc_hit(m.cpc, groups) if m.cpc and groups else None
        t = tx.text_hit(m, body)
        if c or t:
            out.append((m.key, c is not None, t is not None, "; ".join(x for x in (c, t and f'"{t}"') if x)))
    return out


def build_missions() -> dict:
    """Re-tag only the NSS missions (patents and contracts) from stored text and the existing area matches, so
    mission rules can be tuned without re-running the full area classification."""
    raw, wraw = _raw(), _raw()
    stats = Counter()
    try:
        conn, wconn = raw.driver_connection, wraw.driver_connection
        with wconn.cursor() as cur:
            cur.execute("TRUNCATE tech.patent_missions")
            cur.execute("TRUNCATE tech.award_missions")
        wconn.commit()
        rows: list[tuple] = []
        with conn.cursor(name="tech_missions") as cur:
            cur.itersize = 20000
            cur.execute("""
                SELECT f.kind, f.doc_id, d.title, a.abstract, coalesce(c.groups, '{}'),
                       coalesce(t.areas, '{}'), coalesce(t.by_cpc, '{}'), coalesce(t.by_text, '{}'), coalesce(t.ev, '{}')
                FROM patents.doc_flags f
                JOIN patents.documents d USING (kind, doc_id)
                LEFT JOIN patents.abstracts a USING (kind, doc_id)
                LEFT JOIN (SELECT kind, doc_id, array_agg(cpc_group) groups FROM tech.patent_cpc GROUP BY 1, 2) c
                       USING (kind, doc_id)
                LEFT JOIN (SELECT kind, doc_id, array_agg(area) areas, array_agg(by_cpc) by_cpc, array_agg(by_text) by_text,
                                  array_agg(coalesce(evidence, '')) ev FROM tech.patent_areas GROUP BY 1, 2) t
                       USING (kind, doc_id)""")
            for kind, doc, title, abstract, groups, areas, bc, bt, ev in cur:
                area_rows = [(a, c, t, e) for a, c, t, e in zip(areas, bc, bt, ev)]
                for r in classify_missions(f"{title or ''}. {abstract or ''}", groups, area_rows):
                    rows.append((kind, doc, *r))
                    stats[f"patent_{r[0]}"] += 1
                if len(rows) > 200000:
                    copy_rows(wconn, "tech.patent_missions", ["kind", "doc_id", "mission", "by_cpc", "by_text", "evidence"], rows)
                    wconn.commit()
                    rows.clear()
        conn.commit()
        copy_rows(wconn, "tech.patent_missions", ["kind", "doc_id", "mission", "by_cpc", "by_text", "evidence"], rows)
        wconn.commit()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT a.id, a.raw_text, a.program_name, e.description,
                       coalesce((SELECT array_agg(t.area) FROM tech.award_areas t WHERE t.award_action_id = a.id), '{}')
                FROM award_actions a
                LEFT JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.source = 'usaspending'
                                                 AND e.match_status = 'matched'""")
            data = cur.fetchall()
        conn.commit()
        mis = []
        for aid, raw_text, program, usa_desc, areas in data:
            body = " ".join(x for x in (contract_body(raw_text), program, usa_desc) if x)
            for m, _, _, evd in classify_missions(body, [], [(a, False, True, "") for a in areas]):
                mis.append((aid, m, evd))
                stats[f"award_{m}"] += 1
        copy_rows(wconn, "tech.award_missions", ["award_action_id", "mission", "evidence"], mis)
        wconn.commit()
    finally:
        raw.close()
        wraw.close()
    return dict(stats)


def build_patents() -> dict:
    """Reads on one connection (named server-side cursor) and writes on another: committing the writes on the
    reading connection would close the cursor."""
    raw, wraw = _raw(), _raw()
    stats = Counter()
    try:
        conn, wconn = raw.driver_connection, wraw.driver_connection
        with wconn.cursor() as cur:
            cur.execute("TRUNCATE tech.patent_areas")
            cur.execute("TRUNCATE tech.patent_domains")
            cur.execute("TRUNCATE tech.patent_missions")
        wconn.commit()
        area_rows, dom_rows, mis_rows = [], [], []

        def flush():
            copy_rows(wconn, "tech.patent_areas", ["kind", "doc_id", "area", "by_cpc", "by_text", "by_first_cpc", "evidence"],
                      area_rows)
            copy_rows(wconn, "tech.patent_domains", ["kind", "doc_id", "domain"], dom_rows)
            copy_rows(wconn, "tech.patent_missions", ["kind", "doc_id", "mission", "by_cpc", "by_text", "evidence"],
                      mis_rows)
            wconn.commit()
            area_rows.clear()
            dom_rows.clear()
            mis_rows.clear()

        with conn.cursor(name="tech_patents") as cur:
            cur.itersize = 20000
            cur.execute("""
                SELECT f.kind, f.doc_id, d.title, a.abstract, coalesce(c.groups, '{}'), coalesce(c.first, '{}')
                FROM patents.doc_flags f
                JOIN patents.documents d USING (kind, doc_id)
                LEFT JOIN patents.abstracts a USING (kind, doc_id)
                LEFT JOIN (SELECT kind, doc_id, array_agg(cpc_group) groups,
                                  coalesce(array_agg(cpc_group) FILTER (WHERE first), '{}') first
                           FROM tech.patent_cpc GROUP BY 1, 2) c USING (kind, doc_id)""")
            for kind, doc, title, abstract, groups, first in cur:
                areas, doms = classify_patent(title, abstract, groups, first)
                stats["documents"] += 1
                stats["with_area"] += bool(areas)
                for r in areas:
                    area_rows.append((kind, doc, *r))
                    stats["cpc" if r[1] else "text_only"] += 1
                dom_rows.extend((kind, doc, d) for d in doms)
                for r in classify_missions(f"{title or ''}. {abstract or ''}", groups, areas):
                    mis_rows.append((kind, doc, *r))
                    stats[f"mission_{r[0]}"] += 1
                if len(area_rows) > 200000:
                    flush()
                    log.info("patents: %d documents classified", stats["documents"])
        conn.commit()
        flush()
    finally:
        raw.close()
        wraw.close()
    return dict(stats)


# ------------------------------------------------------------------------------------------------------ baseline
def build_baseline() -> dict:
    """All US patents (not just defense) per area and year, by FIRST CPC only (CPC is the only signal available for
    all 18M documents). '__all__' rows hold the yearly totals.

    One grouped pass in SQL (documents x first CPC group x year), then each distinct CPC group (~250k) is mapped to
    its areas in Python. Matching every one of 18M rows against each area's prefix list in SQL took hours."""
    area_cpc = [(a.key, a.cpc) for a in tx.areas() if a.cpc]
    raw = _raw()
    totals: Counter = Counter()
    try:
        conn = raw.driver_connection
        with conn.cursor() as cur:
            cur.execute("SET work_mem = '512MB'")
            cur.execute("""
                SELECT d.kind, extract(year from d.filing_date)::int, extract(year from d.issue_date)::int,
                       c.cpc_group, count(*)
                FROM patents.documents d JOIN patents.cpc_first c USING (kind, doc_id)
                WHERE NOT coalesce(d.withdrawn, false)
                GROUP BY 1, 2, 3, 4""")
            groups: dict[str, list[str]] = {}
            for kind, fy, iy, grp, n in cur:
                if grp not in groups:
                    groups[grp] = [k for k, pre in area_cpc if grp and grp.startswith(pre)]
                for basis, y in (("filing", fy), ("issue", iy)):
                    if y is None:
                        continue
                    totals[(kind, basis, y, "__all__")] += n
                    for k in groups[grp]:
                        totals[(kind, basis, y, k)] += n
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.baseline_area_year")
        copy_rows(conn, "tech.baseline_area_year", ["kind", "basis", "year", "area", "docs"],
                  ((k, b, y, a, n) for (k, b, y, a), n in totals.items()))
        conn.commit()
        log.info("baseline: %d CPC groups, %d rows", len(groups), len(totals))
    finally:
        raw.close()
    return {"rows": len(totals), "cpc_groups": len(groups)}


# ------------------------------------------------------------------------------------------------------ contracts
# Sentences of an announcement that describe who/where/how it was bought rather than WHAT: contracting office names
# ("AFRL Directed Energy Directorate ... is the contracting activity"), funding lines and work locations.
_BOILER = re.compile(r"contracting (activit|office|agency)|is the contracting|are the contracting|"
                     r"funds?\b[^.]{0,40}\b(in the amount|are being|will be|were|was) obligated|in the amount of \$|"
                     r"work will be performed|is expected to be complet|performance completion|completion date|"
                     r"solicited via|offers? (were|was) received|bids? (were|was) received|type of appropriation|"
                     r"sole[- ]source|competitively (procured|awarded)|small business set[- ]aside", re.I)
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")
_AWARDEE = re.compile(r"^.*?\b(?:awarded|award)\b", re.S)      # "<Company>, <City>, is awarded ..." -> drop name


def contract_body(raw_text: str | None) -> str:
    """The part of an announcement that says what is being bought (company names and boilerplate removed)."""
    if not raw_text:
        return ""
    parts = _SENTENCE.split(raw_text)
    first = _AWARDEE.sub(" ", parts[0], count=1)          # the lead sentence always carries the purpose: keep it
    return " ".join([first] + [p for p in parts[1:] if not _BOILER.search(p)])


def build_contracts() -> dict:
    cat_domain = {c: d.key for d in tx.domains() for c in d.contract_categories}
    raw = _raw()
    stats = Counter()
    try:
        conn = raw.driver_connection
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.award_areas")
            cur.execute("TRUNCATE tech.award_profile")
            cur.execute("TRUNCATE tech.award_missions")
            cur.execute("""
                SELECT a.id, a.raw_text, a.program_name, e.description, e.psc_code, e.psc_description, c.name
                FROM award_actions a
                LEFT JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.source = 'usaspending'
                                                 AND e.match_status = 'matched'
                LEFT JOIN categories c ON c.id = a.category_id""")
            data = cur.fetchall()
        area_rows, prof_rows, mis_rows = [], [], []
        for aid, raw_text, program, usa_desc, psc, psc_desc, cat in data:
            body = " ".join(x for x in (contract_body(raw_text), program, usa_desc) if x)
            mine = []
            for a in tx.areas():
                t = tx.text_hit(a, body)
                if t:
                    area_rows.append((aid, a.key, True, False, f'"{t}"'))
                    mine.append((a.key, False, True, f'"{t}"'))
                    stats[a.key] += 1
            for m, _, _, ev in classify_missions(body, [], mine):
                mis_rows.append((aid, m, ev))
                stats[f"mission_{m}"] += 1
            stage = tx.rd_stage(psc, psc_desc)
            dom = cat_domain.get(cat)
            prof_rows.append((aid, stage, dom, psc))
            stats["awards"] += 1
            stats["rd_stage_known"] += stage is not None
        copy_rows(conn, "tech.award_areas", ["award_action_id", "area", "by_text", "by_psc", "evidence"], area_rows)
        copy_rows(conn, "tech.award_profile", ["award_action_id", "rd_stage", "domain", "psc_code"], prof_rows)
        copy_rows(conn, "tech.award_missions", ["award_action_id", "mission", "evidence"], mis_rows)
        conn.commit()
    finally:
        raw.close()
    return dict(stats)


# ---------------------------------------------------------------------------------------------------------- terms
_TOKEN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_DIGITS4 = re.compile(r"\d{4}")
STOP = frozenset("""
a about above according accordance across act action actions additional additionally after again against all along
also although am among amount an and another any apparatus apparatuses are area areas around as associated at based
be been before being below between both but by can capable comprise comprised comprises comprising configured
consisting contain containing contains corresponding could define defined defines defining described describes
device devices disclosed disclosure do does each either embodiment embodiments enable enabled enables etc example
examples first for form formed forming from further generally given has have having herein hereof how however if
in include included includes including into invention inventive is it its itself least less like made make makes
may means method methods more most much must new non not novel of on one only operable or other otherwise our
out over particular particularly plurality portion portions possible present preferably prior provide provided
provides providing related relates relating respective respectively said same second section set several shall
should since so some such suitable system systems than that the their them then there thereby therefore therein
thereof these they third this those through thus to two under upon use used useful uses using various via was
well were what when where whereby wherein which while who whose will with within without would yet
contract contracts contractor awarded award awards modification modifications option options previously task order
orders delivery fixed-price firm-fixed-price cost-plus-fixed-fee cost-plus-incentive-fee cost-plus-award-fee
indefinite-delivery indefinite-quantity indefinite-delivery indefinite-quantity idiq requirements-type
performed work expected completed completion fiscal funds funding obligated cumulative value total announced
support services service program programs efforts effort provide procurement purchase acquisition requirement
requirements announced located location locations exercise exercised exercises under year years month months
""".split())


def _terms(text: str, max_n: int = 3) -> set[str]:
    toks = [t for t in _TOKEN.findall(text.lower()) if not _DIGITS4.search(t)]
    out = set()
    for i, t in enumerate(toks):
        for n in range(1, max_n + 1):
            gram = toks[i:i + n]
            if len(gram) < n:
                break
            if any(g in STOP or len(g) < 2 for g in gram):
                break
            if n == 1 and len(t) < 3:
                continue
            out.add(" ".join(gram))
    return out


def _count(docs: Iterable[tuple[int, str]], min_docs: int) -> dict[tuple[int, str], int]:
    """docs: (year, text). Two passes in memory: global frequency prune, then per-year counts."""
    docs = list(docs)
    total = Counter()
    sets = []
    for year, t in docs:
        s = _terms(t)
        sets.append((year, s))
        total.update(s)
    keep = {k for k, v in total.items() if v >= min_docs}
    out: dict[tuple[int, str], int] = defaultdict(int)
    for year, s in sets:
        out[(year, "__docs__")] += 1
        for k in s & keep:
            out[(year, k)] += 1
    return out


def build_terms() -> dict:
    eng = get_engine()
    series = []
    with eng.connect() as c:
        for kind in ("g", "p"):
            for basis, col in (("filing", "filing_date"), ("issue", "issue_date")):
                docs = c.execute(text(f"""
                    SELECT extract(year from d.{col})::int, coalesce(d.title, '') || '. ' || coalesce(a.abstract, '')
                    FROM patents.doc_flags f JOIN patents.documents d USING (kind, doc_id)
                    LEFT JOIN patents.abstracts a USING (kind, doc_id)
                    WHERE f.kind = :k AND d.{col} IS NOT NULL AND {TERM_SCOPE_SQL}"""), {"k": kind}).all()
                series.append(("patent", kind, basis, docs, 25))
        # contracts: only awards that are about technology (an area tag or an R&D product/service code), cleaned of
        # awardee/office boilerplate -- otherwise food, health-plan and spare-parts buys dominate the vocabulary
        rows = c.execute(text("""
            SELECT extract(year from a.announcement_date)::int, a.raw_text, a.program_name, e.description
            FROM award_actions a
            LEFT JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.source = 'usaspending'
                                             AND e.match_status = 'matched'
            LEFT JOIN tech.award_profile p ON p.award_action_id = a.id
            WHERE a.announcement_date IS NOT NULL AND a.restates_award_action_id IS NULL AND NOT a.is_correction
              AND (p.rd_stage IS NOT NULL
                   OR EXISTS (SELECT 1 FROM tech.award_areas t WHERE t.award_action_id = a.id))""")).all()
        docs = [(y, " ".join(x for x in (contract_body(raw), prog, usa) if x)) for y, raw, prog, usa in rows]
        series.append(("contract", "c", "announced", docs, 8))
    raw = eng.raw_connection()
    out = {}
    try:
        conn = raw.driver_connection
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.term_year")
        for source, kind, basis, docs, min_docs in series:
            counts = _count(docs, min_docs)
            n = copy_rows(conn, "tech.term_year", ["source", "kind", "basis", "year", "term", "docs"],
                          ((source, kind, basis, y, t, v) for (y, t), v in counts.items()))
            conn.commit()
            out[f"{source}:{kind}:{basis}"] = {"documents": len(docs), "rows": n}
            log.info("terms %s/%s/%s: %d docs, %d rows", source, kind, basis, len(docs), n)
    finally:
        raw.close()
    return out


def build_themes() -> dict:
    from backend.tech.themes import build_themes as run          # numpy NMF; imported lazily (avoids a cycle)
    return run()


def build_links() -> dict:
    from backend.tech.links import build_links as run            # numpy TF-IDF similarity; imported lazily
    return run()


BUILDERS = {"missions": build_missions, "links": build_links, "themes": build_themes, "cpc": build_cpc, "abstracts": build_abstracts, "patents": build_patents, "baseline": build_baseline,
            "contracts": build_contracts, "terms": build_terms}


def build(steps: list[str] | None = None) -> dict:
    out = {}
    for s in steps or STEPS:
        log.info("tech-build step %s", s)
        out[s] = BUILDERS[s]()
    return out
