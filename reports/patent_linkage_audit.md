# Patent ↔ company linkage audit

Date: 2026-12-14, second round 2026-12-17. Trigger: the Anduril organization page shows no patents; then other organizations still showing 0.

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

## Second round (2026-12-17): organizations still showing 0

After the first round, many organization pages still showed 0 patents for firms that plainly have them. The graph
was internally consistent, so the zeros came from what the graph was given, not from how it was built. Four causes:

1. **No portfolio for most organizations.** Only the report's covered companies could get a whole-portfolio count,
   and the committed `report.json` predates that section. Every other organization fell back to defense-core,
   technology-matched records, which is 0 for most commercial firms.
   **Fix:** `backend/patents/org_portfolios.py` reads the PatentsView release directly (Zenodo record 15783125). It
   resolves every owner name with the same `classify()` rules as the graph and writes
   `storage/ontology/org_patents.json`. The graph builder attaches that file to every organization; organizations
   with no filings get an observed 0. Inventions are counted once per application, so a grant and its published
   application are one invention.
2. **Applicant-only filings were invisible.** Since the America Invents Act (2012), a company is often named only as
   the *applicant* on a published application. PatentsView fills the assignee on only about a third of
   applications. Anduril's disambiguated application-assignee rows: **0**.
   **Fix:** organization applicants are an owner source in `org_portfolios`. In the database path, a new
   `patents.applicants` table and `patents.applicant_company_match` (migration `d4b7e1a9c3f5`, filled by
   `patents-load --steps applicants` and `patents-flags`) feed the company list, the profile and the neo-prime
   detail. Anduril went from 34 to 64 inventions.
3. **Name rules captured unrelated firms.** Running the cohort and neo-prime patterns over every owner name
   (about 600k distinct names) turned up false matches. These were inflating some firms and, in the per-organization
   view, would have moved other firms' patents onto defense primes:

   | Rule | Wrongly captured (examples) |
   |---|---|
   | Parsons | Parsons Extreme Golf (Parsons fell from 804 to 30 inventions) |
   | SAIC | SAIC Motor, SAIC-GM |
   | RTX | RTX A/S, RTX Telecom, Uniroyal Goodrich Tire, Penn United Technologies |
   | Leonardo DRS | DRS Vascular, DRS Medical, "Drs." (doctors) in owner names |
   | Boeing / GD | InSitu Therapeutics, Insitu Foods, Gulfstream Home & Garden |
   | BAE / Kratos / CACI | BAE Industries, Kratos Analytical, CACI Microlift |
   | Neo-primes | Shield Air Solutions, Epirus Biopharmaceuticals, Joby Photo, Wistaria (Istari), NeroSearch, Lemach, Forterra Pipe, Ursa Major Media, Greyscale AI and Siscale AI (Scale AI), Red Catalpa (Red Cat) |

   **Fix:** tightened patterns in `config/company_cohorts.yaml` and `config/neo_primes.yaml`, with a regression test
   listing each false match and the right names that must still match. One genuine miss was found as well:
   "Northrup Grumman" (misspelled) now goes to Northrop Grumman.
4. **Legal-name variants of graph organizations.** "Oceaneering International, Inc." versus graph name "Oceaneering",
   or "The Henry M. Jackson Foundation for the Advancement of Military Medicine" versus "Henry M. Jackson
   Foundation". **Fix:** a graph name can claim an owner name it prefixes. Two guards apply. The graph name must be
   distinctive (the contractor prefix rule, or one brand-like word of 8+ letters). Every extra word in the owner
   name must be a legal form, an IP-holding or research-arm word, or a place ("Microsoft Technology Licensing",
   "Keysight Technologies Singapore Holdings"). An audit of the 80 organizations this rule first credited found
   look-alikes: Aardvark Medical, Surefire Medical, Delphinus Medical, General Hospital Supply, General Hospital of
   Chinese PLA, Ursa Major Media, Active Air Pet Crates, Integration Associates. The second guard removes them.

**Result in the committed graph:** 527 of 851 organizations now have a filings count. Selected organizations
(inventions / granted / defense-core):

| Organization | Before | After |
|---|---|---|
| Anduril | 0 | 64 / 34 / 6 |
| Palantir | 0 | 1,779 |
| Skydio | 0 | 232 / 133 / 0 |
| Joby Aviation | 0 | 178 |
| SpaceX | 0 | 146 / 106 / 0 |
| Northrop Grumman | defense-core sample | 1,449 / 1,275 / 116 |
| Parsons | 804 (wrong) | 30 |

**Organizations that still show 0** (324). Most are small contractors and service firms that have never filed.
Seven are neo-primes with nothing published through the end of the PatentsView release (2024): Castelion, Overland
AI, Neros, Hermeus, Picogrid, Saronic and Second Front. The rest of the zeros fall into three groups:
- **Filing after the release.** Applications publish 18 months after filing, so 2024–2026 filings are not in the
  data yet.
- **Filed under a parent or sister entity.** For example, Astroscale US's filings are under Astroscale Japan, Israel
  or Holdings. Amazon Web Services files as Amazon Technologies. These are not merged, to keep the original-owner
  view and avoid crediting parents with subsidiaries.
- **Legal name differs from the contract name.** For example, "Hadrian Manufacturing Inc." may be Hadrian, but it
  was not confirmed, so it is not linked.

## Not fixed here (and why)

1. **The database-backed pages need a re-run.** The static graph is regenerated and committed. The company list,
   company profile and neo-prime detail read PostgreSQL, so run this on the machine that has the database:
   ```powershell
   alembic upgrade head                                  # patents.applicants + applicant_company_match
   python -m backend.cli patents-load --steps applicants # organization applicants from PatentsView
   python -m backend.cli patents-flags                   # re-match assignees and applicants
   python -m backend.tech.specifics                      # specifics with the owner-key fixes
   python -m backend.cli ib-report                       # adds the portfolio section to report.json
   python -m backend.patents.org_portfolios              # org_patents.json (needs the PatentsView files)
   python -m backend.cli ontology-build                  # attaches portfolios to organizations
   python scripts/export_static.py                       # static deployment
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
