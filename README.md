# Defense Procurement Intelligence Platform

Turns U.S. Department of Defense daily contract announcements
(`https://www.war.gov/News/Contracts/`) into an auditable, normalized PostgreSQL
dataset with a React research interface.

The design follows the Orange Book normalization approach:

1. Preserve the raw source.
2. Parse deterministically.
3. Isolate the ambiguous cases.
4. Reuse resolved mappings.
5. Never confuse the published fact with our interpretation of it.

```
archive pages ──A discover──▶ articles + URL aliases (persisted before fetch)
               ──B fetch────▶ raw HTML on disk (content-hashed) + body text
               ──C segment──▶ agency sections → candidate award blocks (offline, from stored HTML)
               ──D extract──▶ award_actions + typed amounts, identifiers, locations, evidence
                              (normalization_cache; human corrections re-applied by block hash)
               ──E normalize▶ companies/aliases, agencies, contracts, classification, correction links
               ──F validate─▶ traceability checks, duplicates, review_queue
               ──G publish──▶ API / analytics (records with open *errors* are withheld)
```

> **Current data status (read first).** On 2026-11-18 the source site returned
> **HTTP 403 "Access Denied" (Akamai)** to automated requests from the development
> machine, including for `robots.txt`. The crawler respects access controls, so it
> recorded the block and stopped. No pages were scraped, and no browser
> impersonation, proxying or mirrors were used.
>
> The pipeline, database, API and UI are complete and tested against clearly
> labeled **synthetic** fixtures. See [Running the real ingestion](#running-the-real-ingestion)
> for the options.

---

## 1. Local setup (Windows, no Docker)

Requirements: Python 3.11+, Node 20+, PowerShell.

```powershell
# PostgreSQL 18, portable, installed inside the repo (.postgres\, port 5433, localhost only)
.\scripts\postgres.ps1 install      # one-time download of the official EDB binaries
.\scripts\postgres.ps1 init         # creates defense_procurement, _test and _demo databases
# later sessions: .\scripts\postgres.ps1 start   /   stop

# Backend
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"      # add ,ai for the optional Anthropic integration
copy .env.example .env                        # defaults already point at localhost:5433
.\.venv\Scripts\alembic upgrade head

# API  (OpenAPI docs at http://localhost:8000/docs)
.\.venv\Scripts\python -m uvicorn backend.main:app --port 8000 --reload --reload-dir backend

# Frontend (second terminal), at http://localhost:5173; /api is proxied to :8000
cd frontend
npm install
npm run dev
```

If you already run PostgreSQL elsewhere, point `DATABASE_URL` at it and skip the
`postgres.ps1` steps.

### Demo database (synthetic fixtures, kept separate from real data)

```powershell
$env:DATABASE_URL = "postgresql+psycopg://dpi@localhost:5433/defense_procurement_demo"
.\.venv\Scripts\alembic upgrade head
.\.venv\Scripts\python -m backend.cli import-html tests\fixtures\synthetic\contracts_sep_26_2014.html tests\fixtures\synthetic\contracts_sep_29_2014.html --synthetic
.\.venv\Scripts\python -m uvicorn backend.main:app --port 8000      # same shell, so it serves the demo DB
```

Synthetic records are flagged `articles.is_synthetic = true`. The UI shows a
persistent warning banner whenever any exist, and the research SQL excludes them.
`python -m backend.cli purge-synthetic` deletes them.

## 2. Pipeline commands

| Command | Stage |
|---|---|
| `python -m backend.cli discover --start 250 --end 300` | A. Crawl archive pages and persist article links. Resumes by default; `--no-resume` re-fetches. |
| `python -m backend.cli fetch --resume [--limit N]` | B. Download articles not yet fetched (and retry failures). |
| `python -m backend.cli segment --all [--force]` | C. Segment stored HTML (no web requests). |
| `python -m backend.cli extract --all [--force]` | D. Deterministic extraction (cached by block hash + parser version). |
| `python -m backend.cli normalize --all [--force]` | E. Companies, agencies, contracts and classification. |
| `python -m backend.cli enrich [--limit N] [--piid ...] [--force]` | E2. Looks up each contract on USAspending.gov (FPDS) by PIID. See [Federal award enrichment](#federal-award-enrichment). |
| `python -m backend.cli fpds-ot [--since 2023-10-01] [--until ...] [--force] [--max-pages N]` | E3. Harvests DoD Other Transaction agreements from FPDS by contract type (a separate source). See [Other Transaction agreements](#other-transaction-agreements-fpds). `--relink` re-matches companies offline. |
| `python -m backend.cli validate` | F. Data-quality checks and the review queue. |
| `python -m backend.cli publish` | G. Publish validated records. |
| `python -m backend.cli ingest --start 250 --end 300 --resume` | Runs A through G. |
| `python -m backend.cli export --format csv` | Writes `storage/exports/awards_*.csv`, `award_companies_*.csv` and `award_amounts_*.csv`. |
| `python -m backend.cli import-html <files or folder>` | Imports saved article pages offline, then runs C through G. |
| `python -m backend.cli process-article --id 606695 --show` | Re-parses one article for debugging (by article ID or `--url`). |
| `python -m backend.cli audit-gaps` | Reports article-ID jumps and date gaps. Report only; makes no requests. |
| `python -m backend.cli status` | Coverage, status counts and recent runs. |

Every stage:

- writes a `pipeline_runs` row (status `success`, `partial`, `blocked` or `failed`, plus stats);
- records failures in `crawl_errors` or on the article row;
- is idempotent: reruns replace an article's derived rows inside a transaction, and unique constraints prevent duplicates;
- can be rerun independently.

After a parser change, bump `PARSER_VERSION` in `backend/config.py` and run
`segment`, `extract` and `normalize` with `--force`, then `validate` and `publish` (a re-parse
unpublishes records until they are validated again). Nothing is downloaded again.

### Federal award enrichment

Announcements are terse. `enrich` joins every PIID-backed contract to the federal record
on USAspending.gov, which republishes FPDS. The API is public and needs no key, and
requests use the same rate limit, backoff and User-Agent as the crawler.

- **Matching:** exact PIID only (dashes stripped). Contracts are searched first, then IDVs;
  PIIDs whose 9th character is A/D/G/H are searched as IDVs first. If several agencies
  share a PIID, the DoD award wins; if that still leaves more than one, the row is `ambiguous`.
- **Stored in `contract_enrichments`:** FPDS description, PSC (code, description, top-tier
  category), NAICS, DoD acquisition and claimant program, awarding and funding offices,
  recipient name and UEI, parent IDV, competition and offers, pricing, period and place of
  performance, obligations, and the full API response (`raw_award`).
- **Stored in `contract_transactions`:** every reported action with its modification
  number and its own description. The award detail API returns these as
  `federal_record.transactions`, plus the one whose modification number matches the
  announcement as `matching_transaction`.
- **Sanity check:** `recipient_matches_announcement` is false when the FPDS recipient
  looks unrelated to the announced contractor, which usually means a misread PIID.
- **Reruns:** contracts already looked up are skipped. `not_found` and `ambiguous` rows are
  retried after `ENRICH_RETRY_NOT_FOUND_DAYS` (14), because DoD may report up to 90 days
  after award. `matched` rows are refreshed after `ENRICH_REFRESH_MATCHED_DAYS` (90), and
  `error` rows are retried on every run.
- **Not covered:** classified awards, and Other Transaction agreements: USAspending does not
  carry OTAs. They are harvested separately from FPDS (next section). Searches only reach
  awards from FY2008 onward.

### Other Transaction agreements (FPDS)

OTAs are often missing from the daily announcements, and USAspending does not carry them, so a
company funded mainly through OTAs could be missing entirely. For example, Saronic's $457M Navy
Corsair agreement (N00024-25-9-6305) was in neither source. `fpds-ot` reads the public FPDS ATOM
feed (no key needed) **by contract type and signature-date window, not by company**, so
OT-only companies are found too:

```
AWARD_TYPE:"OTHER TRANSACTION" DEPARTMENT_ID:"9700" SIGNED_DATE:[2025/05/01,2025/05/31]
```

- **Stored in `fpds_ot_transactions`:** one row per FPDS action (base award or modification) for
  agreements, orders under OT IDVs, and the OT IDVs themselves. Each row holds the values,
  agreement type (prototype, production or research), vendor and UEI, consortium flag, office,
  PSC and the original ATOM entry (`raw_xml`).
- **The `fpds_ot_agreements` view:** one row per agreement. The current totals come from the latest
  action, because FPDS totals are cumulative. Orders inherit the consortium flag of their parent
  OT IDV. `announced_contract_id` is set when the same agreement number also appears in a
  daily announcement.
- **Separate source:** OT values are never added into announced values. The API and UI show
  them side by side. OT IDV values are reported separately, because their orders carry the spending.
- **Consortium OTs:** many prototype OTs are awarded to a consortium manager (ATI, NSTXL and
  others), which FPDS lists as the vendor. They are flagged `consortium`. The performing companies
  are not visible in FPDS.
- **Companies:** a UEI that is already linked reuses its company. Otherwise the FPDS vendor name goes
  through the normal company normalization (alias cache, then an exact or suffix-equivalent match),
  and a new company is created only when neither matches. Nothing is merged on similarity.
- **Resuming:** windows are calendar months and progress is saved per page. Completed windows are
  skipped, except those that ended within `--refresh-days` (120). Those are always re-read,
  because DoD reports late.
- **Not covered:** classified OTs, and agreements not yet reported to FPDS. Agreements signed
  before `--since` appear only through later modifications.

## 3. Crawler etiquette

- **User-Agent:** honest and descriptive; the browser is never impersonated.
- **robots.txt:** honored. If robots.txt itself is denied (401/403), the site is treated as refusing automated access and the stage stops.
- **Request rate:** at most 1 request per second, sequential.
- **Retries:** exponential backoff for 429 and 5xx responses and timeouts, honoring `Retry-After`. 404 is recorded as `not_found`.
- **Access denied:** an "Access Denied" or 403 response sets the page to `blocked` and is written to `crawl_errors`. After `MAX_CONSECUTIVE_BLOCKS` blocks the stage stops, and completed work is preserved.
- **No CAPTCHA solving**, no proxies, no Playwright stealth.
- **Link discovery:** every element attribute is scanned for the article path pattern (`/News/Contracts/(Contract/)?Article/<id>/<slug>`) instead of relying on one CSS class.
- **Verification:** each candidate is confirmed as a daily announcement by its title or slug. Unrelated `/News/Contracts/` articles are rejected.
- **Deduplication:** articles are deduplicated by numeric ID. Every alias URL is kept in `article_urls`, and identical bodies under different IDs are linked through `duplicate_of_article_id`.
- **Pages with zero links** are marked `empty` with `needs_investigation`, never treated as complete.

### Running the real ingestion

1. **From a network the site permits:**
   `python -m backend.cli ingest --start 250 --end 300 --resume`.
   If it is blocked, the run reports `blocked` and stops.
2. **Offline import of pages you saved with a browser:** open each daily article,
   choose *Save page as… → HTML only* into a folder, then run
   `python -m backend.cli import-html path\to\folder`.
   The canonical URL and article ID are read from the page.
3. **Internet Archive mode** (`--source wayback`, or `SOURCE_MODE=wayback` in `.env`).
   This downloads the original archived bytes of the same official URLs through
   `web.archive.org`, using the same polite client (archive.org robots.txt,
   ≤1 request/second, backoff).
   - The snapshot closest to `WAYBACK_TIMESTAMP` is used.
   - If no capture exists under war.gov, the same path on defense.gov is tried,
     then every known alias URL.
   - Each page and article records `retrieved_via='wayback'`, the mirror URL and
     the snapshot timestamp. The contract detail page links to the snapshot.
   - An archived capture of an error page is rejected, never parsed.
   - If archive.org itself refuses access, the stage stops.

   ```powershell
   # small trial first, then the full range (resumable; re-run the same command after interruptions)
   python -m backend.cli discover --start 1 --end 2 --source wayback
   python -m backend.cli fetch --limit 5 --source wayback
   python -m backend.cli ingest --start 1 --end 250 --source wayback --resume
   ```

   Archive listing pages were captured at different times, so page N's content
   differs between snapshots. Articles are deduplicated by ID, and
   `audit-gaps` reports holes left by missing captures. Expect roughly 1–3 hours
   for pages 1–250 at one request per second.

## 4. Data model (PostgreSQL)

| Layer | Tables |
|---|---|
| **Source (never rewritten)** | `archive_pages`, `articles` (HTML path, body text, content hash, statuses), `article_urls`, `segments` (paragraph group, published agency heading, position, confidence) |
| **Interpretation (rebuildable)** | `award_actions`, `award_companies` (many-to-many with the published name and location), `award_amounts` (every $ phrase with its semantic type), `contract_identifiers`, `award_locations`, `award_tags`, `extraction_evidence` (per-field source text and method) |
| **Entities** | `companies`, `company_aliases` (this table is the company-normalization cache), `agencies`, `categories` (versioned taxonomy), `tags`, `contracts` (only created from a contract number) |
| **Federal records (separate sources)** | `contract_enrichments` + `contract_transactions` (USAspending, joined by PIID), `fpds_ot_transactions` + view `fpds_ot_agreements` (FPDS Other Transactions, harvested by type), `fpds_harvest_windows` |
| **Human / ops** | `manual_corrections` (keyed by block hash), `review_queue`, `normalization_cache`, `crawl_errors`, `pipeline_runs`, `audit_log` |

Design notes:

- Money is stored as `NUMERIC(20,2)` and serialized by the API as exact strings.
- Full-text search uses a generated `tsvector` with a GIN index.
- Indexes cover date, agency, category, value, company and contract number.
- Migrations live in `migrations/` (Alembic).

## 5. Extraction and normalization rules

**Segmentation.** Agency headings are short, upper-case paragraphs without dollar
amounts. The published heading is kept verbatim, and `config/agencies.yaml` maps it
to a canonical agency. Unknown headings become their own agency and are flagged
for review. An award block opens on award language ("X, City, State, was
awarded…"). The following paragraphs are attached to it:

- continuation paragraphs (work location, funding);
- contractor lists split across paragraphs (paragraphs ending in `;` or `, and`);
- separate award sentences within one block, which are split into independent
  actions that share a `group_key`.

Small-business footnotes and other boilerplate are dropped as notes.

**Amounts.** Every dollar phrase gets a semantic type: `announced`, `ceiling`,
`modification`, `option`, `order`, `obligated`, `cumulative`, `total_with_options`,
`estimated` or `funding`.

- `announced_value` is the first amount in the award clause. It is never the
  largest amount in the paragraph.
- `value_type` records what that amount means. For example, a shared ceiling
  awarded to several companies is `collective_ceiling`, and an option exercise is
  `option_amount`.
- Fiscal-year funding is captured separately and never becomes the contract value.

**Collective awards.** One `award_actions` row carries the value. Each company gets
an `award_companies` row with `allocation_amount = NULL` unless the source publishes
a company-specific amount. Company-specific contract numbers in parentheses are
attached to the right company.

**Modifications and corrections.**

- Modifications and options record the parent contract number and the modification
  number (P000xx). Actions are linked to `contracts` only through contract numbers;
  a matching company name is never enough.
- Correction notices are separate actions with no counted value. They link to the
  original when the contract number and referenced date agree.
- The original is never overwritten. It is flagged for review instead, and a
  reviewer can mark it `superseded`.

**Companies.** Deterministic normalization: case, punctuation, a leading "The", and
legal suffixes (`COMPANY` → `CO`, `CORPORATION` → `CORP`, and so on). Names merge
automatically only when:

- the normalized names are identical; or
- the match keys are equal and the legal-form families are compatible.

Inc. vs LLC, joint ventures and divisions are never merged. Near matches (≥0.90
similarity) are only suggested in the review queue. Published affiliations such as
"Sikorsky Aircraft Corp., a Lockheed Martin Co." are stored as text. Merges made in
review become manually verified aliases, reused on every future ingest.

**Company groups.** Separately from merging, related entities are grouped so rolled-up
views ("Group related companies", on by default) show one row per company family. A
group never changes which entity an award belongs to. It is one level deep, and each
link records how it was made (`companies.parent_method`):

- `published`: the announcement prints "Parent, Division" or "a division/subsidiary of X";
- `name_family`: automatic. Another company's whole name is the leading part of this
  one's ("Palantir USG Inc." under "Palantir"), and that name is distinctive: not a
  place, not a short token, not listed in `config/company_families.yaml`, and it starts
  company names more often than it appears inside them. Joint ventures are never grouped.
  Recomputed at the end of every `normalize`;
- `manual`: set on the company profile ("Group under…" / "Keep standalone"). It
  overrides the other two and survives re-normalization. "Undo manual decision" returns the
  company to automatic grouping.

**Classification.** `config/classification_rules.yaml` (taxonomy `2025.1`) gives
each award:

- a primary category, chosen by keyword and phrase scoring plus the program's
  platform type from `config/programs.yaml`;
- an optional subcategory, assigned only when its required term groups all match;
- secondary category tags;
- technology tags (AI, machine learning, autonomy, cyber, …).

Below the threshold the award stays "Other / Unclassified". The method,
confidence, matched terms and taxonomy version are stored on every award.

**AI assistance (optional, off by default).** Set `AI_PROVIDER=anthropic` and
`ANTHROPIC_API_KEY` to enable it.

- Only blocks with rule confidence below `AI_CONFIDENCE_THRESHOLD` are sent, one
  paragraph each, capped at `AI_MAX_CALLS_PER_RUN`.
- The model returns Pydantic-validated JSON with a verbatim quote for every value.
  Values whose quote or number is not found in the source are rejected.
- AI values only fill fields the rules left empty, and those records are flagged
  for review.
- Results are cached by (block hash, task, model, prompt version).

The ≥95% no-LLM target has **not been measured on real data yet**, because no real
pages were available.

**Human corrections** take precedence over everything else. They are stored
against the paragraph's hash and re-applied automatically after any re-parse.
`audit_log` records every review action.

## 6. Counting policy (analytics)

The policy is also served at `GET /api/analytics/methodology`.

- **Unit:** the award action.
- **Counted actions:** published; correction notices and superseded records excluded.
- **Announced value:** sum of `announced_value`, with collective ceilings counted
  **once**. Cumulative, total-with-options and obligated amounts are never added.
- **Company direct value:** sole-awardee value plus published allocations.
- **Company shared-vehicle value:** reported separately and never divided.
- Announced values are **not expenditures**.
- Daily announcements cover only awards above the publication threshold.
- A missing bid disclosure means *unknown*, not zero bids.

`sql/research_queries.sql` defines a `counted_awards` view and example queries
for the twelve research questions, each with its caveats.

## 7. API

FastAPI with OpenAPI docs at `/docs`. Endpoints:

- `GET /api/health`
- `GET /api/articles`, `/api/articles/{id}` (plus `/html` for the preserved original)
- `GET /api/awards` (server-side filtering, sorting and paging; full text with `q`), `/api/awards/{id}`, `/api/awards/export` (CSV of the current filter)
- `GET /api/companies`, `/api/companies/{id}`
- `GET /api/agencies`, `/api/categories`
- `GET /api/analytics/overview`, `/timeseries`, `/contractors`, `/categories`, `/breakdown`, `/methodology`
- `GET /api/ingestion/status`
- `GET /api/review-queue`, `POST /api/review-queue/{id}/resolve`
- `POST /api/awards/{id}/reclassify`, `/correct`, `/supersede`, `/restore`
- `POST /api/companies/merge`
- `GET /api/audit-log`

## 8. Frontend

React, TypeScript, Vite, Tailwind v4 and Recharts. The interface is an intelligence navigation
platform over one entity graph (section 15). Its sections:

| Route | What it is |
|---|---|
| `/` Overview | "What would you like to understand about the defense industrial base?": universal search, six investigation entry points, a compact research briefing (every finding links to its evidence) and graph coverage |
| `/explore` Explore | Three-panel explorer: filters, results and analysis, context and evidence. All state is in the URL |
| `/technologies`, `/technologies/:key` | The 14 NSSTS areas and their specific technologies; area and technology profiles |
| `/organizations`, `/organizations/:key` | Resolved organizations (company groups, universities, government owners) and their profiles |
| `/procurement` | Obligations by recipient type and concentration, prototype OTs, the invention–procurement gap, buyers |
| `/patents`, `/patents/record/:key` | Defense invention by definition, patent records |
| `/contracts/:key`, `/ota/:key` | Contract and Other Transaction records |
| `/agencies(/:key)`, `/priorities(/:key)` | Buyers and owners; national-security priorities |
| `/research`, `/findings(/:id)` | The curated research report (unchanged content) and one page per finding with its drill-down |
| `/companies(/:id)`, `/awards/:id` | The contractor directory and announcement record pages from the database snapshot (kept) |

The header search (`/` focuses it) covers every entity type and the findings. Enter opens the
highlighted result or an exact name match; anything else becomes an explorer query. Pages are
code-split, so the first screen loads only the shell (about 115 KB gzipped).

Charts use the validated reference palette in fixed order, with light and dark
themes and a table view toggle.

## 9. Tests

```powershell
.\.venv\Scripts\python -m pytest            # 50 tests; integration tests use TEST_DATABASE_URL (wiped)
```

The tests cover:

- the Boeing Sept. 26, 2014 golden case;
- collective ceilings counted once;
- one contractor with several contract numbers;
- modification with parent contract and percentage work locations;
- option exercise;
- correction linking without overwriting the original;
- missing amount;
- several typed dollar values in one paragraph;
- unusual punctuation (AT&T, L-3, JV, "Zeta-Omega Technologies, LLC");
- a contractor list split across paragraphs;
- alternate URLs and duplicate content;
- offline re-parse;
- idempotent reruns;
- manual corrections surviving a re-parse;
- crawler behavior: block → stop, 429 → retry, robots disallow, resume;
- API filters, detail, profile, overview, review and export.

All fixture HTML in `tests/fixtures/synthetic/` is **hand-written synthetic** data
labeled as such. The Boeing paragraph is reconstructed from the facts in the
project brief. Replace the fixtures with saved real HTML when access is available
and re-run the tests.

## 10. Known limitations

- **No real pages have been parsed.** Selectors and heuristics were written for the
  DNN page structure and checked against two synthetic layouts. The first real run
  should start with a small `--limit` and a review of the data-quality page before
  the full crawl.
- Archive page numbering shifts as new announcements are published, so pages 250–300
  cover different dates over time. Stable article IDs and the alias table keep this
  safe, but the date range of "pages 250–300" depends on when you crawl.
- Supplementary probing of neighboring IDs is not implemented. `audit-gaps`
  reports ID and date gaps without making requests.
- Single local reviewer; no authentication.

## 11. Defense patent analysis

Question: how has defense-sector patenting evolved, and which technologies and actors drive it? Page: `/patents`;
API: `/api/patents/*`; definitions in `config/defense_patents.yaml`; method notes are served with every response.

**Sources (official, free)**

| Years | Source | Access |
|---|---|---|
| 1976-2024 grants, 2001-2024 applications | USPTO PatentsView final release (Zenodo, DOI 10.5281/zenodo.15783125, CC-BY-4.0) | no key |
| 2025 onward | USPTO weekly full-text XML (PTGRXML grants, APPXML applications) | free key at data.uspto.gov, `USPTO_API_KEY` in `.env` |
| technology classes, all years | USPTO CPC Master Classification Files (one vintage for every year) | same key |

**Commands (run in order for a full build; each is idempotent)**

```powershell
python -m backend.cli patents-download                      # PatentsView tables (Zenodo; keep --workers 1)
python -m backend.cli patents-download --tables g_assignee_not_disambiguated pg_assignee_not_disambiguated g_applicant_not_disambiguated pg_applicant_not_disambiguated
python -m backend.cli patents-load                          # PatentsView -> patents schema (all steps)
python -m backend.cli patents-bulk                          # USPTO weekly XML from 2025-01-01; reruns load only new weeks
python -m backend.cli patents-mcf                           # reclassify all years from the latest Master Classification File
python -m backend.cli patents-code-statements               # code every federal-interest statement (one rule set, all years)
python -m backend.cli patents-flags                         # contractor matching, defense flags, topics, contract links
```

Weekly refresh: `patents-bulk`, then `patents-code-statements` and `patents-flags` (monthly: `patents-mcf` first).
`patents-load` refuses truncating steps once weekly data is loaded unless `--force` is given.

**Definitions (stored as separate flags, never combined silently)**: DoD-funded (federal-interest statement coded to
DoD by `backend/patents/gov_statement.py`), US-government-owned and DoD-owned (federal assignee by as-printed name, or
federal applicant), contractor-owned (owner name matched to a company with 3+ announced awards; exact key, multi-word
prefix, name-lineage alias, or the neo-prime name pattern in `config/neo_primes.yaml`), military CPC classes (F41, F42, G21J, B63G, H04K), dual-use classes, and 12 topics.

**Validation (December 2024 week covered by both sources)**: dates and application numbers 100%; assignee presence
99.5-100%; federal-interest statements 100% (grants) / 96% (applications). Agency coding agrees with PatentsView's
DoD components 98-100% where the statement text supports PatentsView's label, in every decade checked. Run
`python -m backend.patents.validate_bulk <weekly zip> <g|p>` to repeat the comparison.

**Limits**: filing-year counts are incomplete for recent years (grants ~5 years, applications ~2 years); secret
patents are never published; federal-interest statements are self-reported; owner names after 2024 are not
disambiguated (name keys join variants); government-owned application counts rise 2013-2018 partly because the AIA
made owners visible at publication.

**Company patents vs defense-core patents.** A company's patents (Companies list, company profile, neo-prime detail)
are every granted patent with the company among its owners, in any assignee position and any patent class; the
defense-core subset (DoD-funded, DoD-owned or a military CPC class) is shown next to it. Earlier builds counted only
defense-core grants whose first-listed owner was the company, which showed zero for defense firms that patent in
software, sensing and aircraft classes without a DoD funding statement (Anduril, Shield AI, Skydio, Palantir). The
research definitions (contractor-owned, owner type, invention shares) are unchanged. See
`reports/patent_linkage_audit.md`.

## 12. Technology direction (patents + contracts)

One technology lens over both datasets, so "where is defense technology going?" can be answered from invention
(patents) and from money (DoD contract announcements) with the same definitions. Page: **/technology**; API:
`/api/tech/*`; rules: `config/tech_areas.yaml`; code: `backend/tech/`.

**Framework.** DoD's 14 Critical Technology Areas (USD(R&E), *Technology Vision for an Era of Competition*, Feb
2022): biotechnology, quantum science, future-generation wireless, advanced materials, trusted AI and autonomy,
integrated network systems-of-systems, microelectronics, space technology, renewable energy generation and storage,
advanced computing and software, human-machine interfaces, directed energy, hypersonics, integrated sensing and
cyber. The names are DoD's; the mapping rules are ours and are published in the YAML.

**How documents are assigned** (a document can be in several areas; every match stores the rule and evidence):

| | Patents | Contracts |
|---|---|---|
| Codes | any of the patent's CPC codes (Master Classification File vintage, all years) | – |
| Text | same phrase rules on title + abstract | same phrase rules on the announcement (awardee name, contracting-office, funding and location sentences removed) + USAspending description |
| Extra | mission domain from CPC (aircraft, ships, ground vehicles, weapons, space) | R&D stage from the USAspending PSC description; domain from the contract category |

**Build** (after the patent pipeline in section 11 and contract enrichment):

```bash
python -m backend.cli patents-download --tables g_patent_abstract pg_published_application_abstract   # ~3.2 GB
python -m backend.cli tech-build          # steps: cpc abstracts patents baseline contracts terms themes links
python -m backend.cli tech-build --steps contracts terms themes links   # after new contract announcements/enrichment
```

**What the page shows.** Per area: defense patent growth and share change (last 5 complete years vs the 5 before),
"defense intensity" (defense share ÷ share of all US patents, both on first CPC code), DoD-funded patents, tagged
contract awards and announced value (last 3 full years vs the 3 before), and a signal combining the two (rising on
both sides / invention ahead of spending / spending ahead of invention / cooling). Also: emerging phrases in
defense patents, in contracts and in both; area detail (CPC groups inside the area, top holders, latest DoD-funded
patents, contractors, latest awards); contractor patent focus vs contract focus (cosine alignment of the two
technology mixes); R&D contracts by stage.

**Themes (semantic layer).** Inside each area, the defense patent applications (defense CPC, DoD-funded or
US-government-owned) and the tagged contract announcements are fitted *together* with non-negative matrix
factorisation over TF-IDF-weighted 1-3 word terms (numpy only, fixed seed; `backend/tech/themes.py`). Each theme is
a set of co-occurring terms (its label is just its top terms), with patent growth, share of the area, awards and
announced value. Because both document types share one model, a theme is *patent-led* (a larger slice of the area's
patents than of its contracts: invention not yet bought), *contract-led* (the reverse) or both. Also per area: rising
phrases in its patents and in its contracts (`/api/tech/areas/{key}/terms`). Tables: `tech.themes`,
`tech.theme_year`, `tech.theme_examples`, `tech.area_term_year`. Bag-of-terms topics, not neural embeddings: they
group documents that share vocabulary, so a concept written two different ways can land in two themes.

**Contracts linked to patents by content.** Each technology award is compared with every patent in its area filed
since 2005 (TF-IDF cosine over the terms the area's contracts use; at least two shared terms, one specific; a grant
and its application count once; `backend/tech/links.py`, table `tech.award_patent_links`). Two lists per award: the
closest patents from anyone, and the closest among the awardee group's own patents. "Backed by own patents" =
similarity >= 0.35 (calibrated by reading a sample: 11 of 12 own-group links at >= 0.35 were about the award's
subject, 4 of 6 at 0.25-0.35). A link means "about the same thing in the same words", not that the patent is used
on the contract. API: `/api/tech/links`, `/api/tech/areas/{key}/links`, `/api/tech/awards/{id}/patents`.

**Trends over time.** `/api/tech/trends` gives yearly series per area: patents, share of defense patents,
DoD-funded patents, defense vs all-US share on first CPC (specialisation), contract awards, announced value, R&D
awards and awards backed by own patents, plus R&D awards by stage. The page shows them as small multiples (one panel
per area, optional 3-year smoothing and a shared scale) and, inside an area, each theme's share of the area over time.

**Limits.** Contract text is short and many platform buys name no technology, so contract tags are a floor.
Hypersonics has almost no dedicated CPC code and relies on phrases. CPC H04W (wireless networks) spans every
generation, not only 5G/6G. Announced values are often ceilings. Emerging phrases are signals to read, not
forecasts.

## 13. The question, national priorities and new entrants

The site answers one question: **given public patent databases, how have defense patent filings evolved, and which
innovations and influences are driving the market?** Pages, in order:

| Page | What it answers |
|---|---|
| **The answer** (`/`) | Six generated answers: volume (last 10 complete filing years, published applications), technologies, who files, DoD funding, national priorities, new entrants |
| **National priorities** (`/priorities`) | Each mission named by the 2025 National Security Strategy (undersea, space, AI and autonomy; air, long-range strike, C5ISR; Golden Dome missile defense, nuclear deterrence, border, cyber, biodefense; counter-drone/low-cost mass) and each of the 14 NSSTS (Aug 2026, Appendix A) critical technologies: patent growth and share change, DoD contract awards, and the share won by new entrants |
| **New entrants** (`/new-entrants`) | Neo-primes (Anduril, Saronic, Shield AI, Palantir, SpaceX, ...): DoD obligations by fiscal year via contracts and Other Transactions, share of DoD and of OT dollars, prototype vs production OTs, growth vs the five largest primes, per-company agencies, OT agreements, announced awards by mission, patents |
| Evidence | Patent explorer, technology detail (themes, contract-patent links), contracts, awards, contractors, OTs |

**Lens.** `config/tech_areas.yaml` (version 2026.2): `areas` = NSSTS critical and emerging technologies, `missions`
= NSS missions; both applied to patents (CPC + title/abstract) and contracts (cleaned announcement + USAspending).
Rebuild: `python -m backend.cli tech-build`.

**New entrants.** Cohort and UEIs in `config/neo_primes.yaml`. Data:
```bash
python -m backend.cli neo-fetch                              # USAspending: DoD contract obligations per FY (cohort by UEI, 5 primes by name, all DoD) + award lists
python -m backend.cli fpds-ot --since 2015-10-01             # FPDS Other Transactions (not in USAspending), FY2016 onward
```
Obligations are money committed per fiscal year (not ceilings, not revenue). The latest fiscal year is provisional
(DoD's 90-day FPDS publication delay). The five-prime benchmark uses recipient-name search and excludes their OTs.

## 14. Industrial-base investigation: who invents, who develops, who delivers

**Question.** Who invents defense technology, who gets paid to build it, and is the relationship
between those two groups changing (2016-2026)? Code: `backend/industrial_base/`; page: the
Research tab; API: `GET /api/research/report`, `GET /api/research/relationships`.

| Stage | Measure | Source |
|---|---|---|
| A. Inventors | distinct inventions: a published application and its grant count once (`application_id`); filing year, mature years only; first-listed owner as printed | `patents.*`, `tech.patent_areas` |
| B. Developers | DoD R&D contract obligations (PSC "Research and Development"); prototype Other Transactions | USAspending (`ib-procurement`), FPDS OT harvest |
| C. Producers | DoD product obligations (PSC "Product", the production proxy); production OTs | same |
| Gap | per technology area, defense-core inventions vs obligations on announced contracts in the same area (shared lens), deduplicated per contract | `tech.award_areas`, `contract_enrichments.total_obligation` |
| Transfer | evidence-typed relationships (`research.relationships`) | patents, FPDS/USAspending awards and subawards, PatentsView citations, `config/corporate_events.yaml` |

**Cohorts** (`config/company_cohorts.yaml`, auditable): traditional primes (name patterns),
neo-primes and scaled entrants (`config/neo_primes.yaml`; a working sample, not a census of
startups), universities and labs, US government, other. **Historical ownership:** firms acquired
in the window keep their own identity before the acquisition date (`config/corporate_events.yaml`,
each event sourced to a press release or SEC filing). `view="original"` never moves a patent to a
later acquirer; `view="owner"` applies acquisitions from their effective date.

**Concentration.** HHI (0-10,000) and top-5/10/20 shares. Patent concentration is reported for all
owners and for companies only. Procurement HHI uses the top 1,000 recipients per year and scope; the
DoD total for each scope is the denominator.

**Evidence levels.** `confirmed` (authoritative record of that exact relationship),
`supported_candidate` (e.g. an acquisition is confirmed but the specific patent's reassignment is
not), `exploratory` (company-level citation signal), `unresolved` (e.g. consortium-manager OTs whose
performing company is not in FPDS), `rejected`. Statistics described as confirmed transfers count
only fully confirmed paths. A citation is a reference in the patent literature, not evidence of
licensing or use.

**Research output: neo-primes vs traditional primes** (`backend/industrial_base/portfolio.py`; Research tab,
section B; `portfolio` in the report; `storage/research/portfolio_companies.csv`). For every covered company
(traditional primes in `config/company_cohorts.yaml`, neo-primes and scaled entrants in `config/neo_primes.yaml`), it
counts **all** US patent filings, granted or only applied for, not just defense-relevant ones. A filing counts if the
company is any assignee, and the original-owner view applies. Unit: a distinct invention (one application). Each
company gets: filings by year, early vs late growth, filings per active year (fairer to young firms), grant rate on
filing years that are mostly examined, defense-core and DoD-funded shares, CPC and critical-technology breadth,
citations from other organizations per defense-relevant grant, and inventions per $1B of DoD obligations (contracts
+ OTs). Cohorts are compared on pooled totals and on per-company medians. The assignee names matched to each company
are listed so false matches can be caught. Caveats: applications often name no owner until grant; primes' totals
include commercial businesses; trade secrets and classified work leave no patent record.

```powershell
python -m backend.cli ib-portfolio              # just this analysis -> storage/research/portfolio_companies.csv
```

**Pilot market: directed energy.** Chosen over optical communications because the data has all
three stages: 623 defense-relevant inventions, about 30 announced directed-energy contracts and
36 OTs (optical communications had only 8 announcements and 6 OTs). Validation changed the
definition: the shared `directed_energy` area also caught stun guns (F41H13/0012-0037) and
commercial lidar/data-centre lasers (H01S3), so the pilot uses F41H13/0043-0093, lasers H01S3 only
when DoD-funded or DoD-owned, and HEL/HPM terms in titles or abstracts.

```powershell
python -m backend.cli ib-procurement            # DoD obligations by recipient (USAspending; slow, retries)
python -m backend.cli ib-citations-load         # PatentsView citations of defense-relevant grants
python -m backend.cli ib-pilot --market directed_energy   # awards, edges, subawards, citation edges
```

**Limitations.**
- **US only:** patents are USPTO. Families are application-level, because PatentsView has no family
  ID, so continuations count separately.
- **Owner coverage:** owners are unknown for 25-35% of recent inventions (applications often name
  none). Recent-year concentration should be read with that in mind.
- **Contract-size bias:** the gap analysis's procurement side covers contracts announced at $7.5M+
  and matched on USAspending, which favours large firms.
- **Production proxy:** "product" obligations include commodities, fuel and medical supplies.
  FY2020-22 include COVID-19 vaccine purchases, so shares are also reported excluding them
  (`cohort_share_ex_pandemic`).
- **Consortium OTs:** the manager is named, but the performing company is not visible.
- **Subawards:** they are self-reported (FSRS) and incomplete. Absence of a subaward is not absence
  of a relationship.
- **Missing relationship sources:** licensing and private agreements are not in public records,
  and USPTO assignment (reassignment) records are not yet loaded.
- **Associations, not causes:** relationships between patents and later awards are associations.

## 15. Intelligence navigation platform: entity graph, explorer and evidence

The interface treats the data as one connected graph: every insight is an entry point, every
entity has a page, every relationship can be followed in both directions, and every number
shows its method.

### The graph (`backend/ontology/build.py`)

```powershell
python -m backend.cli ontology-build                        # storage/ontology/ontology.json
python -m backend.cli ontology-build --snapshot <export dir> # adds buyers, neo-prime customers and OTs
python scripts/export_static.py --only ontology             # same, written into the static export
```

The builder adds no new analysis. It re-expresses committed outputs as entities and relations:
- the industrial-base report (`storage/research/report.json`, or `fixed/research_report.json` from a snapshot);
- technology specifics (`storage/tech/specifics.json`);
- `config/` (areas, missions, agencies, cohorts, neo-primes, corporate events);
- optionally a static snapshot.

It is served at `GET /api/ontology`, written to `data/fixed/ontology.json` by the static export,
and bundled into the frontend as a fallback. Tests are in `tests/test_ontology.py`.

| Entity type | Id | Source |
|---|---|---|
| Organization | `org:<slug>` | `classify()` company groups; aliases and the rule that matched are kept |
| Technology | `tech:area.<key>`, `tech:<key>` | `config/tech_areas.yaml`, `config/tech_specifics.yaml` |
| Patent | `patent:<doc id>` | Evidence patents (specifics: defense-core applications matching a technology rule) and pilot records |
| Contract | `contract:<id>` | Evidence awards (announcements, USAspending) |
| OT agreement | `ota:<piid>` | Pilot OTs (FPDS) and snapshot neo-prime OTs |
| Agency / military branch | `agency:<abbr>`, `branch:<abbr>` | `config/agencies.yaml` |
| Strategic priority | `priority:<mission>` | NSS 2025 / NSSTS missions in `config/tech_areas.yaml` |

Every relation carries an **evidence level** and a **basis** (the rule or record that produced it):

| Level | Meaning | Examples |
|---|---|---|
| Confirmed | An authoritative record of this exact relationship | award recipient, USPTO owner, FSRS subaward, acquisition in `corporate_events.yaml` |
| Inferred | Produced by a published rule | technology keyword tagging, priority text match, share of an area's inventions |
| Potential | A signal only | patent cited by an awardee's patent |
| Not observable | No public record was found | directed-energy inventors with no award, OT, acquisition or subaward |
| Definitional | A configuration mapping | technology → area, branch → department |

Aggregated relations (for example "organizations behind these records") inherit the **weakest**
level on their path. Derived peers ("shares two or more technologies") are labelled as derived,
not as relationships.

**Findings** are objects too. Each has a value, period, denominator, method, sources and caveats,
plus a page with its drill-down:
- inventor concentration (the 15%);
- prime contract share (the 48%);
- prototype entrants (the 10%);
- unlinked directed-energy inventors (the 43, filterable by evidence class);
- decentralization by technology;
- the innovation–procurement gap;
- citation validation;
- patents → contracts.

Every statistic on `/research` links to its finding, and the "Statements" section lists each
fact, association and interpretation with its evidence link.

### Explorer (`/explore`)

**Left panel, filters:**
- entity type, search within, technology area or technology, time period;
- organization classification, military branch or agency, procurement mechanism;
- evidence quality, strategic priority;
- record mix (patents and procurement / patents only / procurement only, new entrant, minimum areas);
- gap pattern.

Filters that do not apply to the chosen type are greyed out. Eight preset questions cover the
relationship-discovery questions, for example "Which hold IP but show no observable procurement
here?" and "Which newer entrants receive prototype funding?".

**Centre panel:**
- research findings relevant to the filters;
- sortable results and a classification mix;
- comparison of up to four entities.

**Right panel:** a contextual preview with key figures, relations and their evidence, and a link to
the full profile.

All of it, including the selection and comparison, is in the URL. The Explore tab returns to the
last investigation.

### Remaining limitations

- **The graph is a sample, not the universe.** It holds the records behind the research views:
  evidence awards and patents for each technology, the directed-energy pilot, and named leaders.
  Totals and shares (the 48%, HHI, top-N) come from the full report and are labelled as such.
  Record counts on entity pages are counts **in this graph**.
- **Patent records are a defense-core sample; portfolios are the totals.** An organization's patent
  records are its defense-core applications that match a technology rule, so a company can hold
  hundreds of patents and have none there. Every organization also carries its whole portfolio
  (all US filings since 2010, any class, any owner position) from `storage/ontology/org_patents.json`,
  built offline from the PatentsView files with the graph's own organization rule:
  `python -m backend.patents.org_portfolios` (needs `patents-download` of the assignee, application,
  patent, CPC-at-issue and government-interest tables; no database), then `ontology-build`.
  Owners are assignees **and organization applicants** (post-2012 applications often name the
  company only as applicant). A graph name claims an owner name it prefixes only when the extra
  words are legal forms, IP/research arms or places ("Microsoft Technology Licensing"), never
  another business line ("Aardvark Medical").
  Technology tables show patents as *defense-core / all*, where *all* counts the organization's
  filings whose title matches the technology rule (a floor: titles only).
- **Organizations are merged before counting.** When several printed names resolve to one
  organization in a technology (spellings of the Navy, Goodrich under RTX), their counts are
  summed into one relation (`merged_names` lists them).
- **Named top-10 lists need a re-run.** `concentration()` and `_leaders()` now emit named leaders,
  but the committed `report.json` predates them. Run `ib-report`, then `ontology-build`. Until
  then the finding pages state that the names are not in this build.
- **Snapshot enrichment is optional.** Buyer agencies of awards, neo-prime obligations by
  customer, and neo-prime OT lists appear only when the graph is built with `--snapshot` (the
  static export does this). Without it the agency pages say so, rather than showing zero.
- **Absence is not evidence.** "No observable link" means that no prime award, OT, acquisition or
  FSRS subaward was found in the sources examined. Licensing, unreported subcontracts,
  consortium-mediated OTs (the consortium manager is named, the performer is not), classified
  work and USPTO reassignments are not visible.
- **Time windows differ by source.** Patents are by filing year, with an 18-month publication delay
  (recent years are marked incomplete). Obligations are by fiscal year. Announcements are by
  date. Each figure states its own window, and windows are never mixed in one ratio.
- **Entity resolution is rule-based.** Subsidiaries are grouped through `classify()` and
  `corporate_events.yaml`, effective by date. Unmatched spellings remain separate organizations
  (normalized-name match). The Evidence tab of each organization shows its aliases and the
  matching rule.
- **Technology and priority tags are inferred** from keyword and CPC rules, so they can over-match
  or under-match. Announced contract values are often ceilings, not spending.
- **Patents → contracts is an association,** not a cause, and citation links are never promoted to
  confirmed.
- **The graph is loaded whole** (about 1.9 MB, about 235 KB gzipped) and searched in the browser.
  This is fine at this size. A graph built from the full database would need server-side search and paging.
