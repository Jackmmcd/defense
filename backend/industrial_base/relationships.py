"""Evidence-typed technology-transfer relationships (research.relationships).

Every edge has an explicit type, an evidence level and its sources:

  confirmed            explicit authoritative documentation of THIS relationship (a patent record naming the
                       assignee, an FPDS/USAspending award naming the recipient, a reported subaward, an acquisition
                       in a press release or SEC filing, a citation printed on a patent)
  supported_candidate  several pieces of evidence point to the relationship but a critical link is unverified
                       (e.g. an acquisition is confirmed, but the transfer of a specific patent is not recorded here)
  exploratory          similarity of technology, timing or companies suggests a connection worth checking
  unresolved           not enough evidence either way
  rejected             evidence contradicts it

Edges never imply that a patent was incorporated into a product bought under a contract. Pathways (inventor ->
producer in one market) are summarized from edges, at the level of their weakest required link, and statistics
labelled "confirmed transfer" may only count pathways whose every link is confirmed.
"""
from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.db import get_engine
from backend.industrial_base.cohorts import acquisitions, classify, is_consortium_manager
from backend.industrial_base.pilot import MARKETS, market_applications

log = logging.getLogger("industrial_base.relationships")
LEVELS = ("confirmed", "supported_candidate", "exploratory", "unresolved", "rejected")
PATENT_URL = "https://patents.google.com/patent/US{}"


def _edge(conn, market, src_kind, src_key, src_label, rel, dst_kind, dst_key, dst_label, level, when=None,
          evidence=None, sources=None, method=""):
    conn.execute(text("""
        INSERT INTO research.relationships (market, src_kind, src_key, src_label, rel_type, dst_kind, dst_key, dst_label,
                                            evidence_level, observed_date, evidence, sources, method)
        VALUES (:m, :sk, :skey, :sl, :r, :dk, :dkey, :dl, :lv, :d, CAST(:ev AS jsonb), :src, :meth)
        ON CONFLICT ON CONSTRAINT uq_relationship DO UPDATE SET evidence_level = EXCLUDED.evidence_level,
            evidence = EXCLUDED.evidence, sources = EXCLUDED.sources, observed_date = EXCLUDED.observed_date,
            market = coalesce(research.relationships.market, EXCLUDED.market)"""),
        {"m": market, "sk": src_kind, "skey": src_key, "sl": src_label, "r": rel, "dk": dst_kind, "dkey": dst_key,
         "dl": dst_label, "lv": level, "d": when, "ev": json.dumps(evidence or {}, default=str), "src": sources or [],
         "meth": method})


def build(market: str = "directed_energy") -> dict:
    """Rebuild the market's edges from the data already loaded (no network)."""
    eng = get_engine()
    stats = Counter()
    from backend.db import SessionLocal
    session = SessionLocal()
    try:
        apps = market_applications(session, market)
        patents = session.execute(text("""
            SELECT DISTINCT d.doc_id, d.kind, d.application_id, d.filing_date, d.title, f.first_assignee_name AS owner, f.dod_funded
            FROM patents.documents d JOIN patents.doc_flags f ON f.kind = d.kind AND f.doc_id = d.doc_id
            WHERE d.application_id = ANY(:apps) AND d.kind = 'g' AND f.filing_year >= 2010"""), {"apps": list(apps)}).mappings().all()
        awards = session.execute(text("""
            SELECT generated_id, award_id, award_kind, recipient_name, amount, start_date, stage, description, awarding_subagency
            FROM research.market_awards WHERE market = :m"""), {"m": market}).mappings().all()
        ots = session.execute(text("""
            SELECT piid, vendor_name, parent_uei_name, type_of_agreement, total_obligated_amount, award_signed_date, description, fpds_url
            FROM fpds_ot_agreements WHERE description ~* :t"""), {"t": MARKETS[market]["text"]}).mappings().all()
    finally:
        session.close()

    with eng.begin() as conn:
        # only the edge types rebuilt here; subawards and citation edges come from their own steps
        conn.execute(text("""DELETE FROM research.relationships WHERE (market = :m OR market IS NULL) AND rel_type IN
                             ('original_assignee', 'owner_after_acquisition', 'acquired', 'prime_recipient',
                              'ot_recipient', 'ot_performer')"""), {"m": market})
        # 1. original assignee (patent record) and, after a confirmed acquisition, the candidate later owner
        acq = acquisitions()
        for p in patents:
            if not p["owner"]:
                continue
            o = classify(p["owner"], on=p["filing_date"])
            _edge(conn, market, "company", o.group, o.group, "original_assignee", "patent", p["doc_id"],
                  p["title"], "confirmed", p["filing_date"],
                  {"assignee_as_printed": p["owner"], "cohort": o.cohort, "dod_funded": p["dod_funded"]},
                  [PATENT_URL.format(p["doc_id"])], "USPTO PatentsView first-listed assignee")
            stats["original_assignee"] += 1
            for a in acq:
                if a.rx.search(p["owner"]):
                    _edge(conn, market, "patent", p["doc_id"], p["title"], "owner_after_acquisition", "company",
                          a.acquirer, a.acquirer, "supported_candidate", a.effective,
                          {"acquired": a.acquired, "acquisition_effective": a.effective,
                           "missing_link": "patent reassignment not verified against USPTO assignment records"},
                          list(a.sources), "acquisition of the original assignee (config/corporate_events.yaml)")
                    stats["owner_after_acquisition"] += 1
        # 2. acquisitions themselves
        for a in acq:
            _edge(conn, None, "company", classify(a.acquirer).group, a.acquirer, "acquired", "company", a.acquired,
                  a.acquired, "confirmed", a.effective, {"technology": a.technology}, list(a.sources),
                  "company press release or SEC filing")
            stats["acquired"] += 1
        # 3. prime recipients of awards and agreements in the market
        for w in awards:
            o = classify(w["recipient_name"], on=w["start_date"])
            _edge(conn, market, "company", o.group, o.group, "prime_recipient", "award", w["generated_id"],
                  (w["description"] or "")[:200], "confirmed", w["start_date"],
                  {"award_id": w["award_id"], "kind": w["award_kind"], "stage": w["stage"], "amount": w["amount"],
                   "recipient_as_reported": w["recipient_name"], "cohort": o.cohort, "agency": w["awarding_subagency"]},
                  [f"https://www.usaspending.gov/award/{w['generated_id']}"], "USAspending award record")
            stats["prime_recipient"] += 1
        for t in ots:
            name = t["parent_uei_name"] or t["vendor_name"]
            o = classify(name, on=t["award_signed_date"])
            stage = "prototype" if "PROTOTYPE" in (t["type_of_agreement"] or "") else "production" if "PRODUCTION" in (t["type_of_agreement"] or "") else "unknown"
            if is_consortium_manager(t["vendor_name"]) or is_consortium_manager(t["parent_uei_name"]):
                # FPDS names the consortium manager; the performing company is not in the record
                _edge(conn, market, "company", "(performer unresolved)", "(performer unresolved)", "ot_performer",
                      "agreement", t["piid"], (t["description"] or "")[:200], "unresolved", t["award_signed_date"],
                      {"stage": stage, "obligated": t["total_obligated_amount"], "consortium_manager": t["vendor_name"],
                       "next_step": "identify the performer from the program office, consortium announcement or press"},
                      [t["fpds_url"]] if t["fpds_url"] else [], "FPDS Other Transaction record (consortium manager as vendor)")
                stats["ot_performer_unresolved"] += 1
                continue
            _edge(conn, market, "company", o.group, o.group, "ot_recipient", "agreement", t["piid"],
                  (t["description"] or "")[:200], "confirmed", t["award_signed_date"],
                  {"stage": stage, "obligated": t["total_obligated_amount"], "vendor_as_reported": t["vendor_name"],
                   "cohort": o.cohort}, [t["fpds_url"]] if t["fpds_url"] else [], "FPDS Other Transaction record")
            stats["ot_recipient"] += 1
    return dict(stats)


def add_citation_edges(market: str = "directed_energy") -> dict:
    """Citations of the market's granted patents by OTHER organizations' patents: the citation is a confirmed fact;
    the company-level knowledge-transfer reading is exploratory."""
    eng = get_engine()
    stats = Counter()
    with eng.begin() as conn:
        rows = conn.execute(text("""
            SELECT r.dst_key AS cited, r.src_key AS cited_group, c.citing_patent, c.category, dg.issue_date AS citation_date,
                   (SELECT coalesce(a.raw_organization, a.organization) FROM patents.assignees a
                     WHERE a.kind = 'g' AND a.doc_id = c.citing_patent ORDER BY a.seq LIMIT 1) AS citing_owner
            FROM research.relationships r JOIN research.citations c ON c.cited_patent = r.dst_key
            JOIN patents.documents dg ON dg.kind = 'g' AND dg.doc_id = c.citing_patent   -- citing patent's grant date
            WHERE r.market = :m AND r.rel_type = 'original_assignee'"""), {"m": market}).mappings().all()
        pair = defaultdict(lambda: {"n": 0, "applicant": 0, "examiner": 0, "other": 0, "first": None, "examples": []})
        for r in rows:
            if not r["citing_owner"]:
                continue
            b = classify(r["citing_owner"], on=r["citation_date"])
            if b.group == r["cited_group"]:
                continue
            k = (b.group, r["cited_group"])
            e = pair[k]
            e["n"] += 1
            e["applicant" if "applicant" in (r["category"] or "") else "examiner" if "examiner" in (r["category"] or "") else "other"] += 1
            if r["citation_date"] and (e["first"] is None or r["citation_date"] < e["first"]):
                e["first"] = r["citation_date"]
            if len(e["examples"]) < 5:
                e["examples"].append({"citing": r["citing_patent"], "cited": r["cited"]})
            e["cohort"] = b.cohort
        for (citing_group, cited_group), e in pair.items():
            _edge(conn, market, "company", citing_group, citing_group, "cites_inventions_of", "company", cited_group,
                  cited_group, "exploratory", e["first"],
                  {"citations": e["n"], "applicant_citations": e["applicant"], "examiner_citations": e["examiner"],
                   "examples": e["examples"], "citing_cohort": e.get("cohort"),
                   "caveat": "a citation is a reference in the patent literature, not evidence of licensing or use"},
                  [PATENT_URL.format(x["citing"]) for x in e["examples"]], "PatentsView g_us_patent_citation")
            stats["cites_inventions_of"] += 1
    return dict(stats)


def fetch_subawards(market: str = "directed_energy", max_awards: int = 150) -> dict:
    """Reported first-tier subawards under the market's largest prime contracts (USAspending / FSRS).
    Absence of a reported subaward is not evidence of no commercial relationship."""
    from backend.enrichment.usaspending import UsaspendingClient
    from backend.industrial_base.procurement import _call
    eng = get_engine()
    with eng.connect() as conn:
        primes = conn.execute(text("""
            SELECT generated_id, award_id, recipient_name, stage FROM research.market_awards
            WHERE market = :m AND award_kind = 'contract' ORDER BY amount DESC NULLS LAST LIMIT :n"""),
            {"m": market, "n": max_awards}).mappings().all()
    client = UsaspendingClient()
    stats = Counter()
    try:
        for p in primes:
            page = 1
            while page <= 5:
                d = _call(client, "subawards/", {"award_id": p["generated_id"], "limit": 100, "page": page,
                                                 "sort": "amount", "order": "desc"})
                subs = d.get("results") or []
                with eng.begin() as conn:
                    for s in subs:
                        name = s.get("recipient_name")
                        if not name:
                            continue
                        when = (s.get("action_date") or None)
                        sub = classify(name, on=date.fromisoformat(when) if when else None)
                        prime = classify(p["recipient_name"], on=date.fromisoformat(when) if when else None)
                        _edge(conn, market, "company", sub.group, sub.group, "reported_subcontractor", "award",
                              p["generated_id"], p["award_id"], "confirmed", when,
                              {"subaward_number": s.get("subaward_number"), "amount": s.get("amount"),
                               "description": (s.get("description") or "")[:300], "prime": prime.group,
                               "prime_cohort": prime.cohort, "sub_cohort": sub.cohort, "prime_stage": p["stage"]},
                              [f"https://www.usaspending.gov/award/{p['generated_id']}"], "USAspending subaward (FSRS) report")
                        stats["reported_subcontractor"] += 1
                if not (d.get("page_metadata") or {}).get("hasNext"):
                    break
                page += 1
            stats["primes_checked"] += 1
    finally:
        client.close()
    return dict(stats)


def validation(session: Session, market: str = "directed_energy") -> dict:
    """How many candidate (citation-only) inventor -> producer relationships can be verified by an independent
    confirmed link (reported subcontract either direction, or a confirmed acquisition) between the same two groups?
    Plus the known CACI / SA Photonics acquisition as a reconstruction test."""
    e = session.execute(text("SELECT src_key, rel_type, dst_key, evidence FROM research.relationships WHERE market = :m OR market IS NULL"),
                        {"m": market}).all()
    producers = {s for s, r, _, _ in e if r in ("prime_recipient", "ot_recipient")}
    sub_pairs = set()
    for s, r, d, ev in e:
        if r == "reported_subcontractor":
            sub_pairs.add(frozenset((s, (ev or {}).get("prime"))))
    acq_pairs = {frozenset((s, d)) for s, r, d, _ in e if r == "acquired"}
    cands = [(s, d) for s, r, d, _ in e if r == "cites_inventions_of" and s in producers]
    verified = [(s, d) for s, d in cands if frozenset((s, d)) in sub_pairs or any(
        frozenset((s, a)) in acq_pairs or frozenset((d, a)) in acq_pairs for a in [s, d])]
    # reconstruction test: does the system recover CACI <- SA Photonics from records alone?
    sap = session.execute(text("""
        SELECT count(DISTINCT f.doc_id) FROM patents.doc_flags f WHERE f.kind = 'g' AND f.first_assignee_name ~* 'sa photonics'""")).scalar()
    sap_cited_by_caci = session.execute(text("""
        SELECT count(*) FROM research.citations c JOIN patents.doc_flags f ON f.kind = 'g' AND f.doc_id = c.cited_patent
        JOIN patents.assignees a ON a.kind = 'g' AND a.doc_id = c.citing_patent AND a.seq = 0
        WHERE f.first_assignee_name ~* 'sa photonics' AND coalesce(a.raw_organization, a.organization) ~* '\\mcaci\\M'""")).scalar()
    return {"candidate_relationships": len(cands), "verified_by_independent_link": len(verified),
            "verified_share": round(100 * len(verified) / len(cands), 1) if cands else None,
            "verified_examples": [{"citing_producer": s, "cited_inventor": d} for s, d in verified[:10]],
            "caci_sa_photonics_test": {"sa_photonics_defense_relevant_grants": sap, "cited_by_caci_patents": sap_cited_by_caci,
                                       "acquisition_recorded": any("SA Photonics" in d for _, r, d, _ in e if r == "acquired"),
                                       "reading": "the acquisition is recovered from the sourced events file; whether SA Photonics "
                                                  "patents later appear in CACI-delivered systems is not observable in public records"}}


def pathways(session: Session, market: str = "directed_energy") -> dict:
    """For each smaller inventor in the market (cohort other / neo-prime, >= 2 granted market patents), what links it
    to procurement: direct prime awards, reported subcontracts, acquisition by a producer, citation by producers.
    Classified at the strength of the evidence available:
      direct_confirmed      the inventor itself holds a market prime award or OT (confirmed)
      indirect_confirmed    a confirmed acquisition by, or reported subcontract to, an organization holding market
                            production/prototype awards
      knowledge_signal      only citations by producing organizations (exploratory)
      unresolved            no observable link (NOT evidence of failure)"""
    edges = session.execute(text("SELECT * FROM research.relationships WHERE market = :m OR market IS NULL"),
                            {"m": market}).mappings().all()
    owners = Counter()
    cohort = {}
    for e in edges:
        if e["rel_type"] == "original_assignee":
            owners[e["src_key"]] += 1
            cohort[e["src_key"]] = (e["evidence"] or {}).get("cohort")
    producers: dict[str, list] = defaultdict(list)
    for e in edges:
        if e["rel_type"] in ("prime_recipient", "ot_recipient"):
            producers[e["src_key"]].append({"id": e["dst_key"], "stage": (e["evidence"] or {}).get("stage"),
                                            "amount": (e["evidence"] or {}).get("amount") or (e["evidence"] or {}).get("obligated")})
    acquired_by = {e["dst_key"]: e for e in edges if e["rel_type"] == "acquired"}
    subs = defaultdict(list)
    for e in edges:
        if e["rel_type"] == "reported_subcontractor":
            subs[e["src_key"]].append(e)
    cited_by = defaultdict(list)
    for e in edges:
        if e["rel_type"] == "cites_inventions_of":
            cited_by[e["dst_key"]].append(e)
    out = []
    for g, n in owners.items():
        if cohort.get(g) not in ("other", "neo_prime") or n < 2:
            continue
        rec = {"inventor": g, "cohort": cohort.get(g), "market_patents": n, "direct_awards": producers.get(g, []),
               "acquired_by": None, "subcontracts": [], "cited_by_producers": []}
        acq = next((v for k, v in acquired_by.items() if k.upper() in g.upper() or g.upper() in k.upper()), None)
        if acq:
            rec["acquired_by"] = {"acquirer": acq["src_label"], "effective": acq["observed_date"], "sources": acq["sources"],
                                  "acquirer_market_awards": len(producers.get(acq["src_key"], []))}
        rec["subcontracts"] = [{"prime": (s["evidence"] or {}).get("prime"), "award": s["dst_label"],
                                "amount": (s["evidence"] or {}).get("amount"), "date": s["observed_date"]} for s in subs.get(g, [])
                               if (s["evidence"] or {}).get("prime") != g]          # intra-group subawards are not transfer
        rec["cited_by_producers"] = [{"citing": c["src_key"], "citations": (c["evidence"] or {}).get("citations"),
                                      "producer_awards": len(producers.get(c["src_key"], []))}
                                     for c in cited_by.get(g, []) if producers.get(c["src_key"])]
        if rec["direct_awards"]:
            rec["evidence"] = "direct_confirmed"
        elif (rec["acquired_by"] and rec["acquired_by"]["acquirer_market_awards"]) or rec["subcontracts"]:
            rec["evidence"] = "indirect_confirmed"
        elif rec["cited_by_producers"]:
            rec["evidence"] = "knowledge_signal"
        else:
            rec["evidence"] = "unresolved"
        out.append(rec)
    summary = Counter(r["evidence"] for r in out)
    return {"market": market, "inventors": sorted(out, key=lambda r: -r["market_patents"]), "summary": dict(summary)}
