# Patent ↔ company linkage audit

Date: 2026-12-14. Trigger: the Anduril organization page shows no patents.

## Summary

Anduril shows no patents because of how patents were linked to companies, not because the patent data is missing.
Every place that connects a patent to a company did one of two things. It counted only **defense-core** patents
(DoD-funded, DoD-owned, or a military CPC class: F41, F42, G21J, B63G, H04K), or it matched only the
**first-listed owner**. Most patents from software, autonomy and sensing firms sit in G06, G01S, B64 or H04 classes
and carry no DoD funding statement, so they never passed the filter.

In the committed graph (`storage/ontology/ontology.json`), **33 of the 34 neo-prime and scaled-entrant
organizations have no patent at all**. SpaceX, Palantir, Anduril, Shield AI, Skydio and Joby are among them. X-Bow is the only one with
any (1).

A separate bug in the graph builder **overwrote** counts when several printed names resolved to one organization:
30 organization–technology links lost 271 patents and 121 awards.

## How a patent reaches a company (the bridges)

| # | Bridge | Code | Used by | Finding |
|---|---|---|---|---|
| 1 | Assignee name → company (`patents.assignee_company_match`) | `backend/patents/flags.py::match_contractors` | everything below | Exact key, prefix and alias matching were sound. Legal-name variants of neo-primes were missed (e.g. "Rocket Lab USA" vs "Rocket Lab National Security"). **Fixed** |
| 2 | Company list "patents" column | `backend/api/companies.py::PATENT_SQL` | `/companies` | Counted defense-core grants with the company as first-listed owner only. **Fixed** |
| 3 | Company profile patents | `backend/api/companies.py::company_patents` | `/companies/:id` | Same filter: Anduril-type firms showed "-". **Fixed** |
| 4 | Neo-prime detail patents | `backend/neo/analytics.py::_company` | `/api/neo/company/*` | Read `patents.doc_flags`, which holds defense-flagged documents only, and matched the first-listed owner only. Patents of OT-only firms (Saronic etc.) not in the table at all. **Fixed** |
| 5 | Technology specifics inventors | `backend/tech/specifics.py` | technology pages, graph | Defense-core applications only (by design, now documented). Two bugs: the merge of unmatched spellings into the contractor row depended on document order, and government owners were split by spelling. **Fixed** |
| 6 | Graph `active_in` / `holds` | `backend/ontology/build.py::add_specifics` | org and technology pages | When several rows resolved to one org, the last row's counts replaced the earlier ones. **Fixed, graph rebuilt** |
| 7 | Graph org patent totals | `backend/ontology/build.py` | `/organizations/:id` | The all-filings portfolio (`report.json` → `portfolio`) was never attached to organizations. **Fixed, but needs a re-run** (see below) |
| 8 | Research holder grouping | `backend/patents/holders.py` | invention shares, gap | First-listed owner; OT-only matches excluded on purpose (research definition of a DoD contractor). Unchanged |
| 9 | Portfolio comparison | `backend/industrial_base/portfolio.py` | research report | Correct: any assignee position, all filings, cohort name rules. Not in the committed `report.json` (computed 2026-11-23, before the module existed). No code change |

## Evidence

**Graph overwrite (bridge 6).** I rebuilt the graph from the same committed inputs, with no snapshot, as before.
Entity and relation counts are unchanged (852 orgs, 869 patents, 6,415 relations). On the technology-activity
links, 271 patent counts and 121 award counts were restored. Examples:

| Organization × technology | Before (patents / awards) | After | Merged rows |
|---|---|---|---|
| US government × radar/AESA | 9 / 0 | 32 / 0 | Navy + Air Force spellings |
| RTX × scramjet | 5 / 0 | 13 / 1 | Raytheon, RTX Corporation, United Technologies |
| L3Harris × infrared/EO | 0 / 5 | 1 / 15 | L3Harris Corp., L3 Technologies |

**Company queries (bridges 1–4).** I checked these on a PostgreSQL fixture built from the real migrations. Anduril
owns 3 grants: one in F41H (defense-core), one in a non-military class, and one jointly owned where Anduril is the
second-listed owner. It also has 1 published application.

| Query | Old | New |
|---|---|---|
| Companies list, Anduril group | 1 | 3 |
| Company profile, Anduril | 1 (defense-core only) | 3 total, of which 1 defense-core |
| Neo-prime detail, Anduril | missed both non-defense grants (absent from `doc_flags`) and the co-owned grant | 3 grants + 1 application |
| "Rocket Lab USA, Inc." assignee | unmatched | matched to Rocket Lab (`neo_pattern`) |
| "Shield AI, Inc." vs company "Shield Technologies" | unmatched | still unmatched (no false merge) |

## What changed

- **Company patents = everything the company owns.** The list, profile and neo-prime detail count every granted
  patent with the company among its owners, in any assignee position and any class. The defense-core count is shown
  as a subset. The research definitions (contractor-owned, owner type, invention shares, HHI) are untouched.
- **Neo-prime name patterns as a last-resort bridge.** `match_contractors` falls back to the `names` patterns in
  `config/neo_primes.yaml`, the rule the research already uses for these firms. The pattern is tried only after
  exact, prefix and alias matching fail, and only against eligible companies. The method is recorded as
  `neo_pattern`, or `ot_neo_pattern` for OT-only firms, which stay out of the research definition.
- **Specifics.** Government owners are keyed by service (`government_name`): both "The United States of America,
  as represented by the Secretary of the Navy" and "The Government of the United States of America, …" become one
  holder. Contractor-matched patents are indexed before unmatched spellings, so the merge no longer depends on
  document order.
- **Graph.** Rows that resolve to one org are summed, and `merged_names` lists them. Covered companies get a
  `portfolio` attribute (all filings). When the report lacks one, the coverage notes and the org page say so instead
  of implying zero patents.
- **UI.** The org page shows "Patents (all filings)" when the portfolio is present, otherwise "Patent records
  (defense-core, tech-matched)". The company profile shows granted patents split into defense-core and other.
- **Tests.** Four new tests: graph merge sums, portfolio attachment and missing-portfolio note, neo-pattern bridge
  without false merges, and order-independent owner merge. All 170 tests pass with a database (136 without).

## Not fixed here (and why)

1. **The committed static data cannot show Anduril's portfolio yet.** Regenerating it needs the PatentsView
   database, which is not in this repository and could not be downloaded here (Zenodo is not reachable from this
   environment, and the PatentsView S3 bucket returns 403). Run on the machine that has the database:
   ```powershell
   python -m backend.cli patents-flags        # re-match assignees (adds neo_pattern matches)
   python -m backend.tech.specifics           # specifics with the owner-key fixes
   python -m backend.cli ib-report            # adds the portfolio section to report.json
   python -m backend.cli ontology-build       # attaches portfolios to organizations
   python scripts/export_static.py            # static deployment
   ```
2. **Technology pages count defense-core applications only.** This is deliberate: those pages measure defense
   invention. A firm with no defense-core filings in a technology still shows 0 patents there.
3. **Owner at filing, not current owner.** USPTO reassignments are not loaded, so patents bought later stay with the
   original filer (original-owner view, as documented).
4. **Applications without an owner.** About a third of recent published applications name no assignee until grant.
   Recent years are undercounted for every company.
5. **Merged award counts can double-count an award.** When two subsidiaries of one group share an award, the merged
   graph link counts it twice. This is rare; the dollar values are unaffected, because only sole awards carry value.
6. **Traditional-prime patterns are not used as a match fallback.** Several include acquired subsidiaries. Using
   them would move acquired firms' patents to the acquirer and break the original-owner view.
