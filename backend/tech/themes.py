"""Semantic themes inside each technology area (`tech-build --steps themes`).

For every DoD Critical Technology Area we take the area's defense patent applications (term scope: defense CPC, DoD-
funded or US-government-owned; by filing year) and its tagged contract announcements, represent each document by the
1-3 word terms of its title/abstract (patents) or cleaned announcement + USAspending description (contracts), weight
them TF-IDF, and factor the matrix with non-negative matrix factorisation (NMF). Each NMF component is a "theme": a
group of terms that co-occur, e.g. inside AI/autonomy "object detection · image · neural network" vs "swarm · unmanned
aerial vehicle · formation". Because patents and contracts are fitted together in one model, a theme's patent and
contract counts are directly comparable: a theme can be patent-heavy (invention without procurement yet), contract-
heavy (buying without much defense patenting) or both.

Everything is deterministic (fixed seed) and uses numpy only. A document is assigned to its strongest theme when that
theme holds at least MIN_SHARE of its weight; weaker documents stay unassigned (counted in the model metadata).
"""
from __future__ import annotations

import json
import logging
import math
from collections import Counter, defaultdict

import numpy as np
from sqlalchemy import text

from backend.db import get_engine
from backend.patents.load import copy_rows
from backend.tech import taxonomy as tx
from backend.tech.build import TERM_SCOPE_SQL, _terms, contract_body

log = logging.getLogger("tech.themes")
SEED = 2026
MAX_PATENT_VOCAB, MAX_CONTRACT_VOCAB = 1800, 600
MAX_FIT_PATENTS, MAX_FIT_CONTRACTS = 15000, 4000
ITERATIONS = 300
MIN_SHARE = 0.3
AWARD_FILTER = "a.published_at is not null and a.action_type <> 'correction'"
# Phrases that carry no technology meaning in this corpus (a term is dropped when it contains one as whole words).
# Patents: claim/abstract scaffolding. Contracts: who/where/how-bought language that survives cleaning.
PATENT_STOP = frozenset("""
determining whether determine determined determines coupled connected disposed attached thereto receive received
receives generating generated performing perform performed multiple end body position assembly data information
based seq id unit units element elements member members portion operation operations output input value values
one or include thereof selected configured having least approach approaches technique techniques
""".split())
CONTRACT_STOP = frozenset("""
department defense base center agency government federal united states u.s office headquarters facility facilities
naval navy army marine corps development research engineering period production agreement basic ordering issued
involves face brings evolution integration management maintenance sustainment technical test design capabilities
capability develop operations technology military foreign sales fms phase logistics program services support
hardware materials material equipment various related associated new including provide provides
""".split()) | {"air force", "air force base", "space force", "missile defense agency"}


# applied to the joint vocabulary: procurement/award scaffolding and place names that leak from modification text
JOINT_STOP = frozenset("""
period agreement ordering issued involves face brings fms awardees awardee compete two-year three-year five-year
opportunity bring announcement performer broad code louis missouri co st inc corp llc california virginia texas
florida maryland arizona massachusetts colorado alabama ohio online portal synopsized expire expires during
""".split()) | {"foreign military", "military sales"}


def _stopped(term: str, stop: frozenset) -> bool:
    words = term.split()
    return any(w in stop for w in words) or any(f" {p} " in f" {term} " for p in stop if " " in p)


def n_themes(n_fit: int) -> int:
    return 10 if n_fit >= 6000 else 8 if n_fit >= 2000 else 6 if n_fit >= 600 else 4 if n_fit >= 200 else 0


def nmf(X: np.ndarray, k: int, iterations: int = ITERATIONS, seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    """Frobenius NMF by multiplicative updates (Lee & Seung) with a seeded non-negative random start."""
    rng = np.random.default_rng(seed)
    n, m = X.shape
    scale = math.sqrt(max(float(X.mean()), 1e-9) / k)
    W = (scale * rng.random((n, k)) + 1e-4).astype(np.float32)
    H = (scale * rng.random((k, m)) + 1e-4).astype(np.float32)
    eps = np.float32(1e-9)
    for _ in range(iterations):
        H *= (W.T @ X) / (W.T @ W @ H + eps)
        W *= (X @ H.T) / (W @ (H @ H.T) + eps)
    return W, H


def project(X: np.ndarray, H: np.ndarray, iterations: int = 80) -> np.ndarray:
    """Weights of new rows on fixed themes H (same multiplicative update, H held constant)."""
    eps = np.float32(1e-9)
    HHt = H @ H.T
    XHt = X @ H.T
    W = np.maximum(XHt, 0) + np.float32(1e-4)
    for _ in range(iterations):
        W *= XHt / (W @ HHt + eps)
    return W


def label_terms(vocab: list[str], weights: np.ndarray, n: int = 8) -> list[tuple[str, float]]:
    """Top terms of one theme, skipping a term contained in (or containing) a higher-ranked one."""
    out: list[tuple[str, float]] = []
    for j in np.argsort(-weights):
        if weights[j] <= 0 or len(out) >= n:
            break
        t = vocab[j]
        if any(f" {t} " in f" {k} " or f" {k} " in f" {t} " for k, _ in out):
            continue
        out.append((t, float(weights[j])))
    return out


def _vocab(sets: list[set[str]], limit: int, min_df: int, max_frac: float, stop=frozenset()) -> list[str]:
    df = Counter()
    for s in sets:
        df.update(s)
    n = max(len(sets), 1)
    cand = [(t, c) for t, c in df.items() if c >= min_df and c <= max_frac * n
            and not _stopped(t, stop)]
    cand.sort(key=lambda x: (-x[1], x[0]))
    return [t for t, _ in cand[:limit]]


def _matrix(sets: list[set[str]], index: dict[str, int], idf: np.ndarray) -> np.ndarray:
    X = np.zeros((len(sets), len(index)), dtype=np.float32)
    for i, s in enumerate(sets):
        cols = [index[t] for t in s if t in index]
        if cols:
            X[i, cols] = idf[cols]
    norms = np.linalg.norm(X, axis=1, keepdims=True)
    np.divide(X, norms, out=X, where=norms > 0)
    return X


def _load(c, area: str):
    pats = c.execute(text(f"""
        SELECT d.doc_id, extract(year from d.filing_date)::int, d.title, coalesce(d.title, '') || '. ' || coalesce(ab.abstract, '')
        FROM tech.patent_areas t
        JOIN patents.doc_flags f ON f.kind = t.kind AND f.doc_id = t.doc_id
        JOIN patents.documents d ON d.kind = t.kind AND d.doc_id = t.doc_id
        LEFT JOIN patents.abstracts ab ON ab.kind = t.kind AND ab.doc_id = t.doc_id
        WHERE t.kind = 'p' AND t.area = :a AND d.filing_date IS NOT NULL AND {TERM_SCOPE_SQL}
        ORDER BY d.doc_id"""), {"a": area}).all()
    cons = c.execute(text(f"""
        SELECT a.id, extract(year from a.announcement_date)::int, a.raw_text, a.program_name, e.description,
               a.counted_value
        FROM tech.award_areas t JOIN award_actions a ON a.id = t.award_action_id
        LEFT JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.source = 'usaspending'
                                         AND e.match_status = 'matched'
        WHERE t.area = :a AND a.announcement_date IS NOT NULL AND {AWARD_FILTER}
        ORDER BY a.id"""), {"a": area}).all()
    return pats, cons


def _theme_area(c, area: str, out: dict) -> None:
    pats, cons = _load(c, area)
    seen: set[int] = set()
    uniq = []
    for r in pats:                          # continuations/divisionals often repeat one title+abstract: count once
        h = hash(" ".join(r[3].lower().split()))
        if h not in seen:
            seen.add(h)
            uniq.append(r)
    out["duplicates"][area] = len(pats) - len(uniq)
    pats = uniq
    p_sets = [_terms(t) for _, _, _, t in pats]
    c_text = [" ".join(x for x in (contract_body(raw), prog, usa) if x) for _, _, raw, prog, usa, _ in cons]
    c_sets = [_terms(t) for t in c_text]

    # per-area term series (emerging language inside the area)
    term_rows: list[tuple] = []
    for source, sets, years, limit, min_df, stop in (
            ("patent", p_sets, [y for _, y, _, _ in pats], 15000, 10, PATENT_STOP),
            ("contract", c_sets, [y for _, y, *_ in cons], 5000, 4, CONTRACT_STOP)):
        keep = set(_vocab(sets, limit, min_df, 1.0, stop))
        counts: dict[tuple[int, str], int] = defaultdict(int)
        for y, s in zip(years, sets):
            counts[(y, "__docs__")] += 1
            for t in s & keep:
                counts[(y, t)] += 1
        term_rows.extend((area, source, y, t, v) for (y, t), v in counts.items())
    out["term_rows"].extend(term_rows)

    rng = np.random.default_rng(SEED)
    fit_p = sorted(rng.permutation(len(pats))[:MAX_FIT_PATENTS].tolist()) if pats else []
    fit_c = sorted(rng.permutation(len(cons))[:MAX_FIT_CONTRACTS].tolist()) if cons else []
    k = n_themes(len(fit_p) + len(fit_c))
    if not k:
        out["models"][area] = {"skipped": "too few documents", "patents": len(pats), "contracts": len(cons)}
        return
    pv = _vocab([p_sets[i] for i in fit_p], MAX_PATENT_VOCAB, max(8, len(fit_p) // 1000), 0.3, PATENT_STOP)
    cv = _vocab([c_sets[i] for i in fit_c], MAX_CONTRACT_VOCAB, max(3, len(fit_c) // 500), 0.4, CONTRACT_STOP)
    vocab = sorted(t for t in set(pv) | set(cv) if not _stopped(t, JOINT_STOP))
    index = {t: j for j, t in enumerate(vocab)}
    fit_sets = [p_sets[i] for i in fit_p] + [c_sets[i] for i in fit_c]
    df = np.zeros(len(vocab), dtype=np.float32)
    for s in fit_sets:
        cols = [index[t] for t in s if t in index]
        df[cols] += 1
    idf = (np.log((1 + len(fit_sets)) / (1 + df)) + 1).astype(np.float32)
    Xf = _matrix(fit_sets, index, idf)
    W, H = nmf(Xf, k)
    err = float(np.linalg.norm(Xf - W @ H) / max(np.linalg.norm(Xf), 1e-9))
    hn = np.linalg.norm(H, axis=1)
    hn[hn == 0] = 1

    def assign(sets):
        best, share = np.full(len(sets), -1), np.zeros(len(sets), dtype=np.float32)
        for lo in range(0, len(sets), 8000):
            X = _matrix(sets[lo:lo + 8000], index, idf)
            Wb = project(X, H) * hn
            tot = Wb.sum(axis=1)
            arg = Wb.argmax(axis=1)
            sh = np.where(tot > 0, Wb[np.arange(len(arg)), arg] / np.maximum(tot, 1e-9), 0)
            ok = (sh >= MIN_SHARE) & (X.sum(axis=1) > 0)
            best[lo:lo + 8000] = np.where(ok, arg, -1)
            share[lo:lo + 8000] = sh
        return best, share

    pb, ps = assign(p_sets)
    cb, cs = assign(c_sets)

    year_docs: dict[tuple, list] = defaultdict(lambda: [0, 0.0])
    for (doc, y, _, _), th in zip(pats, pb):
        if th >= 0:
            year_docs[(int(th), "patent", y)][0] += 1
    for (aid, y, _, _, _, val), th in zip(cons, cb):
        if th >= 0:
            r = year_docs[(int(th), "contract", y)]
            r[0] += 1
            r[1] += float(val or 0)
    out["year_rows"].extend((area, th, src, y, n, (v if src == "contract" else None))
                            for (th, src, y), (n, v) in year_docs.items())

    recent_from = max([y for _, y, *_ in pats] + [y for _, y, *_ in cons] + [0]) - 6
    for th in range(k):
        terms = label_terms(vocab, H[th] / hn[th])
        n_p, n_c = int((pb == th).sum()), int((cb == th).sum())
        out["theme_rows"].append((area, th, " · ".join(t for t, _ in terms[:3]), [t for t, _ in terms],
                                  [round(w, 4) for _, w in terms], n_p, n_c,
                                  json.dumps({"k": k, "fit_patents": len(fit_p), "fit_contracts": len(fit_c),
                                              "vocabulary": len(vocab), "relative_error": round(err, 4),
                                              "seed": SEED, "iterations": ITERATIONS, "min_share": MIN_SHARE})))
        for src, rows, best, share, ref, title in (
                ("patent", pats, pb, ps, lambda r: r[0], lambda r: r[2]),
                ("contract", cons, cb, cs, lambda r: str(r[0]), None)):
            idx = [i for i in np.where(best == th)[0] if rows[i][1] >= recent_from]
            idx.sort(key=lambda i: -share[i])
            for rank, i in enumerate(idx[:6]):
                r = rows[i]
                ttl = title(r) if title else c_text[i][:300]
                out["example_rows"].append((area, th, src, ref(r), ttl, r[1], round(float(share[i]), 4), rank))
    out["models"][area] = {"k": k, "patents": len(pats), "contracts": len(cons), "vocabulary": len(vocab),
                           "relative_error": round(err, 4),
                           "patents_assigned": int((pb >= 0).sum()), "contracts_assigned": int((cb >= 0).sum())}
    log.info("themes %s: %s", area, out["models"][area])


def build_themes() -> dict:
    eng = get_engine()
    out = {"theme_rows": [], "year_rows": [], "example_rows": [], "term_rows": [], "models": {}, "duplicates": {}}
    with eng.connect() as c:
        for a in tx.areas():
            _theme_area(c, a.key, out)
    raw = eng.raw_connection()
    try:
        conn = raw.driver_connection
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.themes, tech.theme_year, tech.theme_examples, tech.area_term_year")
        copy_rows(conn, "tech.themes", ["area", "theme", "label", "terms", "weights", "patent_docs", "contract_docs",
                                        "model"], out["theme_rows"])
        copy_rows(conn, "tech.theme_year", ["area", "theme", "source", "year", "docs", "value"], out["year_rows"])
        copy_rows(conn, "tech.theme_examples", ["area", "theme", "source", "ref", "title", "year", "weight", "rank"],
                  out["example_rows"])
        copy_rows(conn, "tech.area_term_year", ["area", "source", "year", "term", "docs"], out["term_rows"])
        conn.commit()
    finally:
        raw.close()
    return {"models": out["models"], "duplicate_patent_texts": out["duplicates"], "themes": len(out["theme_rows"]), "term_rows": len(out["term_rows"])}
