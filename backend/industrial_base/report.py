"""The investigation's research answer, computed from the database: who invents, who develops, who delivers, where
the gap is, and how innovation moves. Every sentence is generated from the numbers below it and is labelled as an
observed fact, a statistical association or an interpretation that needs further evidence."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base import gap as gp
from backend.industrial_base.cohorts import COHORT_LABEL
from backend.industrial_base.invention import inventions, invention_metrics
from backend.industrial_base.pilot import patent_side
from backend.industrial_base.procurement import procurement_metrics
from backend.industrial_base.relationships import pathways

QUESTION = "Who invents defense technology, who gets paid to build it, and is the relationship between those two groups changing?"
_CACHE: dict = {}
CACHE_SECONDS = 3600


def _avg(rows, f, years):
    vals = [f(r) for r in rows if years[0] <= r["year"] <= years[1]]
    return round(sum(vals) / len(vals), 1) if vals else None


def _fy_avg(rows, f, years):
    vals = [f(r) for r in rows if years[0] <= r["fiscal_year"] <= years[1]]
    return round(sum(vals) / len(vals), 1) if vals else None


def build(session: Session) -> dict:
    invs = inventions(session)
    inv = invention_metrics(session)
    proc = procurement_metrics(session)
    area_proc = gp.procurement_by_area(session)                # one query shared by the gap and tech-mix views
    g = gp.gap(session, invs, proc=area_proc)
    g_broad = gp.gap(session, invs, gp.BROAD_DEFS, proc=area_proc)
    mix = gp.tech_mix(session, invs, proc=area_proc)
    pilot = patent_side(session, invs=invs)
    paths = pathways(session)
    from backend.industrial_base.relationships import validation
    val = validation(session)
    from backend.industrial_base.portfolio import narrative as portfolio_narrative, portfolio
    pf = portfolio(session)
    rel_counts = dict(session.execute(text("""SELECT evidence_level || ':' || rel_type, count(*) FROM research.relationships
                                              GROUP BY 1""")).all())
    # Each narrative item is {"lead": short takeaway, "text": the full sourced sentence}; "key" holds the headline
    # early-vs-late numbers shown as cards at the top of the page.
    facts, assoc, interp, key = [], [], [], []
    item = lambda lead, text: {"lead": lead, "text": text}   # noqa: E731

    # ---- A. who invents
    core = inv["definitions"]["defense_core"]["years"]
    first, last = core[0], core[-1]
    e, l = (first["year"], first["year"] + 2), (last["year"] - 2, last["year"])
    hhi_e, hhi_l = _avg(core, lambda r: r["companies"]["hhi"], e), _avg(core, lambda r: r["companies"]["hhi"], l)
    t10_e, t10_l = _avg(core, lambda r: r["companies"]["top10"], e), _avg(core, lambda r: r["companies"]["top10"], l)
    trad_e, trad_l = _avg(core, lambda r: r["cohort_share"]["traditional"], e), _avg(core, lambda r: r["cohort_share"]["traditional"], l)
    neo_l = _avg(core, lambda r: r["cohort_share"]["neo_prime"] + r["cohort_share"]["scaled_entrant"], l)
    spreading = hhi_l < hhi_e
    facts.append(item("Invention is spreading out." if spreading else "Invention is concentrating.",
                 f"Defense-core inventions (DoD-funded, DoD-owned or military class) are becoming "
                 f"{'less' if spreading else 'more'} concentrated among "
                 f"companies: company HHI averaged {hhi_e:.0f} in {e[0]}-{e[1]} and {hhi_l:.0f} in {l[0]}-{l[1]}; the "
                 f"top 10 companies held {t10_e:.0f}% then {t10_l:.0f}% of company-owned inventions."))
    key.append({"label": "Top 10 companies' share of defense inventions", "early": t10_e, "late": t10_l, "unit": "%",
                "from": f"{e[0]}-{str(e[1])[2:]}", "to": f"{l[0]}-{str(l[1])[2:]}",
                "note": "Invention is spreading across more organizations" if spreading else "Invention is concentrating"})
    facts.append(item("Primes own few of the inventions.",
                 f"Traditional primes owned {trad_e:.0f}% of defense-core inventions with a known owner in {e[0]}-{e[1]} and "
                 f"{trad_l:.0f}% in {l[0]}-{l[1]}; the listed neo-primes and scaled entrants owned {neo_l:.1f}%."))
    # ---- A2. research output of the covered companies: neo-primes vs traditional primes (all patent filings)
    pf_items, pf_card = portfolio_narrative(pf)
    facts.extend(pf_items)
    if pf_card:
        key.append(pf_card)
    # ---- B/C. who develops, who delivers
    rd, allc, product = proc["scopes"].get("rd", []), proc["scopes"].get("all", []), proc["scopes"].get("product", [])
    if allc:
        fe, fl = (allc[0]["fiscal_year"], allc[0]["fiscal_year"] + 2), (allc[-1]["fiscal_year"] - 2, allc[-1]["fiscal_year"])
        pr_e = _fy_avg(allc, lambda r: r['cohort_share']['traditional'], fe)
        pr_l = _fy_avg(allc, lambda r: r['cohort_share']['traditional'], fl)
        facts.append(item("Primes still get the money.",
                     f"Traditional primes received {pr_e:.0f}% of DoD "
                     f"contract obligations in FY{fe[0]}-{fe[1]} and {pr_l:.0f}% "
                     f"in FY{fl[0]}-{fl[1]}; neo-primes and scaled entrants together "
                     f"{_fy_avg(allc, lambda r: r['cohort_share']['neo_prime'] + r['cohort_share']['scaled_entrant'], fe):.2f}% then "
                     f"{_fy_avg(allc, lambda r: r['cohort_share']['neo_prime'] + r['cohort_share']['scaled_entrant'], fl):.2f}%."))
        key.append({"label": "Traditional primes' share of DoD contract dollars", "early": pr_e, "late": pr_l, "unit": "%",
                    "from": f"FY{str(fe[0])[2:]}-{str(fe[1])[2:]}", "to": f"FY{str(fl[0])[2:]}-{str(fl[1])[2:]}",
                    "note": "The money still goes to the same primes"})
    ot = proc.get("ot", {}).get("prototype", [])
    if ot:
        o_e = [r for r in ot if r["fiscal_year"] <= ot[0]["fiscal_year"] + 2]
        o_l = [r for r in ot if r["fiscal_year"] >= ot[-1]["fiscal_year"] - 2]
        ne = sum(r["cohort_share"]["neo_prime"] + r["cohort_share"]["scaled_entrant"] for r in o_e) / len(o_e)
        nl = sum(r["cohort_share"]["neo_prime"] + r["cohort_share"]["scaled_entrant"] for r in o_l) / len(o_l)
        cl = sum(r["consortium_unresolved_share"] for r in o_l) / len(o_l)
        facts.append(item("Newer firms are breaking in through prototype deals." if nl > ne else "Newer firms are not gaining in prototype deals.",
                     f"In prototype Other Transactions, neo-primes and scaled entrants {'rose' if nl > ne else 'moved'} from {ne:.1f}% of obligations "
                     f"(FY{o_e[0]['fiscal_year']}-{o_e[-1]['fiscal_year']}) to {nl:.1f}% (FY{o_l[0]['fiscal_year']}-{o_l[-1]['fiscal_year']}); "
                     f"{cl:.0f}% of recent prototype OT dollars went through consortium managers, whose performing companies are not visible."))
        key.append({"label": "Neo-primes and scaled entrants' share of prototype OT dollars", "early": round(ne, 1), "late": round(nl, 1), "unit": "%",
                    "from": f"FY{str(o_e[0]['fiscal_year'])[2:]}-{str(o_e[-1]['fiscal_year'])[2:]}",
                    "to": f"FY{str(o_l[0]['fiscal_year'])[2:]}-{str(o_l[-1]['fiscal_year'])[2:]}",
                    "note": f"Newer firms gain here, but {cl:.0f}% of recent dollars pass through consortia that hide the performer"})
    # ---- D. where is the gap
    suff = [a for a in g["areas"] if a["sufficient"]]
    big = sorted(suff, key=lambda a: -(a["procurement"]["production"]["cohort_share"]["traditional"] if a["procurement_basis"] == "production"
                                        else a["procurement"]["all"]["cohort_share"]["traditional"]) + a["patents"]["cohort_share"]["traditional"])
    if big:
        def proc_share(a):
            b = a["procurement"]["production"] if a["procurement_basis"] == "production" else a["procurement"]["all"]
            return b["cohort_share"]["traditional"]
        top = big[:3]
        assoc.append(item("The gap is widest in " + " and in ".join(a["name"].lower() for a in top[:2]) + ".",
                     "The largest differences between invention and procurement participation are in "
                     + "; ".join(f"{a['name'].lower()} (traditional primes: {a['patents']['cohort_share']['traditional']:.0f}% of "
                                 f"inventions, {proc_share(a):.0f}% of {a['procurement_basis']} obligations)" for a in top)
                     + ". Patents measure invention activity, not value, and production includes integration and "
                       "manufacturing, so equal shares are not expected."))
        b_count = sum(1 for a in suff if a["pattern"] == "B")
        assoc.append(item("Many inventors, few paid builders.", f"By HHI band, {b_count} of {len(suff)} sufficiently populated technology areas show distributed "
                     f"invention with concentrated procurement (pattern B); this is partly structural, since patents fragment "
                     f"across many inventors while large contracts do not."))
    # ---- technology mix and decentralization, early vs late period
    low = lambda name: " ".join(w if w.isupper() else w.lower() for w in name.split())   # noqa: E731  keeps "AI"
    and_list = lambda xs: ", ".join(xs[:-1]) + (" and " if len(xs) > 1 else "") + xs[-1] if xs else ""   # noqa: E731
    ms, mp = mix["summary"], mix["periods"]
    mx = [a for a in mix["areas"] if a["sufficient"]]
    if mx:
        dshift = sorted(mx, key=lambda a: a["dollars"]["share"]["late"] - a["dollars"]["share"]["early"])
        pshift = sorted(mx, key=lambda a: a["patents"]["share"]["late"] - a["patents"]["share"]["early"])
        sh = lambda a, k: f"{low(a['name'])} ({a[k]['share']['early']:.0f}% -> {a[k]['share']['late']:.0f}%)"   # noqa: E731
        gainers = [a for a in dshift[::-1][:3] if a["dollars"]["share"]["late"] > a["dollars"]["share"]["early"]]
        losers = [a for a in dshift[:2] if a["dollars"]["share"]["late"] < a["dollars"]["share"]["early"]]
        pgain = pshift[-1]
        facts.append(item("The technology mix is shifting.",
                     f"Between {mp['early']['contracts']} and {mp['late']['contracts']}, contract dollars moved toward "
                     + and_list([sh(a, "dollars") for a in gainers])
                     + (" and away from " + " and ".join(sh(a, "dollars") for a in losers) if losers else "")
                     + f". On the invention side the largest gain is {sh(pgain, 'patents')} of defense-core inventions "
                     f"({mp['early']['patents']} vs {mp['late']['patents']}). Shares are of area-tagged inventions and contract "
                     f"dollars, each split across the areas it is tagged with."))
        best = [a for a in mx if len(a["decentralizing"]) == 3]
        bx = lambda a: (f"{low(a['name'])} (contract HHI {a['concentration']['early']['contract_hhi']:.0f} -> "   # noqa: E731
                        f"{a['concentration']['late']['contract_hhi']:.0f}, non-prime share of dollars "
                        f"{a['concentration']['early']['non_prime_dollar_share']:.0f}% -> {a['concentration']['late']['non_prime_dollar_share']:.0f}%)")
        facts.append(item("Decentralization shows up technology by technology.",
                     f"Of {ms['sufficient_areas']} technology areas with enough records, contract dollars became clearly less concentrated (HHI down 10%+) in "
                     f"{ms['contract_hhi_fell']} (clearly more concentrated in {ms['contract_hhi_rose']}), the non-prime share of contract dollars rose 2+ points in {ms['non_prime_dollar_share_rose']}, "
                     f"and invention became clearly less concentrated in {ms['patent_hhi_fell']}."
                     + (" All three signals appear in " + "; ".join(bx(a) for a in best) + "." if best else "")
                     + " The late patent period is shorter, and smaller samples push HHI up, so falls are conservative."))
    # ---- patents -> later procurement (association)
    from backend.industrial_base.association import association
    assoc_rd = association(session, invs, "rd")
    assoc_all = association(session, invs, "all")
    oth = assoc_all["by_cohort"].get("other")
    if oth:
        b = assoc_rd["by_portfolio_size_excluding_primes"]
        assoc.append(item("Patents barely predict later contracts.", f"Of {oth['organizations']:,} non-prime organizations with defense-core inventions filed "
                     f"{assoc_all['early_window'][0]}-{assoc_all['early_window'][1]}, {oth['share_with_obligations']:.0f}% appear among "
                     f"DoD's top 1,000 contract recipients in FY{assoc_all['later_fiscal_years'][0]}-{assoc_all['later_fiscal_years'][1]}. "
                     f"For R&D contracts the share rises with portfolio size, from {b[0]['share_with_obligations']:.0f}% (1 invention) to "
                     f"{b[-1]['share_with_obligations']:.0f}% (20+), but the rank correlation is weak "
                     f"({assoc_rd['spearman_patents_vs_later_obligations_excluding_primes']}). Association only."))
    # ---- E. how innovation moves (pilot)
    s = paths["summary"]
    n = sum(s.values())
    if n:
        facts.append(item("Most small inventors show no route to a contract." if s.get('unresolved', 0) / n > 0.5
                          else "Many small inventors show a route to a contract.",
                     f"In the directed-energy pilot, {n} smaller organizations hold two or more granted directed-energy patents: "
                     f"{s.get('direct_confirmed', 0)} hold a directed-energy prime award or OT themselves, "
                     f"{s.get('indirect_confirmed', 0)} have a confirmed indirect link (acquisition by, or reported subcontract to, "
                     f"a market awardee), {s.get('knowledge_signal', 0)} show only citations by awardees (a knowledge signal, not "
                     f"proof), and {s.get('unresolved', 0)} have no observable link."))
        key.append({"label": "Small directed-energy inventors with no observable link to procurement",
                    "count": s.get('unresolved', 0), "of": n,
                    "note": f"Only {s.get('direct_confirmed', 0) + s.get('indirect_confirmed', 0)} have a confirmed direct or indirect link"})
        if val["candidate_relationships"]:
            facts.append(item("Citations are not evidence of business ties." if not val["verified_by_independent_link"]
                              else "Some citation leads are confirmed.", f"Validation: of {val['candidate_relationships']} candidate relationships proposed from citations alone (a "
                         f"directed-energy awardee citing a smaller inventor), {val['verified_by_independent_link']} "
                         f"({val['verified_share']:.0f}%) are corroborated by an independent confirmed link (reported subcontract or "
                         f"acquisition) between the same organizations. CACI's patents cite none of SA Photonics' "
                         f"{val['caci_sa_photonics_test']['sa_photonics_defense_relevant_grants']} defense-relevant patents; that acquisition "
                         f"is known only from the sourced corporate-events file."))
        interp.append(item("Unresolved means unseen, not failed.",
                      "Unresolved inventors are leads, not failures: public data does not show classified programs, private "
                      "licensing, unreported lower-tier supply or sales outside DoD."))
    interp.append(item("A gap is not proof of specialization.",
                  "A widening invention-procurement gap is consistent with specialization (smaller firms invent, primes "
                  "integrate) only where transfer relationships are observed; without them it is an unexplained gap."))

    # ---- hypotheses (indicators compared early vs late; rules stated with the result)
    from backend.industrial_base.citations import flow_trend
    try:
        flows = flow_trend(session)
    except Exception:                                         # citations not loaded
        flows = {"years": []}
    newer = lambda s: s["neo_prime"] + s["scaled_entrant"]    # noqa: E731
    small = lambda s: s["other"] + s["neo_prime"]             # noqa: E731

    def change(rows, f, key="year", n=3):
        rows = [r for r in rows if f(r) is not None]
        if len(rows) < 2 * n:
            return None
        a = sum(f(r) for r in rows[:n]) / n
        b = sum(f(r) for r in rows[-n:]) / n
        return {"early": round(a, 2), "late": round(b, 2), "from": rows[0][key], "to": rows[-1][key]}
    prod_ex = lambda r: r.get("cohort_share_ex_pandemic", r["cohort_share"])  # noqa: E731
    ind = {
        "newer_firms_share_of_inventions": change(core, lambda r: newer(r["cohort_share"])),
        "newer_firms_share_of_rd_obligations": change(rd, lambda r: newer(r["cohort_share"]), "fiscal_year"),
        "newer_firms_share_of_prototype_ots": change(ot, lambda r: newer(r["cohort_share"]), "fiscal_year"),
        "newer_firms_share_of_production": change(product, lambda r: newer(prod_ex(r)), "fiscal_year"),
        "smaller_orgs_share_of_inventions": change(core, lambda r: small(r["cohort_share"])),
        "primes_share_of_production_ex_pandemic": change(product, lambda r: prod_ex(r)["traditional"], "fiscal_year"),
        "prime_share_of_citations_to_smaller_firms": change(flows["years"], lambda r: r["prime_share"]),
    }
    up = lambda k: ind.get(k) is not None and ind[k]["late"] > ind[k]["early"]   # noqa: E731
    hyp = {
        "A": {"name": "Integration through traditional primes",
              "rule": "smaller organizations' invention share rises AND primes keep >= 50% of production AND the primes' share of "
                      "citations to smaller firms rises (plus confirmed indirect links in the pilot)",
              "consistent": up("smaller_orgs_share_of_inventions") and bool(ind["primes_share_of_production_ex_pandemic"])
                            and ind["primes_share_of_production_ex_pandemic"]["late"] >= 50 and up("prime_share_of_citations_to_smaller_firms")},
        "B": {"name": "Direct competition from neo-primes",
              "rule": "newer firms' share rises at every stage (inventions, R&D, prototype OTs, production) and production share "
                      "reaches at least 1%",
              "consistent": all(up(k) for k in ("newer_firms_share_of_inventions", "newer_firms_share_of_rd_obligations",
                                                "newer_firms_share_of_prototype_ots", "newer_firms_share_of_production"))
                            and bool(ind["newer_firms_share_of_production"]) and ind["newer_firms_share_of_production"]["late"] >= 1},
        "C": {"name": "Unresolved commercialization gap",
              "rule": "most smaller pilot inventors have no observable direct or indirect link to procurement",
              "consistent": n > 0 and s.get("unresolved", 0) / n > 0.5},
    }
    for k, h in hyp.items():
        h["stages_rising"] = {x: up(x) for x in ind if x.startswith("newer_firms")} if k == "B" else None
    def fmt(k, unit="%"):
        v = ind.get(k)
        return f"{v['early']:.2f}{unit} -> {v['late']:.2f}{unit}" if v else "n/a"
    hyp["A"]["why"] = (f"smaller organizations' share of defense-core inventions {fmt('smaller_orgs_share_of_inventions')}; primes' share of "
                       f"production obligations (ex-pandemic) {fmt('primes_share_of_production_ex_pandemic')}; primes' share of other "
                       f"organizations' citations to smaller firms' defense patents {fmt('prime_share_of_citations_to_smaller_firms')}")
    hyp["B"]["why"] = (f"newer firms' share of inventions {fmt('newer_firms_share_of_inventions')}, R&D obligations "
                       f"{fmt('newer_firms_share_of_rd_obligations')}, prototype OTs {fmt('newer_firms_share_of_prototype_ots')}, "
                       f"production {fmt('newer_firms_share_of_production')}")
    hyp["C"]["why"] = f"{s.get('unresolved', 0)} of {n} smaller pilot inventors have no observable link; {s.get('knowledge_signal', 0)} only citation signals"
    # Hypotheses are rendered as verdict cards from "hypotheses.tests" (name, consistent, why, rule), not as narrative text.
    decentral = spreading and bool(mx) and ms["contract_hhi_fell"] > ms["contract_hhi_rose"]
    parts = ["Short answer: " + ("the landscape is decentralizing. Invention is spread across more organizations"
                                 if decentral else "invention is spreading across more organizations" if spreading
                                 else "invention is concentrating")]
    if mx:
        parts[0] += (f", contract dollars are clearly less concentrated in {ms['contract_hhi_fell']} of {ms['sufficient_areas']} "
                     f"technology areas (more concentrated in {ms['contract_hhi_rose']})"
                     + (f" and newer firms' share of prototype deals rose from {ne:.0f}% to {nl:.0f}%" if ot else "") + ".")
        if gainers:
            parts.append("The technology mix is moving toward " + and_list([low(a["name"]) for a in gainers])
                         + (f", while {pgain['name']} leads the growth in inventions." if pgain else "."))
    else:
        parts[0] += "."
    if allc:
        parts.append(f"But traditional primes still receive about {pr_l:.0f}% of all DoD contract dollars, and newer firms barely register in production.")
    headline = " ".join(parts)
    return {"question": QUESTION, "narrative": {"headline": headline, "key": key, "facts": facts, "associations": assoc,
                                                "interpretations": interp},
            "invention": inv, "portfolio": pf, "procurement": proc, "gap": g, "tech_mix": mix,
            "association": {"all": assoc_all, "rd": assoc_rd},
            "hypotheses": {"indicators": ind, "tests": hyp}, "citation_flows": flows,
            "gap_sensitivity": {a["area"]: {"pattern": a["pattern"], "patent_trad_share": a["patents"]["cohort_share"]["traditional"],
                                            "inventions": a["patents"]["inventions"]} for a in g_broad["areas"]},
            "pilot": {"patents": pilot, "pathways": paths, "relationship_counts": rel_counts, "validation": val},
            "cohort_labels": COHORT_LABEL}


SNAPSHOT = Path(__file__).resolve().parents[2] / "storage" / "research" / "report.json"


def save(session: Session) -> dict:
    """Recompute and write the snapshot the API serves (python -m backend.cli ib-report). Takes a few minutes."""
    out = build(session)
    out["computed_at"] = datetime.now(timezone.utc).isoformat()
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(out, default=str), encoding="utf-8")
    from backend.industrial_base.portfolio import write_csv
    csv_path = write_csv(out["portfolio"], SNAPSHOT.parent / "portfolio_companies.csv")
    _CACHE.clear()
    return {"written": str(SNAPSHOT), "portfolio_csv": csv_path, "computed_at": out["computed_at"]}


def report(session: Session, fresh: bool = False) -> dict:
    """The saved snapshot (fast); recomputed when asked for or when none exists."""
    hit = _CACHE.get("r")
    if hit and not fresh and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if SNAPSHOT.exists() and not fresh:
        out = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    else:
        save(session)
        out = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    _CACHE["r"] = (time.monotonic(), out)
    return out
