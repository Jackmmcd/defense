"""Build patents.assignee_company_match and patents.doc_flags (defense definitions and topics).

Definitions (config/defense_patents.yaml), each stored as its own flag:
  dod_funded        federal-interest statement attributed to the Department of Defense
  us_gov_owned      assignee is the US federal government (PatentsView assignee_type 6)
  dod_owned         ...and the organization name identifies a DoD component
  contractor_owned  assignee matches a company in the contract dataset (deterministic name key, configured
                    aliases, or a neo-prime name pattern from config/neo_primes.yaml)
  defense_cpc_core  inherently military CPC classes (F41, F42, G21J, B63G, H04K)
  defense_cpc_dual  dual-use classes (radar/sonar, space, drones, armour)
Only documents with at least one flag are stored. Topics are assigned within that set.
"""
from __future__ import annotations

import logging
import re

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import CONFIG_DIR
from backend.normalization.companies import normalize_company_name
from backend.patents.load import config

log = logging.getLogger("patents.flags")
_GENERIC = {"SYSTEMS", "TECHNOLOGIES", "TECHNOLOGY", "SOLUTIONS", "SERVICES", "GROUP", "INDUSTRIES", "INTERNATIONAL",
            "ENGINEERING", "CONSULTING", "AMERICA", "USA", "US", "GLOBAL", "ENTERPRISES", "ASSOCIATES"}


# Words that do not identify a company on their own (geography, industry, common words). A contractor key can
# be used as a *prefix* only if it keeps a brand-like word (5+ letters) outside this set and _GENERIC.
_DESCRIPTOR = {
    "AND", "THE", "OF", "FOR", "IN", "NORTH", "SOUTH", "EAST", "WEST", "NORTHERN", "SOUTHERN", "EASTERN", "WESTERN",
    "AMERICAN", "NATIONAL", "UNITED", "PACIFIC", "ATLANTIC", "COAST", "GULF", "CENTRAL", "MIDWEST", "VIRGINIA",
    "CAROLINA", "TEXAS", "CALIFORNIA", "FLORIDA", "HAWAII", "ALASKA", "BEACH", "VALLEY", "MOUNTAIN", "SCIENCE",
    "SCIENCES", "SCIENTIFIC", "RESEARCH", "ADVANCED", "APPLIED", "ELECTRONICS", "ELECTRONIC", "ELECTRIC", "ELECTRICAL",
    "MANUFACTURING", "INDUSTRIAL", "AUTOMATION", "AEROSPACE", "AVIATION", "DEFENSE", "SECURITY", "STRATEGIC",
    "COMMUNICATIONS", "DESIGN", "DESIGNS", "KNOWLEDGE", "ACTION", "SMALL", "BUSINESS", "MEDICAL", "HEALTH",
    "CONSTRUCTION", "ENERGY", "POWER", "PRODUCTS", "TOOL", "TOOLS", "BROTHERS", "GENERAL", "ZERO", "POINT", "OUTSIDE",
    "MECHANICAL", "GROUND", "EQUIPMENT", "DIMENSION", "SEVENTH", "ROBERT", "ACME", "MARATHON", "MATERIALS",
    "CHEMICALS", "SUPPLY", "MARINE", "PRECISION", "DYNAMIC", "INTEGRATED", "INNOVATIVE", "INNOVATIONS", "DIGITAL",
    "NETWORK", "NETWORKS", "SOFTWARE", "DATA", "SPACE", "MISSION", "TACTICAL", "FEDERAL", "LABORATORIES",
}


def _prefix_eligible(key: str) -> bool:
    toks = key.split()
    brand = [t for t in toks if t not in _GENERIC and t not in _DESCRIPTOR and len(t) >= 5]
    return len(toks) >= 2 and len(key) >= 10 and bool(brand)


def _distinctive(key: str) -> bool:
    """Avoid matching on short or generic keys ('ACE', 'APEX SYSTEMS')."""
    toks = [t for t in key.split() if t not in _GENERIC]
    return len(key) >= 6 and (len(toks) >= 2 or (len(toks) == 1 and len(toks[0]) >= 6))


def _neo_rules(by_key: dict[str, tuple], ot_key: dict[str, tuple]) -> list[tuple[re.Pattern, tuple[int, int, bool]]]:
    """(name pattern, (company id, group id, announcement-eligible)) for each neo-prime in config/neo_primes.yaml
    whose pattern matches an eligible company's key; the company with the most announced awards wins."""
    neo = yaml.safe_load((CONFIG_DIR / "neo_primes.yaml").read_text(encoding="utf-8"))
    out = []
    for c in neo.get("companies", []):
        rx = re.compile(c["names"], re.I)
        best = None
        for d, ann_ok in ((by_key, True), (ot_key, False)):
            for k, (cid, grp, n) in d.items():
                if rx.search(k) and (best is None or (ann_ok, n) > (best[2], best[3])):
                    best = (cid, grp, ann_ok, n)
        if best:
            out.append((rx, best[:3]))
    return out


def match_contractors(session: Session) -> int:
    cfg = config()
    min_awards = int(cfg["contractor_min_awards"])
    # Eligible: min_awards announced award actions ("contractor"), OR any FPDS Other Transaction agreement. OT-only
    # companies (e.g. Saronic) have no announcements but are on the Companies tab; their matches are stored with an
    # "ot_" method prefix so company profiles show their patents while the research definition of a DoD contractor
    # (contractor_owned, owner_type, holder grouping: CONTRACTOR_MATCH) is unchanged.
    companies = session.execute(text("""
        with ann as (
            select ac.company_id, count(distinct ac.award_action_id) n
            from award_companies ac join award_actions a on a.id = ac.award_action_id and a.published_at is not null
            group by 1),
        ot as (select company_id, count(*) n from fpds_ot_agreements where company_id is not null group by 1)
        select c.id, c.match_key, coalesce(c.parent_company_id, c.id) grp, coalesce(ann.n, 0) n, ann.n >= :m ann_ok
        from companies c left join ann on ann.company_id = c.id left join ot on ot.company_id = c.id
        where coalesce(ann.n, 0) >= :m or ot.n is not null"""), {"m": min_awards}).all()
    # Two key sets: announcement-eligible contractors (the research definition, matched first, exactly as before)
    # and OT-only companies (tried only for assignees no contractor rule matched). Per key: most announced awards.
    by_key: dict[str, tuple[int, int, int]] = {}
    ot_key: dict[str, tuple[int, int, int]] = {}
    for cid, key, grp, n, ann_ok in companies:
        d = by_key if ann_ok else ot_key
        if key and _distinctive(key) and (key not in d or n > d[key][2]):
            d[key] = (cid, grp, n)
    ot_key = {k: v for k, v in ot_key.items() if k not in by_key}
    log.info("%d contractor keys (+%d OT-only) eligible for matching", len(by_key), len(ot_key))
    # prefix rule: only multi-word distinctive keys ("LOCKHEED MARTIN"), never single words
    prefix_keys = {k: v for k, v in by_key.items() if _prefix_eligible(k)}
    ot_prefix = {k: v for k, v in ot_key.items() if _prefix_eligible(k)}

    def by_name(key: str, exact: dict, prefix: dict) -> tuple[tuple | None, str]:
        if key in exact:
            return exact[key], "normalized_name_key"
        toks = key.split()
        for i in range(len(toks) - 1, 1, -1):          # longest proper prefix of 2+ words first
            if " ".join(toks[:i]) in prefix:
                return prefix[" ".join(toks[:i])], "name_key_prefix"
        return None, ""
    # aliases (name lineage): target is the largest company carrying that key, credited to its group
    targets = {key: (cid, grp) for key, cid, grp in session.execute(text("""
        select distinct on (c.match_key) c.match_key, c.id, coalesce(c.parent_company_id, c.id)
        from companies c left join award_companies ac on ac.company_id = c.id
        group by c.id order by c.match_key, count(ac.award_action_id) desc""")).all()}
    aliases = []
    for pat, target in cfg.get("contractor_aliases", []):
        if target in targets:
            aliases.append((re.compile(pat), targets[target]))
        else:
            log.warning("alias target %r not found in companies", target)
    neo_rules = _neo_rules(by_key, ot_key)

    def match(org: str) -> tuple[tuple | None, str]:
        key = normalize_company_name(re.sub(r"\s*\(.*?\)\s*", " ", org)).match_key or ""
        hit, method = by_name(key, by_key, prefix_keys)
        if not hit:
            for rx, (cid, grp) in aliases:
                if rx.search(key):
                    return (cid, grp, 0), "config_alias"
        if not hit:
            hit, method = by_name(key, ot_key, ot_prefix)
            method = "ot_" + method
        if not hit:
            # neo-prime name patterns (config/neo_primes.yaml), the same rule the research uses for these firms:
            # bridges legal-name variants the exact key misses ("ROCKET LAB USA" vs "ROCKET LAB NATIONAL SECURITY")
            for rx, (cid, grp, ann_ok) in neo_rules:
                if rx.search(org):
                    return (cid, grp, 0), "neo_pattern" if ann_ok else "ot_neo_pattern"
        return hit, method

    orgs = session.execute(text("""
        select assignee_id, min(organization) from patents.assignees
        where organization is not null and assignee_id is not null and assignee_type in (2, 3)
        group by 1""")).all()
    rows = []
    for aid, org in orgs:
        hit, method = match(org)
        if hit:
            rows.append({"a": aid, "o": org, "c": hit[0], "g": hit[1], "m": method})
    session.execute(text("TRUNCATE patents.assignee_company_match"))
    if rows:
        session.execute(text("insert into patents.assignee_company_match (assignee_id, organization, company_id, "
                             "group_company_id, match_method) values (:a, :o, :c, :g, :m)"), rows)
    # organization applicants (company pages only; research owner definitions use assignees)
    if session.execute(text("select to_regclass('patents.applicants') is not null")).scalar():
        app_rows = []
        for (org,) in session.execute(text("select distinct organization from patents.applicants")):
            hit, method = match(org)
            if hit:
                app_rows.append({"o": org, "c": hit[0], "g": hit[1], "m": method})
        session.execute(text("TRUNCATE patents.applicant_company_match"))
        if app_rows:
            session.execute(text("insert into patents.applicant_company_match (organization, company_id, group_company_id, "
                                 "match_method) values (:o, :c, :g, :m)"), app_rows)
        log.info("matched %d applicant organization names", len(app_rows))
    log.info("matched assignees by method: %s", {m: sum(r["m"] == m for r in rows) for m in {r["m"] for r in rows}})
    session.commit()
    return len(rows)


# Matches that count as a "DoD contractor" in the research definitions (announced-award eligibility); `ot_*`
# matches (OT-only companies) are used by company profiles only.
CONTRACTOR_MATCH = "match_method not like 'ot\\_%'"


# Owner type of an assignee row `a` (left-joined to assignee_company_match `m`). PatentsView assignee_type:
# 2 US company, 3 foreign company, 4/5 individuals, 6-9 government. Universities are detected by name.
OWNER_TYPE_SQL = r"""
    case when a.assignee_type in (6, 7, 8, 9) then 'government'
         when a.organization ~* '\y(universit|college|institute of technology|polytechnic)' then 'university'
         when m.assignee_id is not null then 'DoD contractor'
         when a.assignee_type = 3 then 'foreign company'
         when a.assignee_type = 2 then 'other US company'
         when a.assignee_type in (4, 5) then 'individual'
         else 'unassigned/other' end"""


def pg_regex(pattern: str) -> str:
    r"""Config patterns use \b word boundaries; PostgreSQL ARE uses \y (\b means backspace there)."""
    return pattern.replace(r"\b", r"\y").replace("'", "''")


def _prefix_clause(col: str, prefixes: list[str]) -> str:
    return "(" + " or ".join(f"{col} like '{p}%'" for p in prefixes) + ")" if prefixes else "false"


def build_flags(session: Session) -> dict:
    cfg = config()
    stats = {"contractor_assignees_matched": match_contractors(session)}
    dod_levels = ", ".join(f"'{x}'" for x in cfg["dod_funding"]["level_one"])
    # one coding method for all years (statement rules); PatentsView's coding remains in gov_interest_org
    gov_table = ("patents.gov_interest_org" if cfg["dod_funding"].get("coding") == "patentsview"
                 else "patents.gov_interest_coded")
    gov_types = ", ".join(str(x) for x in cfg["us_government_assignee_types"])
    owner_case = " ".join(f"when coalesce(raw_organization, organization) ~* '{pg_regex(pat)}' then '{name}'" for name, pat in cfg["dod_owner_patterns"].items())
    core = _prefix_clause("cpc_group", cfg["defense_cpc_core"])
    dual = _prefix_clause("cpc_group", cfg["defense_cpc_dual"])
    session.execute(text("TRUNCATE patents.doc_flags"))
    session.execute(text(f"""
        with funded as (
            select kind, doc_id,
                   bool_or(level_one in ({dod_levels})) dod,
                   bool_or(level_one not in ({dod_levels}) or level_one is null) other,
                   array_agg(distinct coalesce(nullif(level_two, ''), level_one)) filter (where level_one in ({dod_levels})) comps
            from {gov_table} group by 1, 2),
        gov_owner as (   -- government assignee (raw name where known) OR government applicant (AIA filings)
            select kind, doc_id, raw_organization, organization from patents.assignees where assignee_type in ({gov_types})
            union all
            select kind, doc_id, null, organization from patents.gov_applicants),
        owned as (
            select kind, doc_id, true gov, min(case {owner_case} else null end) dod_comp
            from gov_owner group by 1, 2),
        contractor as (
            select a.kind, a.doc_id, array_agg(distinct m.group_company_id) grps
            from patents.assignees a join patents.assignee_company_match m on m.assignee_id = a.assignee_id
            where m.{CONTRACTOR_MATCH}
            group by 1, 2),
        cpcf as (
            select kind, doc_id, bool_or({core}) core, bool_or({dual}) dual from patents.cpc group by 1, 2),
        docs as (
            select kind, doc_id from funded union select kind, doc_id from owned
            union select kind, doc_id from contractor
            union select kind, doc_id from cpcf where core or dual)
        insert into patents.doc_flags (kind, doc_id, filing_year, issue_year, dod_funded, dod_components,
            other_federal_funded, us_gov_owned, dod_owned, dod_owner_component, contractor_owned, contractor_group_ids,
            defense_cpc_core, defense_cpc_dual)
        select d.kind, d.doc_id, extract(year from doc.filing_date)::int, extract(year from doc.issue_date)::int,
               coalesce(f.dod, false), f.comps, coalesce(f.other, false), coalesce(o.gov, false),
               o.dod_comp is not null, o.dod_comp, c.grps is not null, c.grps,
               coalesce(p.core, false), coalesce(p.dual, false)
        from docs d join patents.documents doc on doc.kind = d.kind and doc.doc_id = d.doc_id
        left join funded f on f.kind = d.kind and f.doc_id = d.doc_id
        left join owned o on o.kind = d.kind and o.doc_id = d.doc_id
        left join contractor c on c.kind = d.kind and c.doc_id = d.doc_id
        left join cpcf p on p.kind = d.kind and p.doc_id = d.doc_id"""))
    session.commit()
    # topics: CPC prefixes or title patterns, within flagged documents
    for name, rule in cfg["topics"].items():
        cpc = _prefix_clause("c.cpc_group", rule.get("cpc", []))
        title = rule.get("title")
        conds = []
        if rule.get("cpc"):
            conds.append(f"exists (select 1 from patents.cpc c where c.kind = f.kind and c.doc_id = f.doc_id and {cpc})")
        if title:
            conds.append("d.title ~* :pat")
        session.execute(text(f"""
            update patents.doc_flags f set topics = array_append(coalesce(f.topics, '{{}}'), :name)
            from patents.documents d where d.kind = f.kind and d.doc_id = f.doc_id and ({' or '.join(conds)})"""),
                        {"name": name, "pat": pg_regex(title).replace("''", "'") if title else ""})
        session.commit()
    # links to announced contracts in this database (base PIID match)
    session.execute(text("""
        update patents.doc_flags f set linked_contract_ids = s.ids
        from (select g.kind, g.doc_id, array_agg(distinct c.id) ids
              from patents.gov_interest_contracts g
              join contracts c on c.normalized_primary_contract_number = left(g.normalized, 13)
              where length(g.normalized) >= 13
              group by 1, 2) s
        where s.kind = f.kind and s.doc_id = f.doc_id"""))
    session.commit()
    # first-listed assignee and its owner type, precomputed so analytics never re-derive them per request
    session.execute(text(f"""
        update patents.doc_flags f set first_assignee_id = s.assignee_id, first_assignee_name = s.name, owner_type = s.owner_type
        from (select distinct on (a.kind, a.doc_id) a.kind, a.doc_id, a.assignee_id,
                     coalesce(a.organization, nullif(trim(coalesce(a.individual_first, '') || ' ' ||
                              coalesce(a.individual_last, '')), '')) name,
                     {OWNER_TYPE_SQL} owner_type
              from patents.doc_flags d
              join patents.assignees a on a.kind = d.kind and a.doc_id = d.doc_id
              left join patents.assignee_company_match m on m.assignee_id = a.assignee_id and m.{CONTRACTOR_MATCH}
              order by a.kind, a.doc_id, a.seq) s
        where s.kind = f.kind and s.doc_id = f.doc_id"""))
    session.execute(text("update patents.doc_flags set owner_type = 'unassigned/other' where owner_type is null"))
    session.commit()
    for k, v in session.execute(text("""
        select count(*) docs, count(*) filter (where dod_funded) dod_funded, count(*) filter (where us_gov_owned) us_gov_owned,
               count(*) filter (where dod_owned) dod_owned, count(*) filter (where contractor_owned) contractor_owned,
               count(*) filter (where defense_cpc_core) defense_cpc_core, count(*) filter (where defense_cpc_dual) defense_cpc_dual,
               count(*) filter (where linked_contract_ids is not null) linked_to_announced_contracts
        from patents.doc_flags""")).mappings().one().items():
        stats[k] = v
    return stats
