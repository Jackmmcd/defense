"""Field-level agreement between the weekly-XML parser and PatentsView on a week both cover (December 2024).

Run:  python -m backend.patents.validate_bulk <weekly zip> <g|p>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import text

from backend.db import SessionLocal
from backend.patents.load import cpc_prefixes
from backend.patents.uspto_bulk import _docs, parse


def compare(path: Path, kind: str) -> dict:
    pre = cpc_prefixes()
    ours = {}
    for raw in _docs(path):
        d = parse(raw, kind, pre)
        if d:
            ours[d["doc"][1]] = d
    s = SessionLocal()
    ids = list(ours)
    pv_docs = {r[0]: r for r in s.execute(text("""
        select doc_id, filing_date::text, issue_date::text, patent_type, application_id from patents.documents
        where kind = :k and source_file is null and doc_id = any(:ids)"""), {"k": kind, "ids": ids})}
    pv_cpc = dict(s.execute(text("select doc_id, cpc_group from patents.cpc_first where kind = :k and doc_id = any(:ids)"),
                            {"k": kind, "ids": ids}).all())
    pv_asg = {}
    for doc_id, org, typ in s.execute(text("""select doc_id, organization, assignee_type from patents.assignees
                                              where kind = :k and doc_id = any(:ids) order by doc_id, seq"""),
                                      {"k": kind, "ids": ids}):
        pv_asg.setdefault(doc_id, []).append((org, typ))
    pv_gov = {r[0] for r in s.execute(text("select doc_id from patents.gov_interest where kind = :k and doc_id = any(:ids)"),
                                      {"k": kind, "ids": ids})}
    m = {"parsed": len(ours), "in_patentsview": 0, "filing_date_eq": 0, "issue_date_eq": 0, "application_id_eq": 0,
         "first_cpc_eq": 0, "first_cpc_compared": 0, "assignee_presence_eq": 0, "first_org_eq": 0, "first_org_compared": 0,
         "assignee_type_eq": 0, "gov_both": 0, "gov_ours_only": 0, "gov_pv_only": 0}
    examples = {"gov_pv_only": [], "gov_ours_only": [], "first_cpc_ne": [], "first_org_ne": []}
    for doc_id, d in ours.items():
        pv = pv_docs.get(doc_id)
        if not pv:
            continue
        m["in_patentsview"] += 1
        _, _, app_id, _, filing, issue, *_ = d["doc"]
        m["filing_date_eq"] += filing == pv[1]
        m["issue_date_eq"] += issue == pv[2]
        m["application_id_eq"] += (app_id or "") == (pv[4] or "")
        if doc_id in pv_cpc and d["cpc"]:
            m["first_cpc_compared"] += 1
            if d["cpc"][0][4] == pv_cpc[doc_id]:
                m["first_cpc_eq"] += 1
            elif len(examples["first_cpc_ne"]) < 5:
                examples["first_cpc_ne"].append((doc_id, d["cpc"][0][4], pv_cpc[doc_id]))
        pa = pv_asg.get(doc_id, [])
        m["assignee_presence_eq"] += bool(pa) == bool(d["assignees"])
        if pa and d["assignees"] and pa[0][0] and d["assignees"][0][2]:
            m["first_org_compared"] += 1
            if pa[0][0].strip().lower() == d["assignees"][0][2].strip().lower():
                m["first_org_eq"] += 1
            elif len(examples["first_org_ne"]) < 8:
                examples["first_org_ne"].append((doc_id, d["assignees"][0][2], pa[0][0]))
            m["assignee_type_eq"] += pa[0][1] == d["assignees"][0][5]
        g_ours, g_pv = bool(d["statement"]), doc_id in pv_gov
        key = "gov_both" if g_ours and g_pv else "gov_ours_only" if g_ours else "gov_pv_only" if g_pv else None
        if key:
            m[key] += 1
            if key != "gov_both" and len(examples[key]) < 6:
                examples[key].append(doc_id)
    n = m["in_patentsview"] or 1
    rates = {k: round(m[k] / n, 4) for k in ("filing_date_eq", "issue_date_eq", "application_id_eq", "assignee_presence_eq")}
    rates["first_cpc_eq"] = round(m["first_cpc_eq"] / max(1, m["first_cpc_compared"]), 4)
    rates["first_org_eq"] = round(m["first_org_eq"] / max(1, m["first_org_compared"]), 4)
    rates["assignee_type_eq"] = round(m["assignee_type_eq"] / max(1, m["first_org_compared"]), 4)
    g = m["gov_both"] + m["gov_ours_only"] + m["gov_pv_only"]
    rates["gov_statement_agreement"] = round(m["gov_both"] / max(1, g), 4)
    return {"file": path.name, "kind": kind, "counts": m, "rates": rates, "examples": examples}


if __name__ == "__main__":
    print(json.dumps(compare(Path(sys.argv[1]), sys.argv[2]), indent=1, default=str))
