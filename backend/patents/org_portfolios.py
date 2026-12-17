"""Whole patent portfolio of every organization in the entity graph, straight from the PatentsView files.

    python -m backend.patents.org_portfolios          # -> storage/ontology/org_patents.json

Why: the graph's patent *records* are defense-core published applications that match a technology rule
(storage/tech/specifics.json), so a company with hundreds of patents in software, sensing or aircraft classes showed
0. This module counts every US filing each organization owns, so the graph can show the real portfolio next to the
defense-core sample. It reads the downloaded release (storage/patents/raw, `patents-download`) and needs no database.

Organization matching is the graph's own rule (backend/ontology/build.py, Orgs.resolve): an owner name belongs to
`org:<slug(classify(name).group)>`, i.e. configured parents for known firms (cohort patterns, original-owner view)
and the normalized legal name otherwise. An owner name no graph organization has exactly is credited to the graph
organization whose distinctive name is its longest word-prefix (the contractor prefix rule of patents.flags):
announcements print "Henry M. Jackson Foundation", patents "... Foundation for the Advancement of Military Medicine". Owners are PatentsView's disambiguated assignees plus organization applicants
(as printed), any position: since the AIA a company is often named only as applicant on its published applications.

  invention      one application (application_id): its publication and its grant count once
  granted        inventions with a grant
  defense_core   DoD-funded (federal-interest statement names DoD), DoD-owned (US-government owner naming a DoD
                 component) or a military CPC class at issue (config/defense_patents.yaml defense_cpc_core)
  tech           per specific technology (config/tech_specifics.yaml), inventions whose TITLE matches the rule,
                 any class. A floor: the specifics also read abstracts, but only of defense-core applications.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from backend.industrial_base.cohorts import _norm, classify
from backend.patents.flags import _DESCRIPTOR, _GENERIC, _prefix_eligible
from backend.patents.load import RAW, config, rows

log = logging.getLogger("patents.org_portfolios")
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "storage" / "ontology" / "org_patents.json"
FIRST_YEAR = 2010
RECENT = 5
TABLES = ["g_assignee_disambiguated", "pg_assignee_disambiguated", "g_applicant_not_disambiguated",
          "pg_applicant_not_disambiguated", "g_application", "pg_published_application", "g_patent", "g_cpc_at_issue",
          "pg_cpc_at_issue", "g_gov_interest_org", "pg_gov_interest_org"]
# Owner sources: (kind, table, id column, organization column, type column). Assignees, plus organization APPLICANTS:
# since the AIA (2012) the company is often named only as applicant on a published application (PatentsView
# assignee coverage of applications is about a third), so assignees alone leave most company applications unowned.
OWNER_SOURCES = [("g", "g_assignee_disambiguated", "patent_id", "disambig_assignee_organization", "assignee_type"),
                 ("p", "pg_assignee_disambiguated", "pgpub_id", "disambig_assignee_organization", "assignee_type"),
                 ("g", "g_applicant_not_disambiguated", "patent_id", "raw_applicant_organization", None),
                 ("p", "pg_applicant_not_disambiguated", "pgpub_id", "raw_applicant_organization", None)]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def org_id(name: str) -> str:
    """The graph id an owner name resolves to (same rule as backend/ontology/build.py Orgs.resolve)."""
    return f"org:{slug(classify(name).group)}"


def year(filed: str | None, issued: str | None) -> int | None:
    """Filing year, or None when it is not plausible (the release has typos such as 9176 and 1074): never after the
    grant or publication date."""
    f, i = (filed or "")[:4], (issued or "")[:4]
    if not f.isdigit():
        return None
    y = int(f)
    return y if 1790 <= y <= (int(i) if i.isdigit() else 2100) else None


def app_key(v: str | None) -> str | None:
    d = re.sub(r"\D", "", v or "")
    return d or None


def _graph_orgs() -> tuple[set[str], dict[str, str]]:
    """Graph organization ids, and the normalized names of the graph's company-like organizations (printed names
    that resolved by normalized name) that may prefix an owner name."""
    from backend.ontology.build import REPORT, SPECIFICS, build
    o = build(json.loads(REPORT.read_text(encoding="utf-8")), json.loads(SPECIFICS.read_text(encoding="utf-8")))
    ids, keys = set(), {}
    for e in o["entities"]:
        if e["type"] != "org":
            continue
        ids.add(e["id"])
        for a in e.get("aliases", []):
            if a["rule"] == "normalized_name":
                keys[_norm(a["name"])] = e["id"]
    return ids, keys


# Words an owner name may add after a graph name and still be the same firm: legal forms, IP-holding and
# research arms, and geography ("MICROSOFT TECHNOLOGY LICENSING", "KEYSIGHT TECHNOLOGIES SINGAPORE HOLDINGS PTE").
# Any other word ("AARDVARK MEDICAL", "GENERAL HOSPITAL SUPPLY", "URSA MAJOR MEDIA") marks a different firm.
_TAIL = set("""
CO CORP CORPORATION COMPANY INC INCORPORATED LLC LTD LIMITED UNLIMITED PTE PTY GMBH AG SA SAS SASU NV BV AB AS ASA
OY PLC LP LLP KG KK SRL SPA SE HOLDING HOLDINGS GROUP AND
TECHNOLOGY TECHNOLOGIES LICENSING DEVELOPMENT INTELLECTUAL PROPERTY IP INTERNATIONAL GLOBAL WORLDWIDE INNOVATION
INNOVATIONS RESEARCH LABORATORIES LABORATORY LABS ENGINEERING SYSTEMS SERVICES SOLUTIONS INDUSTRIES OPERATIONS
OPERATING ENTERPRISES MANUFACTURING MFG DEFENSE GOVERNMENT FEDERAL
USA US AMERICA AMERICAS NORTH EUROPE EUROPEAN DEUTSCHLAND GERMANY JAPAN UK CANADA SINGAPORE FRANCE ISRAEL KOREA
CHINA INDIA AUSTRALIA NETHERLANDS SWITZERLAND SWEDEN ITALIA ITALY SPAIN IRELAND ASIA PACIFIC
""".split())
# Where a legal name stops and a "doing business as" / state-of-incorporation phrase starts.
_TAIL_STOP = {"D", "DBA", "DOING", "A", "AN"}
# Single words too common to claim owners by prefix even when long.
_COMMON_WORD = {"INTEGRATION", "INTEGRATIONS"}


def prefix_eligible(key: str) -> bool:
    """A graph name may claim owner names it prefixes only if it is distinctive: the contractor prefix rule
    (patents.flags: 2+ words with a brand-like word), or one brand-like word of 8+ letters."""
    toks = key.split()
    if len(toks) == 1:
        return len(key) >= 8 and key not in _GENERIC and key not in _DESCRIPTOR and key not in _COMMON_WORD
    return _prefix_eligible(key)


def _same_firm_tail(prefix: list[str], tail: list[str]) -> bool:
    if prefix[-1] in ("FOUNDATION", "INSTITUTE") and tail[0] == "FOR":
        return True                    # "HENRY M JACKSON FOUNDATION FOR THE ADVANCEMENT OF MILITARY MEDICINE"
    for t in tail:
        if t in _TAIL_STOP:
            return True
        if t not in _TAIL:
            return False
    return True


def prefix_map(keys: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in keys.items() if prefix_eligible(k)}


def by_prefix(name: str, prefixes: dict[str, str]) -> str | None:
    """Graph org whose name is the longest proper word-prefix of the owner name: "HENRY M JACKSON FOUNDATION" for
    "The Henry M. Jackson Foundation for the Advancement of Military Medicine, Inc.". Owner names the cohort rules
    resolve (known firms, government, universities) are never re-routed."""
    o = classify(name)
    if o.cohort not in ("other",):
        return None
    toks = o.group.split()
    for i in range(len(toks) - 1, 0, -1):
        hit = prefixes.get(" ".join(toks[:i]))
        if hit:
            return hit if _same_firm_tail(toks[:i], toks[i:]) else None
    return None


def compute(orgs: set[str] | None = None, keys: dict[str, str] | None = None) -> dict:
    missing = [t for t in TABLES if not (RAW / f"{t}.tsv.zip").exists()]
    if missing:
        raise SystemExit(f"download first (patents-download --tables {' '.join(missing)})")
    if orgs is None:
        orgs, keys = _graph_orgs()
    prefixes = prefix_map(keys or {})
    cfg = config()
    dod_owner = re.compile("|".join(cfg["dod_owner_patterns"].values()), re.I)
    gov_types = {str(x) for x in cfg["us_government_assignee_types"]}
    core = tuple(cfg["defense_cpc_core"])
    dod_levels = set(cfg["dod_funding"]["level_one"])

    # 1. owners: document -> graph orgs (any assignee position)
    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    names: dict[str, Counter] = defaultdict(Counter)
    dod_owned: set[tuple[str, str]] = set()
    resolved: dict[str, str | None] = {}
    for kind, table, idcol, orgcol, typecol in OWNER_SOURCES:
        n = 0
        for r in rows(table):
            name = (r.get(orgcol) or "").strip()
            if not name:
                continue
            oid = resolved.get(name, "")
            if oid == "":
                oid = org_id(name)
                oid = resolved[name] = oid if oid in orgs else by_prefix(name, prefixes)
            typ = (r.get(typecol) or "").split(".")[0] if typecol else ""
            if dod_owner.search(name) and (typ in gov_types or (not typecol and oid == "org:us-government")):
                dod_owned.add((kind, r[idcol]))
            if oid:
                owners[(kind, r[idcol])].add(oid)
                names[oid][name] += 1
            n += 1
        log.info("%s: %d owner rows, %d documents matched so far", table, n, len(owners))

    # 2. application id, filing year and title of the matched documents
    doc: dict[tuple[str, str], list] = {}
    filed: dict[str, tuple[str | None, str]] = {}
    for r in rows("g_application"):
        if ("g", r["patent_id"]) in owners:
            filed[r["patent_id"]] = (app_key(r["application_id"]), r["filing_date"])
    for r in rows("g_patent"):
        k = ("g", r["patent_id"])
        if r["patent_id"] in filed and r.get("withdrawn") != "1":
            app, fd = filed[r["patent_id"]]
            doc[k] = [app, year(fd, r.get("patent_date")), r.get("patent_title") or ""]
    del filed
    for r in rows("pg_published_application"):
        k = ("p", r["pgpub_id"])
        if k in owners:
            doc[k] = [app_key(r.get("application_id")), year(r.get("filing_date"), r.get("published_date")),
                      r.get("application_title") or ""]

    # 3. defense-core flags
    core_docs: set[tuple[str, str]] = set(k for k in dod_owned if k in doc)
    funded: set[tuple[str, str]] = set()
    for kind, pre, idcol in (("g", "g_", "patent_id"), ("p", "pg_", "pgpub_id")):
        for r in rows(pre + "cpc_at_issue"):
            k = (kind, r[idcol])
            if k in doc and (r.get("cpc_group") or "").startswith(core):
                core_docs.add(k)
        for r in rows(pre + "gov_interest_org"):
            k = (kind, r[idcol])
            if k in doc and r.get("level_one") in dod_levels:
                funded.add(k)
    core_docs |= funded

    # 4. inventions per organization
    from backend.tech.specifics import catalog
    techs = [(t["key"], t["_rx"]) for t in catalog()["technologies"]]
    last = max((v[1] for v in doc.values() if v[1]), default=FIRST_YEAR)
    inv: dict[str, dict[str, dict]] = defaultdict(dict)    # org -> invention key -> facts
    for k, (app, fy, title) in doc.items():
        if not fy or fy < FIRST_YEAR:
            continue
        key = app or f"{k[0]}:{k[1]}"
        for oid in owners[k]:
            i = inv[oid].get(key)
            if i is None:
                i = inv[oid][key] = {"year": fy, "granted": False, "core": False, "funded": False, "title": title,
                                     "doc": k, "tech": set()}
            i["year"] = min(i["year"], fy)
            if k[0] == "g":
                i["granted"], i["doc"], i["title"] = True, k, title or i["title"]
            i["core"] |= k in core_docs
            i["funded"] |= k in funded
            if title:
                i["tech"] |= {tk for tk, rx in techs if rx.search(title)}

    out = {}
    for oid, d in inv.items():
        by_year = Counter(i["year"] for i in d.values())
        tech = Counter(t for i in d.values() for t in i["tech"])
        n = len(d)
        core_n = sum(i["core"] for i in d.values())
        recent = sorted(d.values(), key=lambda i: (i["year"], i["doc"][1]), reverse=True)[:RECENT]
        out[oid] = {
            "inventions": n, "granted": sum(i["granted"] for i in d.values()),
            "defense_core": core_n, "defense_core_share": round(100 * core_n / n, 1) if n else None,
            "dod_funded": sum(i["funded"] for i in d.values()),
            "by_year": [by_year.get(y, 0) for y in range(FIRST_YEAR, last + 1)],
            "first_filing_year": min(by_year) if by_year else None,
            "matched_names": [x for x, _ in names[oid].most_common(5)],
            "tech": dict(tech.most_common()),
            "recent": [{"kind": i["doc"][0], "doc_id": i["doc"][1], "title": i["title"][:160], "year": i["year"],
                        "defense_core": i["core"]} for i in recent],
        }
    return {"computed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "USPTO PatentsView final release (Zenodo, DOI 10.5281/zenodo.15783125), disambiguated owners",
            "years": [FIRST_YEAR, last], "method": __doc__.split("\n\n", 2)[2].strip(), "orgs": out}


def run(out: Path = OUT) -> dict:
    res = compute()
    out.write_text(json.dumps(res, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return {"written": str(out), "organizations": len(res["orgs"]), "years": res["years"]}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    print(run())
