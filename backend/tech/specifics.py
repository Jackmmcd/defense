"""Specific technologies (config/tech_specifics.yaml): contract value by year, patent surge, and new entrants.

For each technology, keyword rules are applied to DoD contract announcements (description + program name) and to
defense-core published patent applications (title + abstract). Results are computed for every technology at once
and saved to storage/tech/specifics.json (the API reads that snapshot; recompute with
`python -m backend.tech.specifics`).

Definitions
- Contract value: announced value counted once per award (award_actions.counted_value, restatements excluded),
  by announcement year. A company's value counts awards it won alone; shared awards are counted, not valued.
- Patents: defense-core published applications (DoD-funded OR DoD-owned OR military CPC class), by filing year.
- Surge: change in patent applications between the two latest complete five-year filing windows.
- New entrant: a company (not government or university) whose first award or patent application in this
  technology is in NEW_SINCE or later.
"""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import COHORT_LABEL, classify
from backend.patents.holders import HOLDER_COLS, HOLDER_JOIN, government_name
from backend.tech import analytics as ta
from backend.tech import taxonomy as tx

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "tech_specifics.yaml"
SNAPSHOT = ROOT / "storage" / "tech" / "specifics.json"
NEW_SINCE = 2021
CONTRACT_START = 2016
PATENT_START = 2010
MIN_BASE = 5


@lru_cache(maxsize=1)
def catalog() -> dict:
    c = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    for t in c["technologies"]:
        t["_rx"] = re.compile(t["rx"], re.I)
    return c


_SUFFIX = re.compile(r"\b(the|inc|incorporated|llc|l l c|corp|corporation|co|company|ltd|limited|lp|llp|plc|gmbh|ag|sa|nv|bv|pllc)\b")
_NOT_COMPANY = re.compile(r"\b(department of|air force|army|navy|marine corps|corps of engineers|national guard|agency|"
                          r"administration|laboratory|university|institute of technology|government|county|city of|state of|"
                          r"construction|constructors|contracting|builders|general contractor|joint venture|jv)\b|^(a|an|the)\s", re.I)


def norm(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and "))
    return re.sub(r"\s+", " ", _SUFFIX.sub(" ", s)).strip()


def _companyish(name: str) -> bool:
    return 2 < len(name) <= 70 and not name[:1].islower() and not _NOT_COMPANY.search(name)


def _growth(recent: float, prior: float) -> float | None:
    return round(100.0 * (recent - prior) / prior, 1) if prior and prior >= MIN_BASE else None


def _in(y: int | None, w: list[int]) -> bool:
    return y is not None and w[0] <= y <= w[1]


def _awards(db: Session) -> list[dict]:
    rows = db.execute(text(f"""
        select a.id, a.announcement_date, extract(year from a.announcement_date)::int y,
               coalesce(a.description, '') description, coalesce(a.program_name, '') program, coalesce(a.raw_text, '') raw,
               coalesce(a.counted_value, 0)::float value, coalesce(a.company_count, 1) company_count
        from award_actions a where {ta.AWARD_FILTER}""")).mappings().all()
    comp = defaultdict(list)
    names = defaultdict(set)   # every name the awardees appear under, removed from the text before matching
    for r in db.execute(text("""
            select ac.award_action_id, coalesce(pc.id, c.id) gid, coalesce(pc.canonical_name, c.canonical_name) name,
                   ac.published_name, c.canonical_name own_name
            from award_companies ac left join companies c on c.id = ac.company_id
            left join companies pc on pc.id = c.parent_company_id""")).mappings():
        if r["gid"]:
            comp[r["award_action_id"]].append((r["gid"], r["name"]))
        names[r["award_action_id"]].update(n for n in (r["published_name"], r["own_name"], r["name"]) if n and len(n) > 2)
    out = []
    for r in rows:
        d = dict(r)
        body = f"{d.pop('raw')} {d['description']} {d['program']}"
        for n in sorted(names.get(d["id"], ()), key=len, reverse=True):
            body = re.sub(re.escape(n), " ", body, flags=re.I)
        d["text"] = body
        d["companies"] = comp.get(d["id"], [])
        out.append(d)
    return out


def owner_key(group_company_id: int | None, group_company_name: str | None, first_assignee: str | None,
              owner_type: str | None) -> tuple[str | None, str | None]:
    """(key, display name) of a patent's holder. Contractor-matched owners use the company group ("c<id>").
    Government owners are keyed by the service, not the spelling ("The United States of America, as represented by
    the Secretary of the Navy" and "The Government of the United States of America, ..." are one holder); the
    printed name is kept for display and for the cohort rules. Everyone else: the normalized name."""
    if group_company_id:
        return f"c{group_company_id}", group_company_name
    if not first_assignee:
        return None, None
    base = government_name(first_assignee) if owner_type == "government" else first_assignee
    return "n:" + norm(base), first_assignee


def _patents(db: Session) -> list[dict]:
    rows = db.execute(text(f"""
        select f.doc_id, f.filing_year y, coalesce(d.title, '') title, coalesce(ab.abstract, '') abstract,
               f.first_assignee_name, f.owner_type, {HOLDER_COLS}
        from patents.doc_flags f join patents.documents d using (kind, doc_id)
        left join patents.abstracts ab on ab.kind = f.kind and ab.doc_id = f.doc_id
        {HOLDER_JOIN}
        where f.kind = 'p' and (f.dod_funded or f.dod_owned or f.defense_cpc_core) and f.filing_year >= :s"""),
        {"s": PATENT_START}).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["text"] = f"{d['title']} {d['abstract']}"
        d["key"], d["name"] = owner_key(d["group_company_id"], d["group_company_name"], d["first_assignee_name"],
                                        d["owner_type"])
        del d["abstract"]
        out.append(d)
    return out


def _one(t: dict, awards: list[dict], patents: list[dict], w: dict, area_names: dict) -> dict:
    rx = t["_rx"]
    cw, pw = (w["contract_recent"], w["contract_prior"]), (w["patent_recent"], w["patent_prior"])
    a_hits = [a for a in awards if rx.search(a["text"])]
    p_hits = [p for p in patents if rx.search(p["text"])]

    cy = defaultdict(lambda: {"awards": 0, "value": 0.0})
    for a in a_hits:
        cy[a["y"]]["awards"] += 1
        cy[a["y"]]["value"] += a["value"]
    py = defaultdict(int)
    for p in p_hits:
        if p["y"]:
            py[p["y"]] += 1
    last = max([a["y"] for a in awards] + [w["contract_last_full_year"]])
    years_contract = [{"y": y, "awards": cy[y]["awards"], "value": round(cy[y]["value"])} for y in range(CONTRACT_START, last + 1)]
    plast = max([p["y"] for p in patents if p["y"]] + [w["patent_complete_through"]])
    years_patent = [{"y": y, "n": py[y], "complete": y <= w["patent_complete_through"]} for y in range(PATENT_START, plast + 1)]

    # companies
    co: dict[str, dict] = {}

    def get(key: str, name: str) -> dict:
        if key not in co:
            co[key] = {"key": key, "company_id": int(key[1:]) if key.startswith("c") else None, "name": name,
                       "first_award": None, "first_patent": None, "awards": 0, "awards_recent": 0, "value": 0.0,
                       "value_recent": 0.0, "patents": 0, "patents_recent": 0, "awards_sole": 0, "_aw": [], "_pt": []}
        return co[key]

    for a in a_hits:
        for gid, name in a["companies"]:
            c = get(f"c{gid}", name)
            c["first_award"] = a["y"] if c["first_award"] is None else min(c["first_award"], a["y"])
            c["awards"] += 1
            recent = _in(a["y"], cw[0]) or a["y"] > cw[0][1]
            c["awards_recent"] += recent
            c["_aw"].append(a)
            if a["company_count"] <= 1:
                c["awards_sole"] += 1
                c["value"] += a["value"]
                if recent:
                    c["value_recent"] += a["value"]
    by_norm = {norm(c["name"]): k for k, c in co.items()}
    # Contractor-matched patents first, so an unmatched spelling of the same firm ("n:" key) joins the contractor's
    # row whatever order the documents come in; otherwise it would only join if a matched patent came before it.
    for p in p_hits:
        if p["key"] and p["key"].startswith("c"):
            by_norm.setdefault(norm(p["name"]), p["key"])
    for p in p_hits:
        if not p["key"] or not p["y"]:
            continue
        key = p["key"]
        if key.startswith("n:"):
            key = by_norm.get(key[2:], key)
        c = get(key, p["name"])
        by_norm.setdefault(norm(c["name"]), key)
        c["first_patent"] = p["y"] if c["first_patent"] is None else min(c["first_patent"], p["y"])
        c["patents"] += 1
        c["patents_recent"] += p["y"] >= pw[0][0]
        c["_pt"].append(p)

    rows = []
    for c in co.values():
        org = classify(c["name"])
        c["cohort"] = org.cohort
        firsts = [y for y in (c["first_award"], c["first_patent"]) if y]
        c["first_seen"] = min(firsts) if firsts else None
        c["new"] = bool(c["first_seen"] and c["first_seen"] >= NEW_SINCE and _companyish(c["name"])
                        and org.cohort not in ("government", "university", "traditional"))
        c["value"], c["value_recent"] = round(c["value"]), round(c["value_recent"])
        rows.append(c)

    def activity(c):  # rank: recent money, then recent patents
        return (c["value_recent"], c["awards_recent"], c["patents_recent"], c["value"])

    new = sorted([c for c in rows if c["new"]], key=activity, reverse=True)
    leaders = sorted([c for c in rows if c["cohort"] != "government" and _companyish(c["name"])], key=activity, reverse=True)
    inventors = sorted([c for c in rows if c["patents_recent"]], key=lambda c: (c["patents_recent"], c["patents"]), reverse=True)

    # Source records behind each listed company's figures (supplier shortlist): largest matched awards, latest
    # matched patent applications. Keyword matches: evidence of activity in the technology, not of qualification.
    for c in new[:20] + leaders[:12] + inventors[:10]:
        if "evidence_awards" not in c:
            c["evidence_awards"] = [{"id": a["id"], "date": a["announcement_date"].isoformat(), "value": round(a["value"]),
                                     "shared": a["company_count"] > 1, "what": (a["description"] or a["program"])[:160]}
                                    for a in sorted(c["_aw"], key=lambda a: a["value"], reverse=True)[:3]]
            c["evidence_patents"] = [{"doc_id": p["doc_id"], "year": p["y"], "title": p["title"][:160]}
                                     for p in sorted(c["_pt"], key=lambda p: p["y"], reverse=True)[:3]]
    for c in rows:
        c.pop("_aw", None), c.pop("_pt", None)

    v_r = sum(r["value"] for r in years_contract if _in(r["y"], cw[0]))
    v_p = sum(r["value"] for r in years_contract if _in(r["y"], cw[1]))
    n_r = sum(r["awards"] for r in years_contract if _in(r["y"], cw[0]))
    n_p = sum(r["awards"] for r in years_contract if _in(r["y"], cw[1]))
    p_r = sum(r["n"] for r in years_patent if _in(r["y"], pw[0]))
    p_p = sum(r["n"] for r in years_patent if _in(r["y"], pw[1]))
    by_cohort_recent = defaultdict(float)
    for c in rows:
        by_cohort_recent[c["cohort"]] += c["value_recent"]
    tot_cohort = sum(by_cohort_recent.values())
    recent_awards = sorted(a_hits, key=lambda a: (a["announcement_date"], a["value"]), reverse=True)[:6]
    return {
        "key": t["key"], "name": t["name"], "syn": t.get("syn", ""), "area": t["area"], "area_name": area_names.get(t["area"], t["area"]),
        "years_contract": years_contract, "years_patent": years_patent,
        "summary": {
            "value_recent": round(v_r), "value_prior": round(v_p), "value_growth": _growth(v_r, v_p) if v_p > 0 and n_p >= 3 else None,
            "awards_recent": n_r, "awards_prior": n_p, "awards_growth": _growth(n_r, n_p),
            "patents_recent": p_r, "patents_prior": p_p, "patent_surge": _growth(p_r, p_p),
            "new_entrants": len(new), "companies": len(rows),
            "new_entrant_value_share": round(100 * sum(c["value_recent"] for c in new) / tot_cohort, 1) if tot_cohort else None,
            "cohort_value_share": {k: round(100 * v / tot_cohort, 1) for k, v in by_cohort_recent.items() if v} if tot_cohort else {},
            "top_new": [c["name"] for c in new[:3]],
        },
        "new_entrants": new[:20], "leaders": leaders[:12], "inventors": inventors[:10],
        "recent_awards": [{"id": a["id"], "date": a["announcement_date"].isoformat(), "what": a["description"][:220], "value": round(a["value"]),
                           "companies": [n for _, n in a["companies"]][:3]} for a in recent_awards],
    }


def compute(db: Session) -> dict:
    t0 = time.time()
    w = ta.windows(db, "p", "filing")
    awards, patents = _awards(db), _patents(db)
    area_names = tx.area_names()
    techs = [_one(t, awards, patents, w, area_names) for t in catalog()["technologies"]]
    techs = [t for t in techs if sum(r["awards"] for r in t["years_contract"]) + sum(r["n"] for r in t["years_patent"]) >= 5]
    return {"computed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "version": catalog()["version"],
            "windows": w, "new_since": NEW_SINCE, "cohort_labels": COHORT_LABEL, "seconds": round(time.time() - t0, 1),
            "method": [
                "Each technology is a keyword rule (config/tech_specifics.yaml) applied to DoD contract announcements (description and "
                "program name) and to defense-core published patent applications (title and abstract).",
                "Contract value is the announced value counted once per award, by announcement year; it is a ceiling, not spending. "
                "A company's value counts awards it won alone.",
                f"Patent surge compares applications filed {w['patent_recent'][0]}-{w['patent_recent'][1]} with {w['patent_prior'][0]}-{w['patent_prior'][1]}; "
                "later filing years are incomplete because applications publish 18 months after filing.",
                f"A new entrant is a company (not a traditional prime, government or university) whose first award or patent application "
                f"in the technology is in {NEW_SINCE} or later.",
            ],
            "technologies": techs}


def save(db: Session) -> dict:
    out = compute(db)
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    return out


@lru_cache(maxsize=1)
def _read(mtime: float) -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def _load() -> dict | None:
    return _read(SNAPSHOT.stat().st_mtime) if SNAPSHOT.exists() else None


def snapshot(db: Session) -> dict:
    return _load() or save(db)


def index(db: Session) -> dict:
    s = snapshot(db)
    return {"computed_at": s["computed_at"], "windows": s["windows"], "new_since": s["new_since"], "method": s["method"],
            "cohort_labels": s["cohort_labels"],
            "technologies": [{"key": t["key"], "name": t["name"], "syn": t["syn"], "area": t["area"], "area_name": t["area_name"],
                              "summary": t["summary"]} for t in s["technologies"]]}


def detail(db: Session, key: str) -> dict | None:
    s = snapshot(db)
    return next((t for t in s["technologies"] if t["key"] == key), None)


if __name__ == "__main__":
    from backend.db import SessionLocal

    with SessionLocal() as session:
        res = save(session)
    print(f"{len(res['technologies'])} technologies in {res['seconds']}s -> {SNAPSHOT}")
    for t in sorted(res["technologies"], key=lambda t: -(t["summary"]["patent_surge"] or -999)):
        s = t["summary"]
        print(f"  {t['name'][:40]:40} awards {s['awards_prior']:>4}->{s['awards_recent']:<4} value {s['value_growth']}%  "
              f"patents {s['patents_prior']:>4}->{s['patents_recent']:<4} surge {s['patent_surge']}%  new {s['new_entrants']}  {s['top_new'][:2]}")
