"""Research question 5 (association, not causation): is an organization's defense-core patent portfolio associated
with its LATER DoD procurement?

Panel: organizations (corporate groups, original-owner view) with at least one defense-core invention filed in the
early window; outcome = DoD contract obligations in the later fiscal years (USAspending top-1,000 recipients per
year and scope, so small recipients appear as zero). Lagged by construction (patents before obligations). Reported
by cohort and by portfolio size, with a rank correlation. Universities and government are excluded.

Not a bid-to-win analysis: public records do not list unsuccessful offerors, and a patent holder may not
manufacture, meet security requirements, have capacity, or choose to compete.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.industrial_base.cohorts import classify
from backend.industrial_base.invention import DEFINITIONS

EARLY = (2016, 2019)
LATER_FY = (2020, 2026)
BUCKETS = ((1, 1, "1"), (2, 4, "2-4"), (5, 19, "5-19"), (20, 10**9, "20+"))


def _rank(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) < 10:
        return None
    rx, ry = _rank(x), _rank(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 3) if den else None


def association(session: Session, invs, scope: str = "all") -> dict:
    patents: Counter = Counter()
    cohort: dict[str, str] = {}
    for i in invs:
        if EARLY[0] <= i.year <= EARLY[1] and DEFINITIONS["defense_core"](i.flags) and i.owner:
            o = classify(i.owner, on=date(i.year, 7, 1))
            if o.cohort in ("government", "university"):
                continue
            patents[o.group] += 1
            cohort[o.group] = o.cohort
    dollars: dict[str, float] = defaultdict(float)
    for fy, name, amount in session.execute(text("""SELECT fiscal_year, recipient_name, amount FROM research.recipient_obligations
                                                    WHERE scope = :s AND fiscal_year BETWEEN :a AND :b"""),
                                            {"s": scope, "a": LATER_FY[0], "b": LATER_FY[1]}):
        dollars[classify(name, on=date(fy, 3, 31)).group] += float(amount or 0)
    groups = list(patents)
    out_c = {}
    for c in sorted(set(cohort.values())):
        gs = [g for g in groups if cohort[g] == c]
        out_c[c] = {"organizations": len(gs), "with_later_obligations": sum(1 for g in gs if dollars.get(g, 0) > 0),
                    "share_with_obligations": round(100 * sum(1 for g in gs if dollars.get(g, 0) > 0) / len(gs), 1) if gs else 0,
                    "later_obligations": round(sum(dollars.get(g, 0) for g in gs))}
    out_b = []
    for lo, hi, label in BUCKETS:
        gs = [g for g in groups if lo <= patents[g] <= hi and cohort[g] != "traditional"]
        with_ob = [g for g in gs if dollars.get(g, 0) > 0]
        out_b.append({"patents": label, "organizations": len(gs), "with_later_obligations": len(with_ob),
                      "share_with_obligations": round(100 * len(with_ob) / len(gs), 1) if gs else 0,
                      "median_obligations_if_any": round(sorted(dollars[g] for g in with_ob)[len(with_ob) // 2]) if with_ob else 0})
    non_trad = [g for g in groups if cohort[g] != "traditional"]
    return {"early_window": list(EARLY), "later_fiscal_years": list(LATER_FY), "scope": scope,
            "by_cohort": out_c, "by_portfolio_size_excluding_primes": out_b,
            "spearman_patents_vs_later_obligations_excluding_primes":
                spearman([patents[g] for g in non_trad], [dollars.get(g, 0) for g in non_trad]),
            "note": "association only; outcome observed only for the top 1,000 DoD recipients per year"}
