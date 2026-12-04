"""The site's answer, computed from the patent data.

Question: what are defense patents for, which military branches drive them, and which specific technologies are
rising?

  1. purpose    What defense patents are for: every patent in one purpose (config/patent_purposes.yaml, from its
                primary CPC code), with the share of each and how it shifted.
  2. branches   How DoD-funded patents are spread across the branches (Army, Navy, Air Force, DARPA, other
                components), how that shifted, and what each branch funds.
  3. specifics  The specific technologies (CPC subgroups, one per family) gaining and losing the most.

Every sentence is generated from the numbers. Fixed choices keep it comparable: published US patent applications in
the "defense (core)" definition, counted by publication year; the last five complete years against the five before;
the current year shown to date and never used in a comparison.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.patents import analytics as pa

KIND, BASIS, SCOPE = "p", "issue", "defense_core"
MIN_BASE = 25           # specific technologies need at least this many patents in the earlier window
PURPOSES = Path(__file__).resolve().parents[2] / "config" / "patent_purposes.yaml"
CPC_LABELS = Path(__file__).resolve().parents[2] / "config" / "cpc_labels.yaml"
MAIN_BRANCHES = ["Army", "Navy", "Air Force", "DARPA"]
SHORT_COMPONENT = {
    "Defense Advanced Research Projects Agency": "DARPA", "Department of Defense": "DoD (unspecified)",
    "Defense Threat Reduction Agency": "DTRA", "Missile Defense Agency": "MDA", "National Security Agency": "NSA",
    "Defense Health Agency": "Defense Health Agency", "Special Operations Command": "SOCOM",
    "National Reconnaissance Office": "NRO", "United States Transportation Command": "TRANSCOM",
}
_CACHE: dict = {}
CACHE_SECONDS = 3600


def _pct(new: float, old: float) -> float | None:
    return round(100 * (new - old) / old, 1) if old else None


def _signed(p: float | None) -> str:
    return "n/a" if p is None else f"{'+' if p >= 0 else ''}{p:.0f}%"


def _pts(p: float) -> str:
    return f"{'+' if p >= 0 else ''}{p:.1f} pts"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b')}"


def _lc(name: str) -> str:
    """Lower-case a name for mid-sentence use, keeping acronyms ('Computing and AI' -> 'computing and AI')."""
    def keep(w: str) -> bool:
        head = w.split("-")[0].strip("()")
        return len(head) > 1 and head.isupper()
    return " ".join(w if keep(w) else w.lower() for w in name.split(" "))


def _lst(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ------------------------------------------------------------------------------------------------ purposes ---
@lru_cache(maxsize=1)
def _purpose_rules() -> tuple[list[tuple[str, str]], dict[str, str]]:
    cfg = yaml.safe_load(PURPOSES.read_text(encoding="utf-8"))["purposes"]
    rules = sorted(((p.replace(" ", ""), key) for key, v in cfg.items() for p in v["cpc"]), key=lambda r: -len(r[0]))
    return rules, {k: v["name"] for k, v in cfg.items()} | {"other": "Other"}


def purpose_of(cpc: str | None) -> str:
    if not cpc:
        return "other"
    code = cpc.replace(" ", "")
    return next((key for prefix, key in _purpose_rules()[0] if code.startswith(prefix)), "other")


def _windows(session: Session) -> dict:
    cov = pa.coverage(session)
    end = cov["complete_through"][(KIND, BASIS)]
    data_end = cov["data_end"][KIND]
    partial = end + 1 if date.fromisoformat(data_end).year > end else None
    return {"prior": (end - 9, end - 5), "recent": (end - 4, end), "end": end, "partial": partial, "data_end": data_end}


def _label(w: tuple[int, int]) -> str:
    return f"{w[0]}-{w[1]}"


def _docs(session: Session, w: dict) -> list[dict]:
    """One row per defense application in the comparison years (plus the current year to date)."""
    last = w["partial"] or w["end"]
    return [dict(r._mapping) for r in session.execute(text(f"""
        SELECT f.doc_id, f.issue_year AS year, f.dod_funded, f.dod_components, c.cpc_group
        FROM patents.doc_flags f LEFT JOIN patents.cpc_first c ON c.kind = f.kind AND c.doc_id = f.doc_id
        WHERE f.kind = :k AND {pa.SCOPES[SCOPE]} AND f.issue_year BETWEEN :s AND :e"""),
        {"k": KIND, "s": w["prior"][0], "e": last})]


def _in(year: int, win: tuple[int, int]) -> bool:
    return win[0] <= year <= win[1]


# --------------------------------------------------------------------------------------------------- step 1 ---
def purpose(docs: list[dict], w: dict) -> dict:
    names = _purpose_rules()[1]
    counts = {k: Counter() for k in ("prior", "recent", "partial")}
    for d in docs:
        p = purpose_of(d["cpc_group"])
        for k in ("prior", "recent"):
            if _in(d["year"], w[k]):
                counts[k][p] += 1
        if w["partial"] and d["year"] == w["partial"]:
            counts["partial"][p] += 1
    tot = {k: sum(c.values()) or 1 for k, c in counts.items()}
    rows = []
    for key, name in names.items():
        r, p = counts["recent"][key], counts["prior"][key]
        if not r and not p:
            continue
        rows.append({"key": key, "purpose": name, "recent": r, "prior": p,
                     "share": round(100 * r / tot["recent"], 1), "prior_share": round(100 * p / tot["prior"], 1),
                     "partial_share": round(100 * counts["partial"][key] / tot["partial"], 1) if w["partial"] else None})
    for r in rows:
        r["change_pts"] = round(r["share"] - r["prior_share"], 1)
    rows.sort(key=lambda r: (r["key"] == "other", -r["share"]))
    ranked = [r for r in rows if r["key"] != "other"]
    top = ranked[:3]
    up = sorted((r for r in ranked if r["change_pts"] >= 0.5), key=lambda r: -r["change_pts"])[:3]
    down = sorted((r for r in ranked if r["change_pts"] <= -0.5), key=lambda r: r["change_pts"])[:3]
    rec, pri = _label(w["recent"]), _label(w["prior"])
    def share_txt(r):
        return "%s (%.0f%%)" % (_lc(r["purpose"]), r["share"])

    def move_txt(r):
        return "%s (%s)" % (_lc(r["purpose"]), _pts(r["change_pts"]))
    answer = f"Most defense patents are for {_lst([share_txt(r) for r in top])} of applications published {rec}."
    if up:
        answer += f" Compared with {pri}, the purposes gaining share are {_lst([move_txt(r) for r in up])}"
        answer += f"; {_lst([move_txt(r) for r in down])} lost the most." if down else "."
    return {"answer": answer, "rows": rows, "windows": {"prior": pri, "recent": rec}}


# --------------------------------------------------------------------------------------------------- step 2 ---
def _branch(component: str) -> str:
    short = SHORT_COMPONENT.get(component, component)
    return short if short in MAIN_BRANCHES else "Other DoD"


def _contract_dollars(session: Session, w: dict) -> dict:
    """Announced DoD contract value per branch (buying organization), per window, and what each branch buys
    (announcement category). Counting policy of the contracts data: published, corrections and superseded
    records excluded, collective ceilings once."""
    from backend.api.analytics_service import COUNTED
    rows = session.execute(text(f"""
        SELECT ag.canonical_name AS agency, coalesce(c.name, 'Other / Unclassified') AS category,
               extract(year FROM a.announcement_date)::int AS year, sum(a.counted_value) AS value
        FROM award_actions a LEFT JOIN agencies ag ON ag.id = a.agency_id LEFT JOIN categories c ON c.id = a.category_id
        WHERE {COUNTED} AND extract(year FROM a.announcement_date) BETWEEN :s AND :e
        GROUP BY 1, 2, 3"""), {"s": w["prior"][0], "e": w["end"]}).all()
    win = {"prior": Counter(), "recent": Counter()}
    buys: dict[str, Counter] = defaultdict(Counter)
    for agency, category, year, value in rows:
        b = _agency_branch(agency)
        v = float(value or 0)
        for k in ("prior", "recent"):
            if _in(year, w[k]):
                win[k][b] += v
        if _in(year, w["recent"]):
            buys[b][category] += v
    return {"win": win, "buys": buys}


def _agency_branch(agency: str | None) -> str:
    a = (agency or "").lower()
    if a == "army":
        return "Army"
    if a in ("navy", "marine corps"):
        return "Navy"
    if a in ("air force", "space force"):
        return "Air Force"
    if a.startswith("defense advanced research project"):
        return "DARPA"
    return "Other DoD"


def _usd(v: float) -> str:
    return f"${v / 1e12:.1f}T" if v >= 1e12 else f"${v / 1e9:.0f}B" if v >= 1e9 else f"${v / 1e6:.0f}M"


def branches(docs: list[dict], w: dict, dollars: dict | None = None) -> dict:
    names = _purpose_rules()[1]
    win = {"prior": Counter(), "recent": Counter()}
    detail = {"prior": Counter(), "recent": Counter()}          # every component, for the fastest-growing small one
    by_year: dict[int, Counter] = defaultdict(Counter)
    focus: dict[str, Counter] = defaultdict(Counter)
    funded = {"prior": 0, "recent": 0}
    total = {"prior": 0, "recent": 0}
    for d in docs:
        for k in ("prior", "recent"):
            if _in(d["year"], w[k]):
                total[k] += 1
                funded[k] += bool(d["dod_funded"])
        if not d["dod_funded"]:
            continue
        for comp in set(d["dod_components"] or []):
            b = _branch(comp)
            by_year[d["year"]][b] += 1
            for k in ("prior", "recent"):
                if _in(d["year"], w[k]):
                    win[k][b] += 1
                    detail[k][SHORT_COMPONENT.get(comp, comp)] += 1
            if _in(d["year"], w["recent"]):
                focus[b][purpose_of(d["cpc_group"])] += 1
    order = MAIN_BRANCHES + ["Other DoD"]
    tot = {k: sum(c.values()) or 1 for k, c in win.items()}
    dollars = dollars or {"win": {"prior": Counter(), "recent": Counter()}, "buys": {}}
    dtot = {k: sum(c.values()) or 1 for k, c in dollars["win"].items()}
    rows = []
    for b in order:
        r, p = win["recent"][b], win["prior"][b]
        f = focus[b]
        fsum = sum(f.values()) or 1
        dv, dp = dollars["win"]["recent"][b], dollars["win"]["prior"][b]
        buys = dollars["buys"].get(b, Counter())
        bsum = sum(buys.values()) or 1
        rows.append({"branch": b, "recent": r, "prior": p, "growth_pct": _pct(r, p),
                     "share": round(100 * r / tot["recent"], 1), "prior_share": round(100 * p / tot["prior"], 1),
                     "focus": [{"purpose": names[k], "share": round(100 * n / fsum)} for k, n in f.most_common()
                               if k != "other"][:3],
                     "contract_value": round(dv), "contract_prior_value": round(dp),
                     "contract_share": round(100 * dv / dtot["recent"], 1),
                     "contract_prior_share": round(100 * dp / dtot["prior"], 1),
                     "buys": [{"category": c, "share": round(100 * v / bsum)} for c, v in buys.most_common()
                              if c != "Other / Unclassified"][:3]})
    years = sorted(y for y in by_year if y <= w["end"])
    series = [{"year": y, **{b: round(100 * by_year[y][b] / (sum(by_year[y].values()) or 1), 1) for b in order}}
              for y in years]
    main = [r for r in rows if r["branch"] in MAIN_BRANCHES]
    lead = max(main, key=lambda r: r["share"])
    gain = max(main, key=lambda r: r["share"] - r["prior_share"])
    loss = min(main, key=lambda r: r["share"] - r["prior_share"])
    rec, pri = _label(w["recent"]), _label(w["prior"])
    fs = {k: round(100 * funded[k] / (total[k] or 1)) for k in funded}
    answer = (f"{fs['recent']}% of defense applications published {rec} came from DoD-funded research "
              f"({fs['prior']}% in {pri}). {lead['branch']} funds the largest share ({lead['share']:.0f}%). ")
    if loss["share"] - loss["prior_share"] <= -1:
        answer += (f"{loss['branch']} lost the most ground, from {loss['prior_share']:.0f}% to {loss['share']:.0f}% "
                   f"({_signed(loss['growth_pct'])} patents)")
        answer += (f", while {gain['branch']} rose from {gain['prior_share']:.0f}% to {gain['share']:.0f}%. "
                   if gain["share"] - gain["prior_share"] >= 1 else ". ")
    risers = [(c, n, detail["prior"][c]) for c, n in detail["recent"].items()
              if _branch_key(c) == "Other DoD" and c != "DoD (unspecified)" and n >= 30 and detail["prior"][c] and n >= 2 * detail["prior"][c]]
    if risers:
        c, n, p = max(risers, key=lambda x: x[1] / x[2])
        answer += f"Among smaller funders, {c} grew fastest, from {p} to {n} patents. "
    focus_txt = [f"{r['branch']} on {_lc(r['focus'][0]['purpose'])}" for r in main if r["focus"]]
    if focus_txt:
        answer += f"Each branch's largest patent focus: {_lst(focus_txt)}. "
    if any(r["contract_value"] for r in rows):
        top_d = max(main, key=lambda r: r["contract_value"])
        gap = max(main, key=lambda r: r["share"] - r["contract_share"])
        answer += (f"Contract dollars tell a different story: {top_d['branch']} awarded the most announced contract "
                   f"value in {rec} ({_usd(top_d['contract_value'])}, {top_d['contract_share']:.0f}% of DoD's)")
        answer += (f", while {gap['branch']} funds {gap['share']:.0f}% of DoD-funded patents with "
                   f"{gap['contract_share']:.1f}% of contract dollars." if gap["share"] - gap["contract_share"] >= 5 else ".")
    return {"answer": answer.strip(), "rows": rows, "series": series, "order": order,
            "funded_share": fs, "windows": {"prior": pri, "recent": rec}}


def _branch_key(short: str) -> str:
    return short if short in MAIN_BRANCHES else "Other DoD"


# --------------------------------------------------------------------------------------------------- step 3 ---
_SEG = re.compile(r"(?<=\S)-(?=[A-Z])|\s+-\s*(?=[A-Za-z])")
_GENERIC_HEAD = re.compile(r"^(?:arrangements|means|devices?|apparatus|methods?|processes|systems?)(?: or \w+)? for ", re.I)


def _clean(seg: str) -> str:
    seg = re.split(r",\s*(?:i\.e\.|e\.g\.)|;|\s\[|\s\(", seg)[0]
    return seg.strip(" ,.-")


@lru_cache(maxsize=1)
def _label_overrides() -> dict[str, str]:
    return (yaml.safe_load(CPC_LABELS.read_text(encoding="utf-8")) or {}).get("labels") or {} if CPC_LABELS.exists() else {}


def cpc_label(title: str | None, code: str) -> str:
    """A short name from a CPC title, which spells out the whole hierarchy ('Computing arrangements based on
    biological models-Neural networks-Architecture-Activation functions'): the family plus the specific leaf,
    e.g. 'Neural networks: activation functions'."""
    if code in _label_overrides():
        return _label_overrides()[code]
    if not title:
        return code
    segs = [c for c in (_clean(x) for x in _SEG.split(title)) if c]
    if not segs:
        return code
    head = segs[0]
    if head.lower().startswith("computing arrangements") and len(segs) >= 3:
        head = segs[1]                                   # 'Neural networks', 'Quantum computing' sit one level down
    head = _GENERIC_HEAD.sub("", head)
    head = head[0].upper() + head[1:]
    leaf = segs[-1]
    if len(segs) == 1 or leaf == head:
        label = head
    else:
        label = f"{head}: {leaf[0].lower() + leaf[1:] if not leaf[:2].isupper() else leaf}"
    return label if len(label) <= 80 else label[:77].rsplit(" ", 1)[0] + "…"


def _is_index_code(code: str) -> bool:
    """CPC indexing schemes (main group 2000+, e.g. G06T2207/20084) tag aspects, not technologies."""
    m = re.match(r"[A-H]\d\d[A-Z](\d+)/", code)
    return bool(m and int(m.group(1)) >= 2000)


def _titles(session: Session, codes: list[str]) -> dict[str, str]:
    """Title for each code, falling back to the nearest titled parent (C12N9/226 -> C12N9/22 -> C12N9/00)."""
    cands = {}
    for c in codes:
        main, _, sub = c.partition("/")
        chain = [c] + [f"{main}/{sub[:i]}" for i in range(len(sub) - 1, 0, -1)] + [f"{main}/00"]
        cands[c] = chain
    allc = sorted({x for ch in cands.values() for x in ch})
    found = dict(session.execute(text("SELECT code, title FROM patents.cpc_titles WHERE level = 'group' AND code = ANY(:c)"),
                                 {"c": allc}).all())
    return {c: next((found[x] for x in ch if x in found), None) for c, ch in cands.items()}


def specifics(session: Session, w: dict, limit: int = 10) -> dict:
    (p0, p1), (r0, r1) = w["prior"], w["recent"]
    rows = [dict(r._mapping) for r in session.execute(text(f"""
        SELECT c.cpc_group AS code,
               count(DISTINCT f.doc_id) FILTER (WHERE f.issue_year BETWEEN :r0 AND :r1) AS recent,
               count(DISTINCT f.doc_id) FILTER (WHERE f.issue_year BETWEEN :p0 AND :p1) AS prior
        FROM patents.doc_flags f JOIN tech.patent_cpc c ON c.kind = f.kind AND c.doc_id = f.doc_id
        WHERE f.kind = :k AND {pa.SCOPES[SCOPE]} AND f.issue_year BETWEEN :p0 AND :r1 AND c.cpc_group !~ '^Y'
        GROUP BY 1 HAVING count(DISTINCT f.doc_id) FILTER (WHERE f.issue_year BETWEEN :p0 AND :p1) >= :mb"""),
        {"k": KIND, "p0": p0, "p1": p1, "r0": r0, "r1": r1, "mb": MIN_BASE})]
    rows = [r for r in rows if not _is_index_code(r["code"])]
    titles = _titles(session, [r["code"] for r in rows])
    for r in rows:
        r["growth_pct"] = _pct(r["recent"], r["prior"])
        r["title"] = titles.get(r["code"])
        r["label"] = cpc_label(r["title"], r["code"])

    def diverse(items, n):
        """One per CPC main group, at most two per subclass, no repeated label."""
        groups, subclasses, labels, out = set(), Counter(), set(), []
        for r in items:
            g, sc = r["code"].split("/")[0], r["code"][:4]
            if g in groups or subclasses[sc] >= 2 or r["label"] in labels:
                continue
            groups.add(g)
            subclasses[sc] += 1
            labels.add(r["label"])
            out.append(r)
            if len(out) == n:
                break
        return out
    keep = ("code", "label", "title", "recent", "prior", "growth_pct")
    rising = [{k: r[k] for k in keep} for r in diverse(sorted(rows, key=lambda r: -(r["growth_pct"] or 0)), limit)]
    falling = [{k: r[k] for k in keep} for r in diverse(sorted((r for r in rows if r["prior"] >= 2 * MIN_BASE),
                                                               key=lambda r: r["growth_pct"] or 0), 5)
               if (r["growth_pct"] or 0) < 0]
    rec, pri = _label(w["recent"]), _label(w["prior"])

    def tech_txt(r):
        return "%s (%s)" % (_lc(r["label"]), _signed(r["growth_pct"]))
    answer = (f"Looking past broad labels, the specific technologies gaining fastest ({pri} to {rec}) are "
              f"{_lst([tech_txt(r) for r in rising[:5]])}.")
    if falling:
        answer += f" Shrinking most: {_lst([tech_txt(r) for r in falling[:3]])}."
    return {"answer": answer, "rising": rising, "falling": falling, "min_base": MIN_BASE,
            "windows": {"prior": pri, "recent": rec}}


# ---------------------------------------------------------------------------------------------------- story ---
def story(session: Session, fresh: bool = False) -> dict:
    w = _windows(session)
    key = (w["data_end"], KIND)
    hit = _CACHE.get(key)
    if hit and not fresh and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    docs = _docs(session, w)
    out = {
        "question": "What are defense patents for, which military branches drive them, and which specific "
                    "technologies are rising?",
        "basis": {"documents": "published US patent applications", "year": "publication year",
                  "windows": {"prior": _label(w["prior"]), "recent": _label(w["recent"])},
                  "complete_through": w["end"], "partial_year": w["partial"], "data_end": w["data_end"],
                  "partial_label": f"{w['partial']} to {_day(w['data_end'])}" if w["partial"] else None,
                  "documents_counted": sum(1 for d in docs if w["prior"][0] <= d["year"] <= w["end"]),
                  "definition_text": pa.METHODOLOGY["definitions"][SCOPE]},
        "purpose": purpose(docs, w),
        "branches": branches(docs, w, _contract_dollars(session, w)),
        "specifics": specifics(session, w),
        "caveats": [
            f"Published US patent applications in the defense (core) definition, counted by publication year "
            f"(about 18 months after filing). {_label(w['recent'])} is compared with {_label(w['prior'])}"
            + (f"; {w['partial']} is shown to {_day(w['data_end'])} and never used in a comparison." if w["partial"] else "."),
            "Purpose comes from each patent's primary patent class (config/patent_purposes.yaml), so every patent "
            "counts once. Specific technologies use every class a patent carries, one row per class family, and "
            f"need at least {MIN_BASE} patents in the earlier window.",
            "Branches are the DoD components named in each patent's federal-funding statement; a patent funded by "
            "two branches counts for both. DoD-owned patents without a funding statement are not attributed. "
            "Contract dollars are the announced value of DoD contract awards ($7.5M and up) by the buying "
            "organization, by announcement year: ceilings, not spending, and never attached to patents.",
            "Applications filed with a non-publication request and inventions under secrecy orders are never "
            "published, so these counts are a floor. A patent count measures activity, not value.",
        ],
        "sources": pa.METHODOLOGY["source"],
    }
    _CACHE.clear()
    _CACHE[key] = (time.monotonic(), out)
    return out
