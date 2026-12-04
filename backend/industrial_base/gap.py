"""Research question 3: is there a gap between invention and procurement, technology by technology?

Both sides use the same shared technology lens (config/tech_areas.yaml):
  invention    distinct defense-relevant inventions (defense core, dual-use defense class, or contractor-owned in a
               defense class) filed 2016 to the last mature filing year, by first-listed owner as printed
  procurement  announced DoD contracts tagged with the area (tech.award_areas), each contract counted ONCE with its
               USAspending net obligations (contract_enrichments.total_obligation, not the announced ceiling), by
               the FPDS recipient; stage from the PSC: R&D (A codes) vs production (product codes) vs services
Coverage is limited to contracts announced at $7.5M+ and matched on USAspending; the share of each side outside the
classified population is reported.

Concentration labels follow the US merger guidelines' HHI bands: >= 1,000 "concentrated" (moderately or highly),
< 1,000 "distributed". Patterns: A concentrated/concentrated, B distributed invention / concentrated procurement,
C concentrated invention / distributed procurement, D distributed/distributed. Equal shares of patents and dollars
are NOT expected: patents measure invention activity, not value, and production includes integration,
manufacturing and sustainment.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import COHORTS, classify
from backend.industrial_base.invention import DEFINITIONS, hhi, inventions, top_share
from backend.tech import taxonomy as tx

CONCENTRATED = 1000.0
# Primary comparison: defense-core inventions only (DoD-funded, DoD-owned or inherently military class). The broad
# set (adding dual-use classes and contractors' defense-class patents) is reported as a sensitivity check, because
# dual-use classes are dominated by commercial firms (lidar, consumer electronics) and are not comparable with DoD
# procurement in the same area.
PRIMARY_DEFS = ("defense_core",)
BROAD_DEFS = ("defense_core", "defense_cpc_dual", "contractor_defense")


def _stage(psc: str | None) -> str:
    if not psc:
        return "unknown"
    return "rd" if psc[0] == "A" else "production" if psc[0].isdigit() else "services"


def _fy(d) -> int | None:
    return None if d is None else (d.year + 1 if d.month >= 10 else d.year)


def procurement_by_area(session: Session) -> dict[str, list[dict]]:
    rows = session.execute(text("""
        SELECT DISTINCT ON (t.area, e.contract_id) t.area, e.contract_id, e.recipient_name, e.total_obligation,
               e.psc_code, e.date_signed
        FROM tech.award_areas t
        JOIN award_actions a ON a.id = t.award_action_id
        JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.match_status = 'matched'
        WHERE e.date_signed >= '2015-10-01' AND e.total_obligation > 0
        ORDER BY t.area, e.contract_id""")).mappings()
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        o = classify(r["recipient_name"], on=r["date_signed"])
        out[r["area"]].append({"group": o.group, "cohort": o.cohort, "amount": float(r["total_obligation"]),
                               "stage": _stage(r["psc_code"]), "fy": _fy(r["date_signed"]),
                               "contract_id": r["contract_id"]})
    return out


def _dist(weights: dict[str, float], cohorts: dict[str, float]) -> dict:
    tot = sum(weights.values())
    ctot = sum(cohorts.values())                         # cohort shares over ALL owners/recipients
    return {"organizations": len(weights), "hhi": hhi(weights), "top4": top_share(weights, 4),
            "cohort_share": {c: round(100 * cohorts.get(c, 0) / ctot, 1) if ctot else 0.0 for c in COHORTS},
            "top": [{"group": g, "share": round(100 * v / tot, 1)} for g, v in
                    sorted(weights.items(), key=lambda kv: -kv[1])[:5]] if tot else []}


def gap(session: Session, invs=None, defs: tuple[str, ...] = PRIMARY_DEFS, proc=None) -> dict:
    invs = invs if invs is not None else inventions(session)
    last = max(i.year for i in invs)
    proc = proc if proc is not None else procurement_by_area(session)
    areas = {a.key: a.name for a in tx.areas()}
    out = []
    in_any = 0
    defense_invs = [i for i in invs if any(DEFINITIONS[d](i.flags) for d in defs)]
    for key, name in areas.items():
        sel = [i for i in defense_invs if key in i.areas]
        pw, pc = Counter(), Counter()
        unknown = 0
        for i in sel:
            if not i.owner:
                unknown += 1
                continue
            o = classify(i.owner, on=date(i.year, 7, 1))
            if o.cohort in ("government", "university"):
                pc[o.cohort] += 1                         # kept in cohort shares, not in company concentration
                continue
            pw[o.group] += 1
            pc[o.cohort] += 1
        stages = {}
        for st in ("all", "rd", "production"):
            w, c = defaultdict(float), defaultdict(float)
            for r in proc.get(key, []):
                if st == "all" or r["stage"] == st:
                    w[r["group"]] += r["amount"]
                    c[r["cohort"]] += r["amount"]
            stages[st] = {"dollars": round(sum(w.values())), "contracts": sum(1 for r in proc.get(key, []) if st == "all" or r["stage"] == st),
                          **_dist(w, c)}
        patents = {"inventions": len(sel), "owner_unknown": unknown, **_dist(pw, pc)}
        prod = stages["production"] if stages["production"]["contracts"] >= 10 else stages["all"]
        pat_conc, proc_conc = patents["hhi"] >= CONCENTRATED, prod["hhi"] >= CONCENTRATED
        pattern = {(True, True): "A", (False, True): "B", (True, False): "C", (False, False): "D"}[(pat_conc, proc_conc)]
        enough = len(sel) >= 100 and stages["all"]["contracts"] >= 20
        out.append({"area": key, "name": name, "patents": patents, "procurement": stages,
                    "procurement_basis": "production" if prod is stages["production"] else "all contracts",
                    "pattern": pattern if enough else None, "sufficient": enough,
                    "share_gap": {c: round(prod["cohort_share"][c] - patents["cohort_share"][c], 1) for c in COHORTS}})
        in_any += len(sel)
    return {"years": {"patents": [2016, last], "procurement_fy_from": 2016}, "concentrated_hhi": CONCENTRATED,
            "patent_definitions": list(defs),
            "areas": out,
            "coverage": {"defense_inventions": len(defense_invs),
                         "defense_inventions_in_an_area": len({i.application_id for i in defense_invs if i.areas}),
                         "note": "procurement covers DoD contracts announced at $7.5M+ and matched on USAspending"}}


# ---- technology mix over time -------------------------------------------------------------------------------------
# Which technologies are gaining, on the invention side and the procurement side, between an early and a late period?
# Each invention and each contract is split equally across the areas it is tagged with (fractional counting), so an
# area's share is its slice of all area-tagged defense-core inventions (or contract dollars) in that period. Areas are
# ranked by the geometric mean of the two share ratios, which rewards areas rising on BOTH sides (patent and contract
# overlap) over areas rising on only one. Concentration (company HHI) is computed per period; the late patent period is
# shorter, and smaller samples push HHI up, so a fall in HHI is a conservative signal of decentralization.
MIX_SPLIT = 2021          # early = 2016-2020 (filing years / fiscal years), late = 2021 onward
MIX_MIN_PATENTS, MIX_MIN_CONTRACTS = 30, 10
MOVE = 0.10               # a share must change by at least 10% (relative) to count as rising or falling
NP_POINTS = 2.0           # the non-prime share of dollars must rise by at least 2 points to count as a decentralization signal


def _hhi_company(items) -> tuple[float, int]:
    w = Counter()
    for group, cohort, wt in items:
        if cohort not in ("government", "university"):
            w[group] += wt
    return hhi(w), len(w)


def _move(e: float, l: float) -> str:
    if not e:
        return "new" if l else "none"
    r = l / e
    return "rising" if r >= 1 + MOVE else "falling" if r <= 1 - MOVE else "steady"


def tech_mix(session: Session, invs=None, proc=None, defs: tuple[str, ...] = PRIMARY_DEFS) -> dict:
    invs = invs if invs is not None else inventions(session)
    proc = proc if proc is not None else procurement_by_area(session)
    last_year = max(i.year for i in invs)
    last_fy = max((r["fy"] or 0) for rows in proc.values() for r in rows)
    areas = {a.key: a.name for a in tx.areas()}
    P = ("early", "late")

    def period(y):
        return None if y is None or y < 2016 else ("early" if y < MIX_SPLIT else "late")

    # patents: fractional share per area per period, plus owners for concentration
    pat, pat_n = {p: Counter() for p in P}, {p: Counter() for p in P}
    pat_own = {p: defaultdict(list) for p in P}
    for i in invs:
        p = period(i.year)
        tagged = [a for a in i.areas if a in areas]
        if not p or not tagged or not any(DEFINITIONS[d](i.flags) for d in defs):
            continue
        o = classify(i.owner, on=date(i.year, 7, 1)) if i.owner else None
        for a in tagged:
            pat[p][a] += 1 / len(tagged)
            pat_n[p][a] += 1
            if o:
                pat_own[p][a].append((o.group, o.cohort, 1))
    # contracts: each contract's dollars split across the areas it is tagged with
    n_areas = Counter(r["contract_id"] for rows in proc.values() for r in rows)
    dol, con_n = {p: Counter() for p in P}, {p: Counter() for p in P}
    con_rec = {p: defaultdict(list) for p in P}
    for a, rows in proc.items():
        if a not in areas:
            continue
        for r in rows:
            p = period(r["fy"])
            if not p:
                continue
            dol[p][a] += r["amount"] / n_areas[r["contract_id"]]
            con_n[p][a] += 1
            con_rec[p][a].append((r["group"], r["cohort"], r["amount"]))

    def share(c, p, a):
        tot = sum(c[p].values())
        return round(100 * c[p][a] / tot, 2) if tot else 0.0

    out = []
    for a, name in areas.items():
        ps = {p: share(pat, p, a) for p in P}
        ds = {p: share(dol, p, a) for p in P}
        enough = all(pat_n[p][a] >= MIX_MIN_PATENTS and con_n[p][a] >= MIX_MIN_CONTRACTS for p in P)
        pm, dm = _move(ps["early"], ps["late"]), _move(ds["early"], ds["late"])
        score = ((ps["late"] / ps["early"]) * (ds["late"] / ds["early"])) ** 0.5 if ps["early"] and ds["early"] else None
        kind = ("rising on both" if pm == "rising" and dm == "rising" else
                "falling on both" if pm == "falling" and dm == "falling" else
                "money-led" if dm == "rising" else "invention-led" if pm == "rising" else "steady")
        conc = {}
        for p in P:
            ph, po = _hhi_company(pat_own[p][a])
            ch, cr = _hhi_company(con_rec[p][a])
            tot = sum(x[2] for x in con_rec[p][a])
            nontrad = sum(x[2] for x in con_rec[p][a] if x[1] != "traditional")
            conc[p] = {"patent_hhi": ph, "patent_companies": po, "contract_hhi": ch, "contract_recipients": cr,
                       "non_prime_dollar_share": round(100 * nontrad / tot, 1) if tot else None}
        e_, l_ = conc["early"], conc["late"]
        signals = [k for k, hit in (("invention less concentrated", l_["patent_hhi"] <= (1 - MOVE) * e_["patent_hhi"]),
                                    ("contract dollars less concentrated", l_["contract_hhi"] <= (1 - MOVE) * e_["contract_hhi"]),
                                    ("non-prime share of dollars up", (l_["non_prime_dollar_share"] or 0)
                                     >= (e_["non_prime_dollar_share"] or 0) + NP_POINTS))
                   if hit]
        out.append({"area": a, "name": name, "sufficient": enough, "decentralizing": signals,
                    "patents": {"share": ps, "count": {p: pat_n[p][a] for p in P}},
                    "dollars": {"share": ds, "amount": {p: round(dol[p][a]) for p in P}, "contracts": {p: con_n[p][a] for p in P}},
                    "patent_move": pm, "dollar_move": dm, "kind": kind, "score": round(score, 3) if score else None,
                    "concentration": conc})
    out.sort(key=lambda x: (not x["sufficient"], -(x["score"] or 0)))
    suff = [x for x in out if x["sufficient"]]

    def fell(signal):
        return sum(1 for x in suff if signal in x["decentralizing"])
    rose_np = fell("non-prime share of dollars up")
    hhi_up = sum(1 for x in suff if x["concentration"]["late"]["contract_hhi"] >= (1 + MOVE) * x["concentration"]["early"]["contract_hhi"])
    names = lambda k: [x["name"] for x in suff if x["kind"] == k]   # noqa: E731
    return {"periods": {"early": {"patents": f"2016-{MIX_SPLIT - 1}", "contracts": f"FY2016-{MIX_SPLIT - 1}"},
                        "late": {"patents": f"{MIX_SPLIT}-{last_year}", "contracts": f"FY{MIX_SPLIT}-{last_fy}"}},
            "areas": out,
            "summary": {"sufficient_areas": len(suff), "rising_on_both": names("rising on both"),
                        "invention_led": names("invention-led"), "money_led": names("money-led"),
                        "falling_on_both": names("falling on both"),
                        "patent_hhi_fell": fell("invention less concentrated"), "contract_hhi_fell": fell("contract dollars less concentrated"), "contract_hhi_rose": hhi_up,
                        "non_prime_dollar_share_rose": rose_np,
                        "all_three_signals": [x["name"] for x in suff if len(x["decentralizing"]) == 3]},
            "method": "Fractional counting across tagged areas; ranked by the geometric mean of the late/early share ratios "
                      "for inventions and contract dollars, so areas gaining on both sides rank first; a change of 10% or "
                      "more (relative) counts as rising or falling, and as a fall in concentration (HHI); the non-prime share of dollars must rise 2+ points. Procurement covers DoD contracts announced at $7.5M+ "
                      "and matched on USAspending."}
