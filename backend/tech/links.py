"""Content links between technology contracts and patents (`tech-build --steps links`).

For each technology area, every tagged contract announcement is compared with every patent in the same area filed
since LINK_SINCE (all defense-relevant patents, grants and applications) by cosine similarity of TF-IDF vectors over
1-3 word terms. The vocabulary is contract-centred: terms that at least two of the area's contracts use and at least
three of its patents use, minus procurement and claim scaffolding. So a link says "this patent is about what this
award buys", in the award's own words.

Two link sets are kept per award: the TOP_ANY most similar patents from anyone, and the TOP_OWN most similar among
the patents of the awardee's own corporate group (patents.doc_flags.contractor_group_ids). The second answers
"is this contract backed by the contractor's own invention?". Scores are stored raw; thresholds live in analytics.
numpy only, deterministic.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict

import numpy as np
from sqlalchemy import text

from backend.db import get_engine
from backend.patents.load import copy_rows
from backend.tech import taxonomy as tx
from backend.tech.build import _terms, contract_body
from backend.tech.themes import AWARD_FILTER, CONTRACT_STOP, JOINT_STOP, PATENT_STOP, _stopped

log = logging.getLogger("tech.links")
LINK_SINCE = 2005
TOP_ANY, TOP_OWN = 5, 3
CHUNK = 5000
MAX_VOCAB = 5000
SPECIFIC_DF = 0.02      # a single word is "specific" when at most 2% of the area's patents use it
# everyday words that make any two technical texts look alike
GENERIC = frozenset("""
reduce reduced reducing cost costs supply speed line lines range applications application components component
control controls temperature leading solid diameter signal signals vehicle vehicles high low small large improved
advanced type types level levels process processes product products quality life time rate field fields systems
power energy design new current future various capability capabilities efficient efficiency performance
utilizing utilize existing testing test tests based related support supporting provide providing
""".split())
MIN_SHARED = 2          # terms a contract and a patent must share
MIN_PATENT_TERMS = 5    # vocabulary terms a patent needs to be linkable


def _vectorise(sets, index, idf) -> np.ndarray:
    X = np.zeros((len(sets), len(index)), dtype=np.float32)
    for i, s in enumerate(sets):
        cols = [index[t] for t in s if t in index]
        if cols:
            X[i, cols] = idf[cols]
    n = np.linalg.norm(X, axis=1, keepdims=True)
    np.divide(X, n, out=X, where=n > 0)
    return X


def _merge_top(best_s, best_i, scores, offset, k):
    """Keep the k largest scores per row across chunks."""
    cand_s = np.concatenate([best_s, scores], axis=1)
    cand_i = np.concatenate([best_i, np.arange(scores.shape[1])[None, :].repeat(scores.shape[0], 0) + offset], axis=1)
    kk = min(k, cand_s.shape[1])
    part = np.argpartition(-cand_s, kk - 1, axis=1)[:, :kk]
    return np.take_along_axis(cand_s, part, 1), np.take_along_axis(cand_i, part, 1)


def link_area(c, area: str) -> list[tuple]:
    cons = c.execute(text(f"""
        SELECT a.id, a.raw_text, a.program_name, e.description,
               coalesce(array_agg(DISTINCT coalesce(co.parent_company_id, co.id)) FILTER (WHERE co.id IS NOT NULL), '{{}}')
        FROM tech.award_areas t JOIN award_actions a ON a.id = t.award_action_id
        LEFT JOIN contract_enrichments e ON e.contract_id = a.contract_id AND e.source = 'usaspending'
                                         AND e.match_status = 'matched'
        LEFT JOIN award_companies ac ON ac.award_action_id = a.id
        LEFT JOIN companies co ON co.id = ac.company_id
        WHERE t.area = :a AND {AWARD_FILTER}
        GROUP BY a.id, a.raw_text, a.program_name, e.description ORDER BY a.id"""), {"a": area}).all()
    if not cons:
        return []
    c_sets = [_terms(" ".join(x for x in (contract_body(raw), prog, usa) if x)) for _, raw, prog, usa, _ in cons]
    raw_pats = c.execute(text("""
        SELECT f.kind, f.doc_id, coalesce(f.contractor_group_ids, '{}'), d.title,
               coalesce(d.title, '') || '. ' || coalesce(ab.abstract, '')
        FROM tech.patent_areas t
        JOIN patents.doc_flags f ON f.kind = t.kind AND f.doc_id = t.doc_id
        JOIN patents.documents d ON d.kind = t.kind AND d.doc_id = t.doc_id
        LEFT JOIN patents.abstracts ab ON ab.kind = t.kind AND ab.doc_id = t.doc_id
        WHERE t.area = :a AND f.filing_year >= :y ORDER BY f.kind, f.doc_id"""), {"a": area, "y": LINK_SINCE}).all()
    # one document per invention title: a grant and its published application (or a continuation) say the same thing;
    # 'g' sorts first, so the grant is kept
    seen_titles: set[str] = set()
    pats = []
    for r in raw_pats:
        key = " ".join((r[3] or r[1]).lower().split())
        if key not in seen_titles:
            seen_titles.add(key)
            pats.append(r)
    p_sets = [_terms(r[4]) for r in pats]

    cdf, pdf = Counter(), Counter()
    for s in c_sets:
        cdf.update(s)
    for s in p_sets:
        pdf.update(s)
    stop = CONTRACT_STOP | JOINT_STOP | PATENT_STOP
    n_p = max(len(p_sets), 1)
    vocab = [t for t, n in cdf.items() if n >= 2 and pdf.get(t, 0) >= 3 and pdf[t] <= 0.2 * n_p and not _stopped(t, stop | GENERIC)]
    vocab.sort(key=lambda t: (-cdf[t], t))
    vocab = sorted(vocab[:MAX_VOCAB])
    index = {t: j for j, t in enumerate(vocab)}
    idf = np.array([np.log((1 + n_p) / (1 + pdf[t])) + 1 for t in vocab], dtype=np.float32)
    C = _vectorise(c_sets, index, idf)
    Cb = (C > 0).astype(np.float32)
    c_ok = Cb.sum(axis=1) >= MIN_SHARED

    def scores(P):
        """cosine, zeroed where fewer than MIN_SHARED terms are shared or the patent has under MIN_PATENT_TERMS
        vocabulary terms (a near-empty vector matches anything that shares its one word)."""
        Pb = (P > 0).astype(np.float32)
        S = C @ P.T
        S[(Cb @ Pb.T) < MIN_SHARED] = 0
        S[:, Pb.sum(axis=1) < MIN_PATENT_TERMS] = 0
        return S

    best_s = np.full((len(cons), 0), -1.0, dtype=np.float32)
    best_i = np.zeros((len(cons), 0), dtype=np.int64)
    for lo in range(0, len(pats), CHUNK):
        P = _vectorise(p_sets[lo:lo + CHUNK], index, idf)
        best_s, best_i = _merge_top(best_s, best_i, scores(P), lo, TOP_ANY * 2)

    by_group: dict[int, list[int]] = defaultdict(list)
    for j, r in enumerate(pats):
        for g in r[2]:
            by_group[g].append(j)

    def shared(i, j):
        """shared vocabulary terms, most specific first, with nested ones collapsed ('air-breathing' inside
        'hypersonic air-breathing' is one concept, not two)."""
        s = sorted(c_sets[i] & p_sets[j] & index.keys(), key=lambda t: (-len(t.split()), -idf[index[t]]))
        kept: list[str] = []
        for t in s:
            if not any(f" {t} " in f" {k} " for k in kept):
                kept.append(t)
        return sorted(kept, key=lambda t: -idf[index[t]])[:6]

    def specific(t):
        return " " in t or pdf[t] <= SPECIFIC_DF * n_p

    rows = []
    for i, (aid, _, _, _, groups) in enumerate(cons):
        if not c_ok[i]:
            continue
        rank = 0
        for o in np.argsort(-best_s[i]):
            j, sc = int(best_i[i, o]), float(best_s[i, o])
            if sc <= 0 or rank >= TOP_ANY:
                break
            sh = shared(i, j)
            if len(sh) < MIN_SHARED or not any(specific(t) for t in sh):
                continue
            own = bool(set(pats[j][2]) & set(groups))       # own_group = the patent belongs to the awardee's group
            rows.append((aid, area, pats[j][0], pats[j][1], own, rank, round(sc, 4), sh))
            rank += 1
        own_idx = sorted({j for g in groups for j in by_group.get(g, ())})
        if own_idx:
            sc = scores(_vectorise([p_sets[j] for j in own_idx], index, idf))[i]
            rank = 0
            for o in np.argsort(-sc)[:TOP_OWN * 3]:
                if sc[o] <= 0 or rank >= TOP_OWN:
                    break
                j = own_idx[o]                              # duplicates of the overall list are merged in build_links
                sh = shared(i, j)
                if len(sh) < MIN_SHARED or not any(specific(t) for t in sh):
                    continue
                rows.append((aid, area, pats[j][0], pats[j][1], True, rank, round(float(sc[o]), 4), sh))
                rank += 1
    log.info("links %s: %d awards x %d patents, vocabulary %d, %d rows", area, len(cons), len(pats), len(vocab), len(rows))
    return rows


def build_links() -> dict:
    eng = get_engine()
    out, all_rows = {}, []
    with eng.connect() as c:
        for a in tx.areas():
            r = link_area(c, a.key)
            out[a.key] = len(r)
            all_rows.extend(r)
    # one row per (award, area, patent): when a patent is both a top match and an own-group match, keep it as own
    dedup: dict[tuple, tuple] = {}
    for r in all_rows:
        key = (r[0], r[1], r[2], r[3])
        if key not in dedup or (r[4] and not dedup[key][4]):
            dedup[key] = r
    raw = eng.raw_connection()
    try:
        conn = raw.driver_connection
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tech.award_patent_links")
        n = copy_rows(conn, "tech.award_patent_links",
                      ["award_action_id", "area", "kind", "doc_id", "own_group", "rank", "score", "shared_terms"],
                      dedup.values())
        conn.commit()
    finally:
        raw.close()
    return {"rows": n, "by_area": out}
