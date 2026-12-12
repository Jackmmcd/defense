"""Export a read-only static snapshot of the API for the Vercel deployment.

Crawls the running API (default http://127.0.0.1:8000) and writes JSON under
storage/static_snapshot/data, sharded so the deployment stays a few thousand files.
The frontend reads it when built with VITE_STATIC=1 (frontend/src/services/staticData.ts);
the shard functions there must match the ones here.

    .venv\\Scripts\\python scripts\\export_static.py [--api URL] [--out DIR] [--workers N] [--only phase,...]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

COMPANY_SHARDS = 512
AWARD_SHARDS = 1024
OT_SHARDS = 256
LEVELS = ["confirmed", "supported_candidate", "exploratory"]
RELS = ["acquired", "reported_subcontractor", "cites_inventions_of", "owner_after_acquisition", "prime_recipient", "ot_recipient"]


def fnv1a(s: str) -> int:
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path: str, params: dict | None = None, tries: int = 3):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        for i in range(tries):
            try:
                with urllib.request.urlopen(url, timeout=600) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if i == tries - 1:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if i == tries - 1:
                    raise
            time.sleep(2 * (i + 1))


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def crawl(client: Client, keys: list, fetch, workers: int, label: str) -> dict:
    out: dict = {}
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fetch, k): k for k in keys}
        for n, f in enumerate(as_completed(futs), 1):
            k = futs[f]
            v = f.result()
            if v is not None:
                out[k] = v
            if n % 500 == 0 or n == len(keys):
                el = time.time() - t0
                print(f"  {label}: {n}/{len(keys)}  {el:.0f}s  eta {el / n * (len(keys) - n):.0f}s", flush=True)
    return out


def write_shards(out_dir: Path, name: str, items: dict, nshards: int, shard_of) -> None:
    shards: dict[int, dict] = {}
    for k, v in items.items():
        shards.setdefault(shard_of(k), {})[str(k)] = v
    for s, d in shards.items():
        dump(out_dir / name / f"{s}.json", d)
    print(f"  wrote {len(items)} {name} records into {len(shards)} shards", flush=True)


def ot_key(piid: str, ref: str | None) -> str:
    return f"{piid}|{ref or ''}"


def phase_fixed(c: Client, out: Path, workers: int) -> None:
    fixed = {
        "health": ("/api/health", None),
        "research_report": ("/api/research/report", None),
        "neo_overview": ("/api/neo/overview", None),
        "neo_priorities": ("/api/neo/priorities", None),
        "tech_missions": ("/api/tech/missions", {"kind": "p", "basis": "filing", "scope": "defense_core"}),
    }
    for lv in LEVELS:
        for rel in RELS:
            fixed[f"relationships_{lv}_{rel}"] = ("/api/research/relationships", {"level": lv, "rel_type": rel})
    for name, (path, params) in fixed.items():
        print(f"  {name}", flush=True)
        dump(out / "fixed" / f"{name}.json", c.get(path, params))
    ov = json.loads((out / "fixed" / "neo_overview.json").read_text(encoding="utf-8"))
    keys = [co["key"] for co in ov["companies"]]
    neo = crawl(c, keys, lambda k: c.get(f"/api/neo/companies/{urllib.parse.quote(k)}"), workers, "neo companies")
    for k, v in neo.items():
        dump(out / "neo" / f"{k}.json", v)


def phase_companies(c: Client, out: Path, workers: int) -> None:
    from sqlalchemy import text
    from backend.db import SessionLocal

    with SessionLocal() as db:
        ids = [r[0] for r in db.execute(text("SELECT id FROM companies ORDER BY id"))]
        aliases: dict[int, set[str]] = {}
        for cid, parent, name in db.execute(text("SELECT id, parent_company_id, canonical_name FROM companies")):
            aliases.setdefault(parent or cid, set()).add(name)
        for cid, parent, alias in db.execute(text(
                "SELECT c.id, c.parent_company_id, a.alias FROM company_aliases a JOIN companies c ON c.id = a.company_id")):
            aliases.setdefault(parent or cid, set()).add(alias)

    # list rows (grouped), all pages
    rows, page = [], 1
    while True:
        res = c.get("/api/companies", {"rollup": "true", "sort": "direct_value", "order": "desc", "page": page, "page_size": 500})
        rows += res["items"]
        if len(rows) >= res["total"] or not res["items"]:
            break
        page += 1
    num = lambda v: float(v) if v not in (None, "") else None
    index = []
    for r in rows:
        cid = r["company_id"]
        search = sorted({s.lower() for s in aliases.get(cid, set()) | {r["canonical_name"]}})
        index.append([cid, r["canonical_name"], num(r["direct_announced_value"]), r["award_count"],
                      r["ot_agreement_count"], num(r["ot_value"]), r["patent_count"], "\n".join(search)])
    dump(out / "companies_index.json", index)
    print(f"  index: {len(index)} groups", flush=True)

    def fetch(cid):
        d = c.get(f"/api/companies/{cid}")
        if d is None:
            return None
        for k in ("by_agency", "by_category", "published_locations", "aliases"):
            d.pop(k, None)
        d["largest_awards"] = d.get("largest_awards", [])[:10]
        if d.get("other_transactions"):
            d["other_transactions"]["agreements"] = d["other_transactions"].get("agreements", [])[:10]
        return d

    details = crawl(c, ids, fetch, workers, "company details")
    write_shards(out, "company", details, COMPANY_SHARDS, lambda k: int(k) % COMPANY_SHARDS)

    # OT agreements shown on profiles (first 10 per company)
    agreements = {}
    for d in details.values():
        for a in (d.get("other_transactions") or {}).get("agreements", []):
            agreements[ot_key(a["piid"], a.get("referenced_idv_piid"))] = (a["piid"], a.get("referenced_idv_piid"))
    dump(out / "_ot_keys.json", agreements)


def phase_ot(c: Client, out: Path, workers: int) -> None:
    agreements = json.loads((out / "_ot_keys.json").read_text(encoding="utf-8"))

    def fetch(k):
        piid, ref = agreements[k]
        return c.get("/api/other-transactions/transactions", {"piid": piid, **({"referenced_idv_piid": ref} if ref else {})})

    items = crawl(c, list(agreements), fetch, workers, "OT transactions")
    write_shards(out, "ot", items, OT_SHARDS, lambda k: fnv1a(k) % OT_SHARDS)


def phase_awards(c: Client, out: Path, workers: int) -> None:
    from sqlalchemy import text
    from backend.db import SessionLocal

    with SessionLocal() as db:
        ids = [r[0] for r in db.execute(text("SELECT id FROM award_actions ORDER BY id"))]

    def fetch(aid):
        d = c.get(f"/api/awards/{aid}")
        if d is not None:
            d.pop("federal_record", None)
        return d

    items = crawl(c, ids, fetch, workers, "award details")
    write_shards(out, "award", items, AWARD_SHARDS, lambda k: int(k) % AWARD_SHARDS)


def phase_specifics(c: Client, out: Path, workers: int) -> None:
    idx = c.get("/api/tech/specifics")
    dump(out / "fixed" / "tech_specifics.json", idx)
    keys = [t["key"] for t in idx["technologies"]]
    items = crawl(c, keys, lambda k: c.get(f"/api/tech/specifics/{k}"), workers, "technologies")
    for k, v in items.items():
        dump(out / "specifics" / f"{k}.json", v)


def phase_ontology(c: Client, out: Path, workers: int) -> None:
    """The entity graph, enriched from this export (award agencies, neo-prime customers and OTs). Run last."""
    from backend.ontology.build import run
    print(" ", run(str(out), out / "fixed" / "ontology.json"), flush=True)


PHASES = {"fixed": phase_fixed, "specifics": phase_specifics, "companies": phase_companies, "ot": phase_ot, "awards": phase_awards, "ontology": phase_ontology}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default=str(ROOT / "storage" / "static_snapshot" / "data"))
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--only", default=",".join(PHASES))
    a = ap.parse_args()
    out = Path(a.out)
    c = Client(a.api)
    for name in a.only.split(","):
        print(f"[{name}]", flush=True)
        PHASES[name](c, out, a.workers)
    dump(out / "meta.json", {"exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    print("done", flush=True)


if __name__ == "__main__":
    main()
