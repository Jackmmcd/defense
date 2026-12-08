"""Research question 6: how strong is each covered company's research output, measured by the patents it files?
Neo-primes vs traditional primes.

Who is covered: every company in the research cohorts, i.e. the traditional primes in config/company_cohorts.yaml and
the neo-primes and scaled entrants in config/neo_primes.yaml. Universities, government and other organizations are
out of scope here (they are in the invention-share analysis).

What is counted: ALL of the company's US patent filings, not only defense-relevant ones, because research capacity
is not limited to patents that carry a military class or a DoD funding statement. The defense-relevant slice is
reported next to the total.

  unit        a distinct INVENTION = one US application (application_id); its published application and its grant
              count once. Continuations and divisionals are separate applications (PatentsView has no family ID).
  owner       ANY assignee on the grant or the published application (not only the first), matched by name with the
              same cohort rules as the rest of the research, original-owner view: a patent filed by a firm before it
              was acquired stays with that firm. A jointly owned invention counts once for each owner; cohort totals
              count it once.
  filed       applications by filing year, only years complete after the ~18-month publication lag.
  granted     inventions that have been granted. The grant rate is reported only for filing years whose examination
              is mostly complete (patents.analytics.coverage, grants by filing year).
  defense     defense-core (DoD-funded OR DoD-owned OR inherently military CPC class) and DoD-funded (federal-interest
              statement names a DoD component), from patents.doc_flags.
  breadth     distinct first-CPC subclasses (all inventions) and distinct NSSTS critical-technology areas (defense-
              relevant inventions only, tech.patent_areas).
  quality     forward citations received by the company's defense-relevant grants from OTHER organizations (PatentsView
              citations, granted patents through 2024, research.citations). A citation is a reference in the patent
              literature, not proof of value or use.
  intensity   inventions per $1B of DoD obligations to the company over the same fiscal years (contracts from
              USAspending, top 1,000 recipients per year, or the neo-prime UEI fetch when larger; plus Other
              Transactions from FPDS). Shows how much patented research a company produces relative to its DoD
              revenue, not whether the patents came from DoD money.

Neo-primes are young: per-company totals favour older firms, so rates per active year (years since the company's
first filing in the window) and medians per company are reported next to pooled totals. Many software and autonomy
firms protect their work as trade secrets or code; few patents are not evidence of little research.
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import CONFIG, classify, is_consortium_manager

FIRST_YEAR = 2016
COHORTS_IN_SCOPE = ("traditional", "scaled_entrant", "neo_prime")
COHORT_LABEL = {"traditional": "Traditional primes", "scaled_entrant": "Scaled new entrants (SpaceX, Palantir)",
                "neo_prime": "Neo-primes"}
WINDOW = 3                # early vs late comparison: first and last WINDOW complete filing years


@dataclass(frozen=True)
class Company:
    key: str
    name: str            # the cohort group name classify() returns
    cohort: str
    segment: str | None = None


@dataclass
class Record:
    """One document (grant 'g' or published application 'p') of a covered company."""
    kind: str
    doc_id: str
    application_id: str | None
    filing_year: int
    group: str
    org: str
    num_claims: int | None = None
    subclass: str | None = None
    dod_funded: bool = False
    defense_core: bool = False
    areas: frozenset = frozenset()


@dataclass
class Invention:
    id: str
    year: int
    groups: set = field(default_factory=set)
    granted: bool = False
    published: bool = False
    dod_funded: bool = False
    defense_core: bool = False
    claims: int | None = None
    subclass: str | None = None
    areas: set = field(default_factory=set)
    grant_ids: set = field(default_factory=set)


# ------------------------------------------------------------------------------------------------- coverage ---
def companies() -> list[Company]:
    cfg = yaml.safe_load((CONFIG / "company_cohorts.yaml").read_text(encoding="utf-8"))
    neo = yaml.safe_load((CONFIG / "neo_primes.yaml").read_text(encoding="utf-8"))
    out = [Company(c["key"], c["name"], "scaled_entrant" if c.get("scaled") else "neo_prime", c.get("segment"))
           for c in neo.get("companies", [])]
    for t in cfg["traditional"]:
        out.append(Company(_slug(t["name"]), t["name"], "traditional", None))
    return out


def _slug(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s.lower()).strip("_").replace("__", "_")


def match_organizations(names: list[str], covered: list[Company]) -> dict[str, str]:
    """Assignee name as printed -> covered company group (original-owner view: acquired firms keep their own name)."""
    groups = {c.name for c in covered}
    out = {}
    for n in names:
        if not n or not n.strip():
            continue
        o = classify(n, view="original")
        if o.cohort in COHORTS_IN_SCOPE and o.group in groups:
            out[n] = o.group
    return out


# ---------------------------------------------------------------------------------------------- pure metrics ---
def inventions_from(records: list[Record]) -> dict[str, Invention]:
    out: dict[str, Invention] = {}
    for r in records:
        key = r.application_id or f"{r.kind}:{r.doc_id}"
        inv = out.get(key)
        if inv is None:
            inv = out[key] = Invention(key, r.filing_year)
        inv.year = min(inv.year, r.filing_year)
        inv.groups.add(r.group)
        inv.dod_funded |= r.dod_funded
        inv.defense_core |= r.defense_core
        inv.areas |= set(r.areas)
        if r.kind == "g":
            inv.granted = True
            inv.grant_ids.add(r.doc_id)
            if r.num_claims:
                inv.claims = r.num_claims
            inv.subclass = r.subclass or inv.subclass       # the grant's classification wins
        else:
            inv.published = True
            inv.subclass = inv.subclass or r.subclass
    return out


def _avg(xs) -> float | None:
    xs = list(xs)
    return round(sum(xs) / len(xs), 1) if xs else None


def _median(xs) -> float | None:
    xs = list(xs)
    return round(statistics.median(xs), 1) if xs else None


def _pct(a: float, b: float) -> float | None:
    return round(100 * a / b, 1) if b else None


def _growth(early: float | None, late: float | None) -> float | None:
    """Percent change of the yearly average, late window vs early window; None when there is no early base."""
    if not early or late is None:
        return None
    return round(100 * (late - early) / early, 1)


def company_metrics(invs: list[Invention], years: tuple[int, int], grant_years_last: int,
                    obligations: float | None, external_citations: int) -> dict:
    y0, y1 = years
    by_year = Counter(i.year for i in invs)
    series = [by_year.get(y, 0) for y in range(y0, y1 + 1)]
    early = _avg(series[:WINDOW]) if len(series) >= 2 * WINDOW else None
    late = _avg(series[-WINDOW:]) if len(series) >= 2 * WINDOW else None
    first = next((y for y in range(y0, y1 + 1) if by_year.get(y)), None)
    active_years = (y1 - first + 1) if first else 0
    mature = [i for i in invs if i.year <= grant_years_last]
    grants = [i for i in invs if i.granted]
    defense = [i for i in invs if i.defense_core]
    defense_grants = sum(len(i.grant_ids) for i in defense if i.granted)
    areas = Counter(a for i in invs for a in i.areas)
    n = len(invs)
    return {
        "inventions": n, "by_year": series,
        "per_year_early": early, "per_year_late": late, "growth_pct": _growth(early, late),
        "first_filing_year": first, "active_years": active_years,
        "per_active_year": round(n / active_years, 1) if active_years else 0.0,
        "granted": len(grants),
        "grant_rate_mature": _pct(sum(1 for i in mature if i.granted), len(mature)),
        "mature_inventions": len(mature),
        "defense_core": len(defense), "defense_core_share": _pct(len(defense), n),
        "dod_funded": sum(1 for i in invs if i.dod_funded),
        "dod_funded_share": _pct(sum(1 for i in invs if i.dod_funded), n),
        "cpc_subclasses": len({i.subclass for i in invs if i.subclass}),
        "tech_areas": len(areas), "top_areas": [a for a, _ in areas.most_common(3)],
        "median_claims": _median(i.claims for i in grants if i.claims),
        "defense_grants": defense_grants, "external_citations": external_citations,
        "citations_per_defense_grant": round(external_citations / defense_grants, 2) if defense_grants else None,
        "dod_obligations": round(obligations) if obligations else None,
        "inventions_per_billion": round(n / (obligations / 1e9), 1) if obligations and obligations >= 1e6 else None,
        "defense_inventions_per_billion": round(len(defense) / (obligations / 1e9), 1) if obligations and obligations >= 1e6 else None,
    }


def compute(records: list[Record], covered: list[Company], years: tuple[int, int], grant_years_last: int,
            obligations: dict[str, float] | None = None, citations: dict[str, int] | None = None,
            matched_names: dict[str, Counter] | None = None) -> dict:
    """Per-company and per-cohort research-output metrics from plain records (no database; unit-testable).

    obligations: group -> DoD obligations over the fiscal-year window; citations: grant doc_id -> citations received
    from other organizations; matched_names: group -> Counter of assignee names as printed (for auditing matches)."""
    obligations, citations, matched_names = obligations or {}, citations or {}, matched_names or {}
    y0, y1 = years
    invs = {k: i for k, i in inventions_from([r for r in records if y0 <= r.filing_year <= y1]).items() if y0 <= i.year <= y1}
    per_group: dict[str, list[Invention]] = defaultdict(list)
    for i in invs.values():
        for g in i.groups:
            per_group[g].append(i)

    rows = []
    for c in covered:
        gi = per_group.get(c.name, [])
        cites = sum(citations.get(d, 0) for i in gi if i.defense_core for d in i.grant_ids)
        m = company_metrics(gi, years, grant_years_last, obligations.get(c.name), cites)
        rows.append({"key": c.key, "name": c.name, "cohort": c.cohort, "segment": c.segment, **m,
                     "matched_names": [n for n, _ in (matched_names.get(c.name) or Counter()).most_common(5)]})
    rows.sort(key=lambda r: (-r["inventions"], r["name"]))

    cohorts = {}
    for co in COHORTS_IN_SCOPE:
        sel = [r for r in rows if r["cohort"] == co]
        names = {r["name"] for r in sel}
        pooled = [i for i in invs.values() if i.groups & names]          # each invention once per cohort
        patenting = [r for r in sel if r["inventions"] > 0]
        series = [sum(1 for i in pooled if i.year == y) for y in range(y0, y1 + 1)]
        early = _avg(series[:WINDOW]) if len(series) >= 2 * WINDOW else None
        late = _avg(series[-WINDOW:]) if len(series) >= 2 * WINDOW else None
        mature = [i for i in pooled if i.year <= grant_years_last]
        obl = sum(obligations.get(n, 0) for n in names)
        dgr = sum(len(i.grant_ids) for i in pooled if i.defense_core and i.granted)
        cites = sum(citations.get(d, 0) for i in pooled if i.defense_core for d in i.grant_ids)
        defense = sum(1 for i in pooled if i.defense_core)
        cohorts[co] = {
            "label": COHORT_LABEL[co], "companies": len(sel), "companies_patenting": len(patenting),
            "share_patenting": _pct(len(patenting), len(sel)),
            "inventions": len(pooled), "by_year": series,
            "per_year_early": early, "per_year_late": late, "growth_pct": _growth(early, late),
            "median_inventions_per_company": _median(r["inventions"] for r in sel),
            "median_per_active_year_patenting": _median(r["per_active_year"] for r in patenting),
            "median_growth_pct_patenting": _median(r["growth_pct"] for r in patenting if r["growth_pct"] is not None),
            "grant_rate_mature": _pct(sum(1 for i in mature if i.granted), len(mature)),
            "defense_core": defense, "defense_core_share": _pct(defense, len(pooled)),
            "dod_funded_share": _pct(sum(1 for i in pooled if i.dod_funded), len(pooled)),
            "median_cpc_subclasses_patenting": _median(r["cpc_subclasses"] for r in patenting),
            "tech_areas": len({a for i in pooled for a in i.areas}),
            "citations_per_defense_grant": round(cites / dgr, 2) if dgr else None,
            "dod_obligations": round(obl) if obl else None,
            "inventions_per_billion": round(len(pooled) / (obl / 1e9), 1) if obl >= 1e6 else None,
            "defense_inventions_per_billion": round(defense / (obl / 1e9), 1) if obl >= 1e6 else None,
            "top": [{"name": r["name"], "inventions": r["inventions"]} for r in patenting[:5]],
        }
    # share of all covered-company inventions filed each year, by cohort (an invention held by two cohorts counts
    # for each, so shares can sum to slightly over 100)
    share_by_year = []
    for idx, y in enumerate(range(y0, y1 + 1)):
        tot = sum(1 for i in invs.values() if i.year == y)
        share_by_year.append({"year": y, "inventions": tot,
                              "cohort_share": {co: _pct(cohorts[co]["by_year"][idx], tot) or 0.0 for co in COHORTS_IN_SCOPE}})
    # technology areas: where each cohort's defense-relevant inventions sit
    members = {co: {r["name"] for r in rows if r["cohort"] == co} for co in COHORTS_IN_SCOPE}
    area_mix: dict[str, Counter] = defaultdict(Counter)
    for i in invs.values():
        for co in COHORTS_IN_SCOPE:
            if i.groups & members[co]:
                for a in i.areas:
                    area_mix[a][co] += 1
    return {"years": [y0, y1], "grant_rate_years": [y0, grant_years_last], "companies": rows, "cohorts": cohorts,
            "share_by_year": share_by_year,
            "areas": [{"area": a, **{co: c.get(co, 0) for co in COHORTS_IN_SCOPE}} for a, c in
                      sorted(area_mix.items(), key=lambda kv: -sum(kv[1].values()))],
            "method": METHOD}


# --------------------------------------------------------------------------------------------- database load ---
def _org_names(session: Session) -> list[str]:
    return list(session.execute(text("""SELECT DISTINCT coalesce(raw_organization, organization) FROM patents.assignees
                                        WHERE coalesce(raw_organization, organization) IS NOT NULL""")).scalars())


def load_records(session: Session, org_map: dict[str, str], first: int, last: int) -> list[Record]:
    if not org_map:
        return []
    rows = session.execute(text("""
        SELECT DISTINCT ON (a.kind, a.doc_id, coalesce(a.raw_organization, a.organization))
               a.kind, a.doc_id, coalesce(a.raw_organization, a.organization) AS org, d.application_id,
               extract(year FROM d.filing_date)::int AS filing_year, d.num_claims, c.subclass,
               coalesce(f.dod_funded, false) AS dod_funded,
               coalesce(f.dod_funded OR f.dod_owned OR f.defense_cpc_core, false) AS defense_core
        FROM patents.assignees a
        JOIN patents.documents d ON d.kind = a.kind AND d.doc_id = a.doc_id
        LEFT JOIN patents.cpc_first c ON c.kind = a.kind AND c.doc_id = a.doc_id
        LEFT JOIN patents.doc_flags f ON f.kind = a.kind AND f.doc_id = a.doc_id
        WHERE coalesce(a.raw_organization, a.organization) = ANY(:names)
          AND d.filing_date >= make_date(:s, 1, 1) AND d.filing_date < make_date(:e + 1, 1, 1)
          AND coalesce(d.withdrawn, false) = false"""), {"names": list(org_map), "s": first, "e": last}).mappings().all()
    keys = [(r["kind"], r["doc_id"]) for r in rows]
    areas: dict[tuple[str, str], set] = defaultdict(set)
    if keys:
        for k, d, a in session.execute(text("""
                SELECT t.kind, t.doc_id, t.area FROM tech.patent_areas t
                JOIN unnest(cast(:k AS text[]), cast(:d AS text[])) AS x(kind, doc_id)
                  ON t.kind = x.kind AND t.doc_id = x.doc_id"""),
                {"k": [k for k, _ in keys], "d": [d for _, d in keys]}):
            areas[(k.strip(), d)].add(a)
    return [Record(r["kind"].strip(), r["doc_id"], r["application_id"], r["filing_year"], org_map[r["org"]], r["org"],
                   r["num_claims"], r["subclass"], bool(r["dod_funded"]), bool(r["defense_core"]),
                   frozenset(areas.get((r["kind"].strip(), r["doc_id"]), ()))) for r in rows]


def external_citations(session: Session, records: list[Record]) -> dict[str, int]:
    """Citations received by the covered companies' defense-relevant grants from patents of OTHER organizations."""
    own: dict[str, set] = defaultdict(set)
    for r in records:
        if r.kind == "g" and r.defense_core:
            own[r.doc_id].add(r.group)
    if not own:
        return {}
    try:
        cites = session.execute(text("""SELECT c.cited_patent, c.citing_patent FROM research.citations c
                                        WHERE c.cited_patent = ANY(:ids)"""), {"ids": list(own)}).all()
    except Exception:                                          # citations not loaded
        session.rollback()
        return {}
    citing = list({c for _, c in cites})
    owners: dict[str, set] = defaultdict(set)
    if citing:
        for doc, org in session.execute(text("""SELECT doc_id, coalesce(raw_organization, organization) FROM patents.assignees
                                                WHERE kind = 'g' AND doc_id = ANY(:ids)"""), {"ids": citing}):
            if org:
                owners[doc].add(classify(org).group)
    out: Counter = Counter()
    for cited, citer in cites:
        if not own[cited] & owners.get(citer, set()):        # self-citations excluded
            out[cited] += 1
    return dict(out)


def obligations_by_group(session: Session, covered: list[Company], fy: tuple[int, int]) -> dict[str, float]:
    """DoD obligations per covered company over the fiscal-year window: contracts + Other Transactions."""
    names = {c.name for c in covered}
    out: dict[str, float] = defaultdict(float)
    contracts: dict[str, float] = defaultdict(float)
    for fy_, name, amount in session.execute(text("""SELECT fiscal_year, recipient_name, amount FROM research.recipient_obligations
                                                     WHERE scope = 'all' AND fiscal_year BETWEEN :a AND :b"""),
                                             {"a": fy[0], "b": fy[1]}):
        g = classify(name, on=date(fy_, 3, 31)).group
        if g in names and amount and amount > 0:
            contracts[g] += float(amount)
    # neo-primes below the top 1,000 recipients: the UEI-exact fetch (neo.obligations_year) when it is larger
    try:
        key_to_name = {c.key: c.name for c in covered if c.cohort != "traditional"}
        for key, amount in session.execute(text("""SELECT entity_key, sum(amount) FROM neo.obligations_year
                                                   WHERE entity_kind = 'neo' AND fiscal_year BETWEEN :a AND :b GROUP BY 1"""),
                                           {"a": fy[0], "b": fy[1]}):
            n = key_to_name.get(key)
            if n and float(amount or 0) > contracts.get(n, 0):
                contracts[n] = float(amount)
    except Exception:
        session.rollback()
    for g, v in contracts.items():
        out[g] += v
    try:
        for fy_, vendor, parent, amount in session.execute(text("""
                SELECT fiscal_year, vendor_name, parent_uei_name, sum(obligated_amount) FROM fpds_ot_transactions
                WHERE fiscal_year BETWEEN :a AND :b GROUP BY 1, 2, 3"""), {"a": fy[0], "b": fy[1]}):
            if is_consortium_manager(vendor) or is_consortium_manager(parent):
                continue
            g = classify(parent or vendor, on=date(fy_, 3, 31)).group
            if g in names and amount and amount > 0:
                out[g] += float(amount)
    except Exception:
        session.rollback()
    return dict(out)


def portfolio(session: Session, first: int = FIRST_YEAR, last: int | None = None) -> dict:
    from backend.patents import analytics as pa
    cov = pa.coverage(session)["complete_through"]
    last = last or cov[("p", "filing")]
    grant_last = cov[("g", "filing")]
    covered = companies()
    org_map = match_organizations(_org_names(session), covered)
    records = load_records(session, org_map, first, last)
    matched: dict[str, Counter] = defaultdict(Counter)
    for r in records:
        matched[r.group][r.org] += 1
    obl = obligations_by_group(session, covered, (first, last))
    out = compute(records, covered, (first, last), grant_last, obl, external_citations(session, records), matched)
    out["obligation_fiscal_years"] = [first, last]
    from backend.tech import taxonomy as tx
    out["area_names"] = tx.area_names()
    return out


def _f(v, unit="", nd=0) -> str:
    return "n/a" if v is None else f"{v:,.{nd}f}{unit}"


def narrative(pf: dict) -> tuple[list[dict], dict | None]:
    """Narrative sentences (observed facts) and one headline card from compute()'s result."""
    c = pf["cohorts"]
    t, n, s = c["traditional"], c["neo_prime"], c["scaled_entrant"]
    y0, y1 = pf["years"]
    items = []
    if not (t["inventions"] or n["inventions"]):
        return items, None
    items.append({"lead": "Primes out-patent neo-primes by volume." if t["inventions"] >= n["inventions"]
                  else "Neo-primes out-patent the primes by volume.",
                  "text": f"Filed {y0}-{y1}, the {t['companies']} traditional primes hold {t['inventions']:,} US inventions "
                          f"(median {_f(t['median_inventions_per_company'])} per company) and the {n['companies']} listed "
                          f"neo-primes {n['inventions']:,} (median {_f(n['median_inventions_per_company'])}); "
                          f"{n['companies_patenting']} of the {n['companies']} neo-primes filed at least one. SpaceX and "
                          f"Palantir together hold {s['inventions']:,}. All filings count, not only defense-relevant ones."})
    if n["growth_pct"] is not None or t["growth_pct"] is not None:
        faster = (n["growth_pct"] or 0) > (t["growth_pct"] or 0)
        items.append({"lead": "Neo-prime patenting is growing faster." if faster else "Neo-prime patenting is not outgrowing the primes.",
                      "text": f"Yearly filings by neo-primes went from {_f(n['per_year_early'], nd=1)} to {_f(n['per_year_late'], nd=1)} "
                              f"({_f(n['growth_pct'], '%')}) between the first and last {WINDOW} complete filing years; "
                              f"traditional primes went from {_f(t['per_year_early'])} to {_f(t['per_year_late'])} "
                              f"({_f(t['growth_pct'], '%')}). Neo-primes start from a small base, so percentages move fast."})
    if t["defense_core_share"] is not None or n["defense_core_share"] is not None:
        items.append({"lead": "Neo-prime patents are more defense-focused." if (n["defense_core_share"] or 0) > (t["defense_core_share"] or 0)
                      else "Primes' patents are more defense-focused.",
                      "text": f"{_f(n['defense_core_share'], '%', 1)} of neo-prime inventions are defense-core (DoD-funded, "
                              f"DoD-owned or military class) vs {_f(t['defense_core_share'], '%', 1)} for traditional primes, whose "
                              f"portfolios include large commercial businesses; DoD-funded shares are {_f(n['dod_funded_share'], '%', 1)} "
                              f"and {_f(t['dod_funded_share'], '%', 1)}."})
    if t["defense_inventions_per_billion"] is not None and n["defense_inventions_per_billion"] is not None:
        items.append({"lead": "Per DoD dollar, neo-primes patent more defense research." if n["defense_inventions_per_billion"] > t["defense_inventions_per_billion"]
                      else "Per DoD dollar, primes patent more defense research.",
                      "text": f"Per $1B of DoD obligations (contracts and OTs, FY{pf.get('obligation_fiscal_years', [y0, y1])[0]}-"
                              f"{pf.get('obligation_fiscal_years', [y0, y1])[1]}), neo-primes filed {_f(n['defense_inventions_per_billion'], nd=1)} "
                              f"defense-core inventions and traditional primes {_f(t['defense_inventions_per_billion'], nd=1)} "
                              f"({_f(n['inventions_per_billion'], nd=1)} vs {_f(t['inventions_per_billion'], nd=1)} counting all filings). "
                              f"An intensity measure, not evidence that DoD money paid for the patents."})
    if t["citations_per_defense_grant"] is not None and n["citations_per_defense_grant"] is not None:
        items.append({"lead": "Citation influence: " + ("neo-primes ahead." if n["citations_per_defense_grant"] > t["citations_per_defense_grant"] else "primes ahead."),
                      "text": f"Defense-relevant grants are cited by other organizations {_f(n['citations_per_defense_grant'], nd=2)} times "
                              f"each for neo-primes and {_f(t['citations_per_defense_grant'], nd=2)} for traditional primes (granted "
                              f"patents through 2024; younger patents have had less time to be cited)."})
    shares = pf["share_by_year"]
    card = None
    if len(shares) >= 2 * WINDOW:
        e = sum(r["cohort_share"]["neo_prime"] + r["cohort_share"]["scaled_entrant"] for r in shares[:WINDOW]) / WINDOW
        l = sum(r["cohort_share"]["neo_prime"] + r["cohort_share"]["scaled_entrant"] for r in shares[-WINDOW:]) / WINDOW
        card = {"label": "Newer firms' share of the covered companies' patent filings", "early": round(e, 1), "late": round(l, 1),
                "unit": "%", "from": f"{shares[0]['year']}-{str(shares[WINDOW - 1]['year'])[2:]}",
                "to": f"{shares[-WINDOW]['year']}-{str(shares[-1]['year'])[2:]}",
                "note": "Neo-primes and scaled entrants vs traditional primes, all filings"}
    return items, card


def write_csv(result: dict, path: Path) -> str:
    import csv
    cols = ["name", "cohort", "segment", "inventions", "per_year_early", "per_year_late", "growth_pct", "first_filing_year",
            "per_active_year", "granted", "grant_rate_mature", "defense_core", "defense_core_share", "dod_funded",
            "dod_funded_share", "cpc_subclasses", "tech_areas", "median_claims", "defense_grants", "external_citations",
            "citations_per_defense_grant", "dod_obligations", "inventions_per_billion", "defense_inventions_per_billion"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols + ["by_year", "top_areas", "matched_names"])
        for r in result["companies"]:
            w.writerow([r.get(c) for c in cols] + [" ".join(map(str, r["by_year"])), "; ".join(r["top_areas"]),
                                                   "; ".join(r["matched_names"])])
    return str(path)


METHOD = [
    "Covered companies: the traditional primes in config/company_cohorts.yaml and the neo-primes and scaled entrants in "
    "config/neo_primes.yaml. Assignee names are matched with the same patterns as the rest of the research; the "
    "matched names are listed per company so false matches can be spotted and the patterns tightened.",
    "All US patent filings count, not only defense-relevant ones. Unit: a distinct invention (one application; its "
    "publication and grant count once). Any assignee position counts; a jointly owned invention counts for each owner.",
    "Filing years are those complete after the ~18-month publication lag. The grant rate uses only filing years whose "
    "examination is mostly complete.",
    "Original-owner view: a firm acquired during the window (e.g. Aerojet Rocketdyne, FLIR, Dynetics) keeps its own "
    "patents, so primes' totals exclude patents of firms they later bought.",
    "Applications often name no owner until grant (about a third of recent applications have none), which "
    "undercounts recent years for every company, and firms that file without an assignee more than others.",
    "Intensity = inventions per $1B of DoD obligations (contracts + Other Transactions) over the same fiscal years. "
    "Traditional primes have large commercial businesses (GE, Honeywell, Boeing commercial aircraft), so their "
    "all-patent intensity overstates their defense research; the defense-core intensity is the closer comparison.",
    "Forward citations are counted only for defense-relevant grants (PatentsView, through 2024), excluding citations "
    "by the company itself. They are a signal of influence in the patent literature, not of value or use.",
    "Patents measure patented invention only. Software and autonomy firms often rely on trade secrets, and classified "
    "work is not published, so a small portfolio is not evidence of little research.",
]
