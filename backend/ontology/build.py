"""Canonical entity and relationship layer over the research outputs.

    python -m backend.cli ontology-build [--snapshot storage/static_snapshot/data]

Every page of the platform navigates one graph. This module builds it from outputs the pipeline already
produces, so no new measurement is introduced here:

  storage/research/report.json   the industrial-base research answer (backend/industrial_base/report.py)
  storage/tech/specifics.json    specific technologies: their contractors, inventors and source records
                                 (backend/tech/specifics.py)
  config/*.yaml                  technology areas and national-security missions, agencies, cohorts,
                                 neo-primes, sourced corporate events
  --snapshot DIR (optional)      a static API export (scripts/export_static.py). Adds DoD customers, OT
                                 agreements and announced awards per neo-prime, and the buying agency of
                                 every contract record in the graph.

Entity types: org, technology (specific technologies and the 14 NSSTS areas), patent, contract, ota, agency,
branch (military departments) and priority (NSS missions). Ids are "<type>:<key>" and stable across rebuilds.

Every relationship carries an evidence level, and the level is never upgraded by this module:

  confirmed      an authoritative record of that exact relationship (an award naming the company, the owner
                 printed on a patent, a sourced acquisition, a subaward reported by the prime)
  inferred       produced by a published rule (keyword rule tagging a document with a technology; the
                 company-group naming rules; a computed share of an area)
  potential      a signal only (an awardee's patents cite an inventor's patents)
  unobservable   we looked and found no public record (absence of a record is not absence of business)
  definitional   a mapping set by configuration (a specific technology belongs to an area)

Organizations are resolved with the same rules as the research (backend/industrial_base/cohorts.py): configured
parents for known firms, otherwise the normalized legal name. Nothing is merged on similarity. Every name that
was resolved to an organization is kept as an alias with the rule that matched it.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from backend.industrial_base.cohorts import COHORT_LABEL, _norm, acquisitions, classify, is_consortium_manager, rules
from backend.tech.taxonomy import missions, text_hit

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
REPORT = ROOT / "storage" / "research" / "report.json"
SPECIFICS = ROOT / "storage" / "tech" / "specifics.json"
OUT = ROOT / "storage" / "ontology" / "ontology.json"
ORG_PATENTS = ROOT / "storage" / "ontology" / "org_patents.json"   # backend/patents/org_portfolios.py
VERSION = "2026.12"
AWARD_SHARDS = 1024              # must match scripts/export_static.py

LEVELS = {
    "confirmed": "An authoritative record of this exact relationship.",
    "inferred": "Produced by a published rule (keyword tagging, name grouping, a computed share). Check the basis.",
    "potential": "A signal only, not evidence of a business relationship.",
    "unobservable": "No public record was found. Absence of a record is not absence of a relationship.",
    "definitional": "A mapping set by configuration, not an observation.",
}

BASIS = {
    "announcement": ("DoD daily contract announcement names the company as awardee ($7.5M+ awards).",
                     "war.gov contract announcements"),
    "uspto_owner": ("Owner printed on the USPTO publication (first-listed owner as printed).", "USPTO / PatentsView"),
    "tech_rule": ("Keyword rule in config/tech_specifics.yaml matched the award description or the patent title and "
                  "abstract. A match means the record is about the technology, not that it is the whole contract.",
                  "config/tech_specifics.yaml"),
    "tech_activity": ("Company's records matched by the technology's keyword rule (awards it won alone or shared, "
                      "defense-core patent applications it owns). Counts come from storage/tech/specifics.json.",
                      "backend/tech/specifics.py"),
    "taxonomy": ("Specific technology is filed under this NSSTS area in config/tech_specifics.yaml.", "configuration"),
    "mission_area": ("The mission is defined as the same documents as this technology area (config/tech_areas.yaml).",
                     "configuration"),
    "mission_rule": ("Mission phrase rule (config/tech_areas.yaml) matched the award description or patent title in "
                     "this graph. Patents are matched on title only here, so this is a floor.", "config/tech_areas.yaml"),
    "area_share": ("Organization is among the five largest in this area's defense-core inventions or contract "
                   "obligations (gap analysis, research report section D).", "research report: gap"),
    "pilot_holder": ("Holder of directed-energy pilot-market inventions (research report section E).",
                     "research report: pilot"),
    "pilot_market": ("Award or OT counted in the directed-energy pilot market.", "research report: pilot"),
    "usaspending_prime": ("Prime award recorded on USAspending.gov (FPDS) to this recipient.", "USAspending.gov"),
    "fpds_ot": ("Other Transaction agreement reported to FPDS with this vendor.", "FPDS ATOM feed"),
    "acquisition": ("Acquisition confirmed by a press release or SEC filing (config/corporate_events.yaml).",
                    "config/corporate_events.yaml"),
    "fsrs_sub": ("Subaward self-reported by the prime in FSRS. Reporting is incomplete; a missing subaward is not "
                 "evidence of no relationship.", "USAspending subawards (FSRS)"),
    "citation": ("The awardee's patents cite this inventor's patents. A knowledge signal: in validation 0 of 69 such "
                 "candidate links were corroborated by a subaward or acquisition.", "PatentsView citations"),
    "no_link": ("No prime award, OT, reported subaward or acquisition linking this inventor to the market's buyers "
                "was found in public records. Licensing, unreported subcontracts, consortium-mediated OTs and "
                "classified work are invisible to this method.", "research report: pilot"),
    "gov_owner": ("The owner printed on the patent names this military department.", "USPTO / PatentsView"),
    "agency_parent": ("Organizational parent in config/agencies.yaml.", "configuration"),
    "award_agency": ("Buying agency heading of the announcement (normalized with config/agencies.yaml).",
                     "war.gov contract announcements"),
    "neo_customer": ("DoD obligations to this company by awarding agency (USAspending contracts and FPDS OTs, by UEI).",
                     "USAspending.gov, FPDS"),
    "ot_agency": ("Contracting agency on the FPDS Other Transaction record.", "FPDS ATOM feed"),
    "neo_mission": ("Mission tags computed by backend/tech for the announcement.", "backend/tech"),
}

BRANCH_TYPES = {"military_department"}
# Activity counts on a specifics row that are summed when several rows resolve to one organization.
ADDITIVE = ("awards", "awards_recent", "awards_sole", "value", "value_recent", "patents", "patents_recent")
# Per-company fields of the patent portfolio (research report section "portfolio") copied onto org entities.
PORTFOLIO_FIELDS = ("inventions", "by_year", "granted", "defense_core", "defense_core_share", "dod_funded",
                    "first_filing_year", "per_active_year", "growth_pct", "cpc_subclasses", "top_areas",
                    "matched_names", "recent")
GOV_BRANCH = [(re.compile(r"secretary of (the )?army|\bdepartment of the army\b", re.I), "branch:usa"),
              (re.compile(r"secretary of (the )?navy|\bdepartment of the navy\b", re.I), "branch:usn"),
              (re.compile(r"secretary of (the )?air force|\bdepartment of the air force\b", re.I), "branch:usaf")]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def _yaml(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def _num(v: Any) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


class Graph:
    def __init__(self) -> None:
        self.entities: dict[str, dict] = {}
        self.rels: dict[tuple, dict] = {}

    def entity(self, eid: str, etype: str, name: str, **attrs: Any) -> dict:
        e = self.entities.get(eid)
        if e is None:
            e = self.entities[eid] = {"id": eid, "type": etype, "name": name}
        for k, v in attrs.items():
            if v is None:
                continue
            if k not in e or e[k] in (None, "", [], {}):
                e[k] = v
        return e

    def rel(self, s: str, p: str, o: str, level: str, basis: str, **attrs: Any) -> dict:
        assert level in LEVELS and basis in BASIS, (level, basis)
        key = (s, p, o, basis)
        r = self.rels.get(key)
        if r is None:
            r = self.rels[key] = {"s": s, "p": p, "o": o, "l": level, "b": basis}
        for k, v in attrs.items():
            if v is not None:
                r.setdefault("a", {})[k] = v
        return r


# ---------------------------------------------------------------------------------------------- organizations
def _match_rule(name: str) -> str:
    """Which rule resolved a printed name to its organization (shown as alias evidence)."""
    if any(a.rx.search(name) for a in acquisitions()):
        return "corporate_event"
    known, uni, gov = rules()
    for r in known:
        if r.rx.search(name):
            return f"cohort_pattern:{r.cohort}"
    if gov.search(name):
        return "government_pattern"
    return "normalized_name"


class Orgs:
    """Resolves printed names to canonical organizations, recording every alias and the rule used."""

    def __init__(self, g: Graph) -> None:
        self.g = g
        self.display: dict[str, str] = {}

    def resolve(self, name: str, source: str, company_id: int | None = None) -> str:
        name = (name or "").strip()
        if name == "US government":
            group, cohort, rule = "US government", "government", "government_pattern"
        else:
            o = classify(name)
            group, cohort, rule = o.group, o.cohort, _match_rule(name)
        oid = f"org:{slug(group)}"
        e = self.g.entity(oid, "org", group, cohort=cohort)
        aliases = e.setdefault("aliases", [])
        if not any(a["name"] == name for a in aliases):
            aliases.append({"name": name, "rule": rule, "source": source})
        if company_id is not None:
            ids = e.setdefault("company_ids", [])
            if company_id not in ids:
                ids.append(company_id)
        if is_consortium_manager(name):
            e["consortium_manager"] = True
        # Display name: the configured group name for known firms; otherwise a printed (mixed-case) alias rather
        # than the upper-case match key.
        if rule == "normalized_name" or rule == "government_pattern" and group != "US government":
            if not name.isupper() and (oid not in self.display or self.display[oid].isupper()):
                self.display[oid] = name
            self.display.setdefault(oid, name)
        return oid

    def finish(self) -> None:
        for oid, nm in self.display.items():
            e = self.g.entities[oid]
            if e["name"].isupper() or e["name"] == _norm(nm):
                e["name"] = nm


# ---------------------------------------------------------------------------------------------- sources
def add_reference(g: Graph, orgs: Orgs) -> None:
    """Configuration entities: areas, missions, agencies and branches, cohort members, corporate events."""
    ta = _yaml("tech_areas.yaml")
    for a in ta["areas"]:
        g.entity(f"tech:area.{a['key']}", "technology", a["name"], level="area", area=a["key"], group=a["group"],
                 framework=ta.get("source"))
    for m in ta.get("missions", []):
        g.entity(f"priority:{m['key']}", "priority", m["name"], group=m["group"], area=m.get("area"),
                 framework="2025 National Security Strategy / 2026 NSSTS")
        if m.get("area"):
            g.rel(f"priority:{m['key']}", "defined_by", f"tech:area.{m['area']}", "definitional", "mission_area")

    for a in _yaml("agencies.yaml")["agencies"]:
        t = "branch" if a["type"] in BRANCH_TYPES else "agency"
        g.entity(f"{t}:{a['abbreviation'].lower()}", t, a["name"], abbreviation=a["abbreviation"], agency_type=a["type"],
                 parent=a.get("parent"))
    by_name = {e["name"]: e["id"] for e in g.entities.values() if e["type"] in ("agency", "branch")}
    for e in list(g.entities.values()):
        if e["type"] in ("agency", "branch") and e.get("parent") in by_name:
            g.rel(e["id"], "part_of", by_name[e["parent"]], "definitional", "agency_parent")

    for t in _yaml("company_cohorts.yaml")["traditional"]:
        orgs.resolve(t["name"], "config/company_cohorts.yaml")
    neo = _yaml("neo_primes.yaml")
    for c in neo["companies"]:
        oid = orgs.resolve(c["name"], "config/neo_primes.yaml")
        g.entities[oid]["neo"] = {"key": c["key"], "segment": neo["segments"].get(c["segment"], c["segment"]),
                                  "ueis": c.get("ueis", []), "scaled": bool(c.get("scaled"))}

    for a in _yaml("corporate_events.yaml").get("acquisitions", []):
        src = orgs.resolve(a["acquired"], "config/corporate_events.yaml")
        dst = orgs.resolve(a["acquirer"], "config/corporate_events.yaml")
        g.rel(src, "acquired_by", dst, "confirmed", "acquisition", effective=str(a["effective"]),
              technology=a.get("technology"), sources=a.get("sources", []))


def add_specifics(g: Graph, orgs: Orgs, spec: dict) -> None:
    for t in spec["technologies"]:
        tid = f"tech:{t['key']}"
        g.entity(tid, "technology", t["name"], level="specific", area=t["area"], syn=t.get("syn"),
                 summary=t.get("summary"), years_contract=t.get("years_contract"), years_patent=t.get("years_patent"))
        g.rel(tid, "part_of", f"tech:area.{t['area']}", "definitional", "taxonomy")
        rows: dict[str, dict] = {}
        for role in ("leaders", "new_entrants", "inventors"):
            for c in t.get(role, []):
                r = rows.setdefault(c["key"], {**c, "roles": []})
                r["roles"].append(role)
        # Several specifics rows can resolve to one organization (spellings of the same holder: "The United States
        # of America, as represented by the Secretary of the Navy" / "The Government of the United States ...";
        # subsidiaries under a configured parent: Goodrich -> RTX; a contractor key and a patent-name key for the
        # same firm). Their activity is summed into one relation; writing each row in turn would keep only the
        # last row's counts.
        per_org: dict[str, dict] = {}
        for c in rows.values():
            oid = orgs.resolve(c["name"], f"tech specifics: {t['name']}", c.get("company_id"))
            m = per_org.get(oid)
            if m is None:
                per_org[oid] = {**c, "roles": list(c["roles"]), "_rows": [c]}
                continue
            m["_rows"].append(c)
            m["roles"] += [x for x in c["roles"] if x not in m["roles"]]
            for k in ADDITIVE:
                if c.get(k) is not None:
                    m[k] = (m.get(k) or 0) + c[k]
            for k in ("first_seen", "first_award", "first_patent"):
                if c.get(k) is not None:
                    m[k] = c[k] if m.get(k) is None else min(m[k], c[k])
            m["new"] = bool(m.get("new")) or bool(c.get("new"))
        for oid, c in per_org.items():
            g.rel(oid, "active_in", tid, "inferred", "tech_activity", roles=c["roles"], awards=c.get("awards"),
                  awards_recent=c.get("awards_recent"), awards_sole=c.get("awards_sole"), value=c.get("value"),
                  value_recent=c.get("value_recent"), patents=c.get("patents"), patents_recent=c.get("patents_recent"),
                  first_seen=c.get("first_seen"), first_award=c.get("first_award"), first_patent=c.get("first_patent"),
                  new=c.get("new"), cohort=c.get("cohort"),
                  merged_names=[r["name"] for r in c["_rows"]] if len(c["_rows"]) > 1 else None)
            for a in [x for r in c["_rows"] for x in r.get("evidence_awards") or []]:
                cid = f"contract:{a['id']}"
                g.entity(cid, "contract", a.get("what") or f"Announced award {a['id']}", record_id=a["id"],
                         date=a.get("date"), value=a.get("value"), source="announcement", what=a.get("what") or None)
                g.rel(oid, "awarded", cid, "confirmed", "announcement", shared=bool(a.get("shared")))
                g.rel(cid, "tagged", tid, "inferred", "tech_rule")
            for r in c["_rows"]:
                for p in r.get("evidence_patents") or []:
                    pid = f"patent:{p['doc_id']}"
                    g.entity(pid, "patent", p["title"], doc_id=p["doc_id"], year=p.get("year"))
                    g.rel(oid, "holds", pid, "confirmed", "uspto_owner")
                    g.rel(pid, "tagged", tid, "inferred", "tech_rule")
                    for rx, bid in GOV_BRANCH:
                        if rx.search(r["name"]):
                            g.rel(pid, "owned_by", bid, "confirmed", "gov_owner")
        for a in t.get("recent_awards", []):
            cid = f"contract:{a['id']}"
            e = g.entity(cid, "contract", a.get("what") or f"Announced award {a['id']}", record_id=a["id"],
                         date=a.get("date"), value=a.get("value"), source="announcement", what=a.get("what") or None)
            if a.get("what") and e["name"].startswith("Announced award"):
                e["name"] = e["what"] = a["what"]
            g.rel(cid, "tagged", tid, "inferred", "tech_rule")
            for nm in a.get("companies", []):
                g.rel(orgs.resolve(nm, "contract announcement"), "awarded", cid, "confirmed", "announcement",
                      shared=len(a.get("companies", [])) > 1)


def add_portfolio(g: Graph, orgs: Orgs, rep: dict, org_patents: dict | None = None) -> int:
    """Each organization's whole patent portfolio (all US filings, any assignee position). The graph's patent
    *records* are only the defense-core applications that match a technology rule, which for software and autonomy
    firms is often none; the portfolio is the company-level total those records are a sample of.

    Sources, in order: storage/ontology/org_patents.json (every organization in the graph, from the PatentsView files:
    backend/patents/org_portfolios.py), then the research report's portfolio section (covered companies only) for
    organizations the file does not cover. Each technology link also gets `patents_all`: the organization's filings,
    any class, whose title matches the technology rule. Returns the number of organizations given a portfolio."""
    n = 0
    op = org_patents or {}
    for oid, c in (op.get("orgs") or {}).items():
        e = g.entities.get(oid)
        if e is None or e["type"] != "org":
            continue
        e["portfolio"] = {**{k: c.get(k) for k in PORTFOLIO_FIELDS}, "years": op.get("years"), "source": "patentsview"}
        n += 1
        for (s_, p_, o_, b_), r in g.rels.items():
            if s_ == oid and p_ == "active_in":
                r.setdefault("a", {})["patents_all"] = (c.get("tech") or {}).get(o_.split(":", 1)[1], 0)
    pf = rep.get("portfolio") or {}
    for c in pf.get("companies", []):
        oid = orgs.resolve(c["name"], "research report: patent portfolio")
        if "portfolio" not in g.entities[oid]:
            g.entities[oid]["portfolio"] = {**{k: c.get(k) for k in PORTFOLIO_FIELDS}, "years": pf.get("years"),
                                            "source": "research_report"}
            n += 1
    if op:
        # organizations with no filing in the file: an observed zero, not a missing value
        for e in g.entities.values():
            if e["type"] == "org" and "portfolio" not in e:
                e["portfolio"] = {"inventions": 0, "granted": 0, "defense_core": 0, "dod_funded": 0, "by_year": [],
                                  "years": op.get("years"), "source": "patentsview", "matched_names": [], "recent": []}
    return n


def add_report(g: Graph, orgs: Orgs, rep: dict) -> None:
    mix = {a["area"]: a for a in (rep.get("tech_mix") or {}).get("areas", [])}
    sens = rep.get("gap_sensitivity") or {}
    for a in rep.get("gap", {}).get("areas", []):
        aid = f"tech:area.{a['area']}"
        g.entity(aid, "technology", a["name"], level="area", area=a["area"])
        e = g.entities[aid]
        e["gap"] = {k: a[k] for k in ("pattern", "sufficient", "procurement_basis", "patents", "procurement")}
        if a["area"] in mix:
            e["mix"] = mix[a["area"]]
        if a["area"] in sens:
            e["gap_sensitivity"] = sens[a["area"]]
        for t in a["patents"].get("top", []):
            g.rel(orgs.resolve(t["group"], "research report: gap (inventions)"), "invents_in", aid, "inferred",
                  "area_share", share=t["share"], window=f"{rep['gap']['years']['patents'][0]}-{rep['gap']['years']['patents'][1]}")
        for stage, d in a["procurement"].items():
            for t in d.get("top", []):
                g.rel(orgs.resolve(t["group"], f"research report: gap ({stage} obligations)"), "paid_in", aid,
                      "inferred", "area_share", share=t["share"], stage=stage)

    pilot = rep.get("pilot") or {}
    market = f"tech:area.{(pilot.get('patents') or {}).get('market', 'directed_energy')}"
    for h in (pilot.get("patents") or {}).get("top_holders", []):
        oid = orgs.resolve(h["group"], "research report: pilot top holders")
        g.rel(oid, "invents_in", market, "inferred", "pilot_holder",
              pilot_inventions=h.get("total"), windows={k: v for k, v in h.items() if k[:2] == "20"})
    for r in (pilot.get("pathways") or {}).get("inventors", []):
        oid = orgs.resolve(r["inventor"], "research report: pilot pathways")
        g.entities[oid]["pilot"] = {"market": market, "evidence": r["evidence"], "market_patents": r["market_patents"]}
        for d in r.get("direct_awards", []):
            if d["id"].startswith("CONT_"):
                rid = f"contract:{d['id']}"
                g.entity(rid, "contract", f"USAspending award {d['id'].split('_')[2]}", record_id=d["id"],
                         value=_num(d.get("amount")), stage=d.get("stage"), source="usaspending")
                g.rel(oid, "awarded", rid, "confirmed", "usaspending_prime")
            else:
                rid = f"ota:{d['id']}"
                g.entity(rid, "ota", f"Other Transaction {d['id']}", piid=d["id"], obligated=_num(d.get("amount")),
                         stage=d.get("stage"))
                g.rel(oid, "ot_recipient", rid, "confirmed", "fpds_ot")
            g.rel(rid, "tagged", market, "inferred", "pilot_market")
        if r.get("acquired_by"):
            a = r["acquired_by"]
            g.rel(oid, "acquired_by", orgs.resolve(a["acquirer"], "research report: pilot pathways"), "confirmed",
                  "acquisition", effective=a.get("effective"), sources=a.get("sources"))
        for s in r.get("subcontracts", []):
            g.rel(oid, "subcontractor_to", orgs.resolve(s["prime"], "USAspending subawards (FSRS)"), "confirmed",
                  "fsrs_sub", award=s.get("award"), amount=s.get("amount"), date=s.get("date"))
        for c in r.get("cited_by_producers", []):
            g.rel(oid, "cited_by", orgs.resolve(c["citing"], "research report: pilot citations"), "potential",
                  "citation", citations=c.get("citations"), citing_market_awards=c.get("producer_awards"))
        if r["evidence"] == "unresolved":
            g.rel(oid, "no_observable_link", market, "unobservable", "no_link", market_patents=r["market_patents"])


def add_missions(g: Graph) -> None:
    """Mission phrase rules on the text of contract and patent records in the graph (inferred, a floor)."""
    ms = [m for m in missions() if m.text is not None]
    for e in list(g.entities.values()):
        if e["type"] not in ("contract", "patent"):
            continue
        text = e.get("what") if e["type"] == "contract" else e["name"]
        if not text:
            continue
        for m in ms:
            hit = text_hit(m, text)
            if hit:
                g.rel(e["id"], "serves", f"priority:{m.key}", "inferred", "mission_rule", phrase=hit)


def add_snapshot(g: Graph, orgs: Orgs, snap: Path) -> list[str]:
    """Optional enrichment from a static API export; returns what was added (for the coverage notes)."""
    added: list[str] = []
    agency_id = {e["name"].lower(): e["id"] for e in g.entities.values() if e["type"] in ("agency", "branch")}
    agency_id.update({e["abbreviation"].lower(): e["id"] for e in g.entities.values() if e.get("abbreviation")})

    def agency(name: str | None) -> str | None:
        if not name:
            return None
        n = name.lower().strip()
        for k in (n, re.sub(r"^(department of the|dept of the|u\.?s\.?) ", "", n)):
            if k in agency_id:
                return agency_id[k]
        if "army" in n:
            return "branch:usa"
        if "navy" in n or "naval" in n:
            return "branch:usn"
        if "air force" in n:
            return "branch:usaf"
        return None

    ov = snap / "fixed" / "neo_overview.json"
    if ov.exists():
        d = json.loads(ov.read_text(encoding="utf-8"))
        for c in d.get("companies", []):
            oid = orgs.resolve(c["name"], "neo overview")
            g.entities[oid]["obligations"] = {"fiscal_years": d["years"], "contracts": c["contracts"], "ot": c["ot"],
                                              "total": c["total"], "provisional_fy": d.get("provisional_fy")}
            f = snap / "neo" / f"{c['key']}.json"
            if not f.exists():
                continue
            nd = json.loads(f.read_text(encoding="utf-8"))
            for a in nd.get("agencies", []):
                aid = agency(a["agency"])
                if aid:
                    g.rel(oid, "customer", aid, "confirmed", "neo_customer", amount=a.get("amount"), n=a.get("n"))
            for o in nd.get("ot_agreements", []):
                rid = f"ota:{o['piid']}"
                g.entity(rid, "ota", (o.get("description") or o["piid"])[:160], piid=o["piid"], date=o.get("signed"),
                         obligated=o.get("obligated"), ceiling=o.get("ceiling"), stage=(o.get("type_of_agreement") or "").lower() or None,
                         fpds_url=o.get("fpds_url"))
                g.rel(oid, "ot_recipient", rid, "confirmed", "fpds_ot")
                aid = agency(o.get("agency"))
                if aid:
                    g.rel(rid, "buyer", aid, "confirmed", "ot_agency")
            for a in nd.get("announced", []):
                cid = f"contract:{a['id']}"
                g.entity(cid, "contract", a["what"], record_id=a["id"], date=a.get("date"), value=a.get("value"),
                         source="announcement", what=a["what"])
                g.rel(oid, "awarded", cid, "confirmed", "announcement")
                for m in a.get("missions") or []:
                    g.rel(cid, "serves", f"priority:{m}", "inferred", "neo_mission")
        added.append("neo-prime obligations, DoD customers, OT agreements and announced awards")

    shards: dict[int, dict] = {}
    n = 0
    for e in list(g.entities.values()):
        if e["type"] != "contract" or e.get("source") != "announcement":
            continue
        rid = int(e["record_id"])
        s = rid % AWARD_SHARDS
        if s not in shards:
            p = snap / "award" / f"{s}.json"
            shards[s] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        rec = shards[s].get(str(rid))
        if not rec:
            continue
        aw = rec.get("award", {})
        aid = agency(aw.get("agency"))
        if aid:
            g.rel(e["id"], "buyer", aid, "confirmed", "award_agency")
            n += 1
        if aw.get("raw_text") and not e.get("what"):
            e["what"] = aw["raw_text"][:300]
    if n:
        added.append(f"buying agency of {n} contract records")
    return added


# ---------------------------------------------------------------------------------------------- findings
def findings(rep: dict) -> list[dict]:
    """Research findings as navigable objects: value, period, denominator, method, source and where to drill in.
    Numbers are read from the report, never recomputed here."""
    key = {k["label"]: k for k in rep.get("narrative", {}).get("key", [])}
    core = rep["invention"]["definitions"]["defense_core"]
    pilot = rep.get("pilot", {})
    s = pilot.get("pathways", {}).get("summary", {})
    out: list[dict] = []

    def add(fid, title, statement, value, period, denominator, method, sources, caveats, entities, question):
        out.append({"id": fid, "title": title, "statement": statement, "value": value, "period": period,
                    "denominator": denominator, "method": method, "sources": sources, "caveats": caveats,
                    "entities": entities, "question": question})

    k = key.get("Top 10 companies' share of defense inventions")
    if k:
        add("inventor-concentration", "Inventor concentration",
            f"The ten largest company groups held {k['early']:.0f}% of company-owned defense-core inventions in "
            f"{k['from']} and {k['late']:.0f}% in {k['to']}.", {"early": k["early"], "late": k["late"], "unit": "%"},
            f"Filing years {k['from']} vs {k['to']} (average of yearly shares)",
            "Company-owned defense-core inventions with a known first-listed owner (universities, labs and government excluded)",
            "Distinct inventions (a published application and its grant count once) that are DoD-funded, DoD-owned or in a "
            "military CPC class, grouped by first-listed owner with the cohort rules; top-10 share computed per filing year.",
            ["USPTO PatentsView + weekly XML", "backend/industrial_base/invention.py"],
            ["Owners are unknown for 25-35% of recent inventions (applications often name none).",
             "Recent filing years are incomplete: applications publish 18 months after filing.",
             "Grouping is by name rules; unlisted subsidiaries count as separate organizations."],
            [], "Who invents defense technology, and is it spreading out?")
    k = key.get("Traditional primes' share of DoD contract dollars")
    if k:
        add("prime-contract-share", "Procurement concentration",
            f"Traditional primes received {k['early']:.1f}% of DoD contract obligations in {k['from']} and {k['late']:.1f}% in {k['to']}.",
            {"early": k["early"], "late": k["late"], "unit": "%"}, f"{k['from']} vs {k['to']} (average of yearly shares)",
            "All DoD contract obligations in the fiscal year (USAspending, award types A-D)",
            "Net obligations to the top 1,000 recipients per fiscal year, grouped to corporate families with the cohort rules; "
            "the denominator is the full DoD total, so unclassified recipients outside the top 1,000 count in the total only.",
            ["USAspending.gov (FPDS)", "backend/industrial_base/procurement.py"],
            ["Other Transactions are not in USAspending and are excluded here.",
             "The latest fiscal year is provisional (90-day FPDS reporting delay).",
             "Product obligations include commodities and, in FY2020-22, COVID-19 vaccine purchases."],
            [], "Who gets paid, and is that changing?")
    k = key.get("Neo-primes and scaled entrants' share of prototype OT dollars")
    if k:
        add("prototype-entrants", "Newer entrants in prototype deals",
            f"Neo-primes and scaled entrants received {k['early']:.1f}% of prototype Other Transaction obligations in "
            f"{k['from']} and {k['late']:.1f}% in {k['to']}.", {"early": k["early"], "late": k["late"], "unit": "%"},
            f"{k['from']} vs {k['to']}", "All prototype OT obligations reported to FPDS, including consortium-managed agreements",
            "FPDS Other Transaction actions by fiscal year; vendor grouped with the cohort rules; consortium-manager dollars "
            "kept in the denominator but attributed to no cohort because the performer is not visible.",
            ["FPDS ATOM feed (Other Transactions)", "backend/industrial_base/procurement.py"],
            [k.get("note", ""), "The neo-prime list is a hand-maintained working sample (config/neo_primes.yaml), not a census.",
             "OT history before FY2016 is not harvested."],
            [], "Which newer entrants receive prototype funding?")
    if s:
        n = sum(s.values())
        add("unlinked-inventors", "Directed-energy inventors without an observable route to procurement",
            f"{s.get('unresolved', 0)} of {n} smaller directed-energy inventors have no observable link to the market's procurement.",
            {"count": s.get("unresolved", 0), "of": n}, "Granted patents and awards through the snapshot date",
            "Smaller organizations (not traditional primes or government) holding two or more granted directed-energy patents",
            "Each inventor is classed by its strongest evidence: a prime award or OT in the market (direct, confirmed); an "
            "acquisition by or reported subaward to a market awardee (indirect, confirmed); citations by awardees only "
            "(signal); otherwise no observable link.",
            ["USPTO", "USAspending + FSRS subawards", "FPDS OTs", "config/corporate_events.yaml", "PatentsView citations"],
            ["Absence of a public record is not absence of government business: licensing, unreported subcontracts, "
             "consortium-mediated OTs and classified work are not observable.",
             "Subaward reporting (FSRS) is self-reported and incomplete."],
            ["tech:area.directed_energy"], "Who holds IP but shows no observable government procurement?")
    mx = rep.get("tech_mix")
    if mx:
        sm = mx["summary"]
        add("decentralization-by-technology", "Decentralization, technology by technology",
            f"Of {sm['sufficient_areas']} areas with enough records, contract HHI fell 10%+ in {sm['contract_hhi_fell']} "
            f"(rose in {sm['contract_hhi_rose']}), the non-prime share of dollars rose in {sm['non_prime_dollar_share_rose']}, "
            f"and invention HHI fell in {sm['patent_hhi_fell']}.", None,
            f"Inventions {mx['periods']['early']['patents']} vs {mx['periods']['late']['patents']}; contracts "
            f"{mx['periods']['early']['contracts']} vs {mx['periods']['late']['contracts']}",
            "Area-tagged defense-core inventions and obligations on announced contracts tagged to the area", mx.get("method", ""),
            ["research report: tech_mix"], ["The late patent period is shorter; smaller samples push HHI up."],
            [f"tech:area.{a}" for a in sm.get("all_three_signals", [])],
            "Where is innovation becoming more distributed while procurement stays concentrated?")
    g = rep.get("gap")
    if g:
        suff = [a for a in g["areas"] if a["sufficient"]]
        add("innovation-procurement-gap", "The innovation-to-procurement gap",
            f"{sum(1 for a in suff if a['pattern'] == 'B')} of {len(suff)} sufficiently populated areas show distributed "
            "invention with concentrated procurement.", None,
            f"Inventions {g['years']['patents'][0]}-{g['years']['patents'][1]}; obligations FY{g['years'].get('procurement_fy_from', 2016)}+",
            "Per area: defense-core inventions with a known owner; obligations on announced DoD contracts tagged to the area",
            "Same technology rules on both sides (config/tech_areas.yaml). Patterns use HHI bands: A concentrated on both, "
            "B distributed invention / concentrated buying, C the reverse, D distributed on both.",
            ["research report: gap", "contract_enrichments.total_obligation"],
            [g["coverage"]["note"], "Patents measure invention activity, not value; production includes integration, so "
             "equal shares are not expected.",
             f"Only {g['coverage']['defense_inventions_in_an_area']:,} of {g['coverage']['defense_inventions']:,} defense inventions fall in an area."],
            [], "Explore the innovation-to-procurement gap")
    val = pilot.get("validation")
    if val:
        add("citation-validation", "Citations are not business ties",
            f"{val['verified_by_independent_link']} of {val['candidate_relationships']} citation-based candidate relationships "
            "are corroborated by an independent confirmed link.", {"count": val["verified_by_independent_link"], "of": val["candidate_relationships"]},
            "Directed-energy pilot", "Candidate relationships proposed from citations alone (an awardee citing a smaller inventor)",
            "Each candidate is checked for a reported subaward or a sourced acquisition between the same organizations.",
            ["PatentsView citations", "USAspending subawards", "config/corporate_events.yaml"],
            ["This is why citation links are shown as 'potential', never as relationships."], [],
            "How much do citation signals tell us?")
    a = (rep.get("association") or {}).get("all")
    if a:
        o = a["by_cohort"].get("other", {})
        add("patents-predict-contracts", "Do patents predict later contracts?",
            f"Of {o.get('organizations', 0):,} non-prime organizations with defense-core inventions filed "
            f"{a['early_window'][0]}-{a['early_window'][1]}, {o.get('share_with_obligations', 0):.0f}% appear among DoD's top "
            f"1,000 recipients in FY{a['later_fiscal_years'][0]}-{a['later_fiscal_years'][1]}.",
            {"early": None, "late": o.get("share_with_obligations"), "unit": "%"},
            f"Inventions {a['early_window'][0]}-{a['early_window'][1]}; obligations FY{a['later_fiscal_years'][0]}-{a['later_fiscal_years'][1]}",
            "Non-prime organizations with defense-core inventions in the early window",
            "Organizations matched by group name between patent owners and USAspending's top 1,000 recipients per year.",
            ["USPTO", "USAspending.gov"], [a.get("note", ""), "Smaller awards below the top 1,000 are not observed."], [],
            "Which organizations hold IP but show limited procurement?")
    return out


# ---------------------------------------------------------------------------------------------- build
def build(report: dict, specifics: dict, snapshot: Path | None = None, org_patents: dict | None = None) -> dict:
    g = Graph()
    orgs = Orgs(g)
    add_reference(g, orgs)
    add_specifics(g, orgs, specifics)
    add_report(g, orgs, report)
    with_portfolio = add_portfolio(g, orgs, report, org_patents)
    added = add_snapshot(g, orgs, snapshot) if snapshot and snapshot.exists() else []
    add_missions(g)
    orgs.finish()

    # degree, for ranking search results and empty-state honesty
    deg: dict[str, int] = defaultdict(int)
    for r in g.rels.values():
        deg[r["s"]] += 1
        deg[r["o"]] += 1
    missing = sorted({x for r in g.rels.values() for x in (r["s"], r["o"])} - set(g.entities))
    assert not missing, f"relations point at unknown entities: {missing[:5]}"
    ents = sorted(g.entities.values(), key=lambda e: (e["type"], -deg[e["id"]], e["name"]))
    for e in ents:
        e["degree"] = deg[e["id"]]
    counts: dict[str, int] = defaultdict(int)
    for e in ents:
        counts[e["type"]] += 1
    lv: dict[str, int] = defaultdict(int)
    for r in g.rels.values():
        lv[r["l"]] += 1
    return {
        "version": VERSION,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {"research_report": report.get("computed_at"), "tech_specifics": specifics.get("computed_at"),
                    "org_patents": (org_patents or {}).get("computed_at"),
                    "snapshot": [str(x) for x in added]},
        "windows": {"specifics": specifics.get("windows"), "new_since": specifics.get("new_since"),
                    "invention_years": report.get("invention", {}).get("years")},
        "cohort_labels": COHORT_LABEL,
        "levels": LEVELS,
        "basis": {k: {"text": v[0], "source": v[1]} for k, v in BASIS.items()},
        "counts": {"entities": dict(counts), "relations": len(g.rels), "by_level": dict(lv)},
        "coverage": coverage(bool(added), bool(with_portfolio)),
        "findings": findings(report),
        "entities": ents,
        "relations": list(g.rels.values()),
    }


def coverage(with_snapshot: bool, with_portfolio: bool = True) -> list[str]:
    out = [
        "Contract and patent records in this graph are the source records behind the technology and research views "
        "(up to 10 per company and technology), not every DoD award or patent. Full company totals are on the company "
        "record pages.",
        "Patent records here are defense-core published applications (DoD-funded, DoD-owned or a military CPC class) "
        "that match a technology keyword rule. A company with no patent records here can still hold many patents: "
        "its whole portfolio (all filings, any class) is on the organization page, and technology tables show both "
        "counts.",
        "Contract values are announced values (often ceilings), not spending; obligations come from USAspending/FPDS.",
        "Other Transaction performers behind consortium managers (ATI, NSTXL and others) are not visible.",
        "Subcontract visibility is limited to subawards the prime reported (FSRS).",
        "Patent owners are as printed; applications often name no owner, and recent filing years are incomplete.",
        "Organizations are grouped by configured parents and normalized names; unlisted subsidiaries stay separate.",
    ]
    if not with_snapshot:
        out.append("Agency and branch links are partial in this build: the buying agency of each award, and DoD "
                   "customers of the neo-primes, are added when the graph is built from a static API export "
                   "(--snapshot).")
    if not with_portfolio:
        out.append("Organization patent portfolios (all filings) are not in this build. Run "
                   "python -m backend.patents.org_portfolios (or ib-report), then ontology-build.")
    return out


def run(snapshot: str | None = None, out: Path = OUT) -> dict:
    snap = Path(snapshot) if snapshot else None
    rep = json.loads((snap / "fixed" / "research_report.json").read_text(encoding="utf-8")) \
        if snap and (snap / "fixed" / "research_report.json").exists() else json.loads(REPORT.read_text(encoding="utf-8"))
    spec = json.loads(SPECIFICS.read_text(encoding="utf-8"))
    op = json.loads(ORG_PATENTS.read_text(encoding="utf-8")) if ORG_PATENTS.exists() else None
    o = build(rep, spec, snap, op)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(o, separators=(",", ":"), ensure_ascii=False, default=str), encoding="utf-8")
    return {"written": str(out), **o["counts"]}


if __name__ == "__main__":
    import sys
    print(run(sys.argv[1] if len(sys.argv) > 1 else None))
