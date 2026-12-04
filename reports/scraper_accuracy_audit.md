# DoD Contract Scraper Accuracy Audit

**Audit date:** 2026-11-19

**Database state audited:** production `defense_procurement`, parser 1.2.2. A full backup taken at 16:43
(`storage/backups/defense_procurement_pre_audit_fixes_20261119_164302.dump`) has been restored as the
read-only database `audit_snapshot`. Figures below come from that state unless marked otherwise.

**Scope:** daily DoD contract announcements, November 2015 – September 2026.

**Supporting files:** everything referenced here is in `reports/audit/` and `sql/audit_integrity.sql`, and
can be regenerated with the commands in §9.

> **Concurrency note.** A second process (another session) was working on the same database during
> the audit. It fetched 170 backfilled announcements, ran USAspending enrichment, and started a full
> re-segmentation and re-extraction at 16:38–16:51. Live counts therefore moved during the audit; for
> example, entities with counted awards went from 13,843 to 13,341. To stay reproducible, this audit
> measures the backed-up state, and **does not run a second re-processing in parallel**. The code fixes
> in §6 have been applied and tested. Their effect on the full dataset requires one clean re-processing
> run after the other process finishes (§9).

---

## 1. Executive summary

**Verdict: suitable for research with stated caveats; not yet suitable for publication as a complete,
financially exact record.** Extraction quality is high. The two material problems found are both
fixed in code, but the fixes haven't yet been re-run over the data:

- a **financial rule that excluded about $139B of genuine awards** while missing about $21B of real
  duplicates;
- a **four-month coverage gap in late 2025**.

### Confirmed findings

| # | Finding | Severity | Status |
|---|---|---|---|
| F1 | The restated-ceiling rule linked **510 of 664** records without sufficient evidence. Same value plus same office was treated as proof of a repeat. Single-vendor maximum contracts, such as DLA vendors' own contracts, were excluded from totals. Net effect: **the $4.90T total is understated by about $119B**. | High | Fixed in code; dry run: $4.896T → **$5.015T** |
| F2 | **116 identical re-announcements** (same contract number and value, published again as a new award) were still counted twice: $16.2B. The two-year window missed cases such as AFCAP V ($6.4B, Apr 2020 and Apr 2024). | High | Fixed (rule 1 in §6) |
| F3 | **Sep 12 – Dec 7, 2025: no announcements in the database** (about 62 business days, about 750 award records). The archive's listing snapshots don't cover the period; the cause is archive coverage or address variants, not the parser. | High | Open; needs `capture-counts` diagnosis (§8) |
| F4 | The 2026 figure of "58 announcement dates" **was a discovery failure, confirmed**. After backfill, 187 announcements are known for 188 business days to Sep 30, 2026; 129 were awaiting extraction during the audit. | High | Resolved by backfill; needs extraction |
| F5 | **74 source entries (0.21%) missing.** 31 are in four 2016–2017 pages that separate entries with `<br>`/`<div>`; the rest use about 20 unrecognized phrasings ("is receiving", "will receive", "issued a contract modification", "will exercise", source typos such as "was a awarded" and "been a warded"). | Medium | Fixed; regression tests on real pages |
| F6 | **About 60 merged records**: two awards in one record, so the second award's contractor and value were lost. The main cause: a new award beginning with "The …" ("The Boeing Co.", "The Solution Foundry LLC") was never split off. | Medium | Fixed; regression test |
| F7 | **2 archived copies were empty page frames** (Feb 6, 2023 and Nov 23, 2018) but were stored as successful downloads. | Medium | Fixed (content check and retry); 2 articles queued for re-fetch |
| F8 | Contractor count **13,843 = normalized entities with counted awards**, not distinct organizations. Up to about 1,068 (≈8%) are division or variant names; divisions are separate by design. | Low | Documented; corporate-group view available |
| F9 | 135 withheld records: data-quality checks correctly kept untraceable values out of the totals (§7). | Info | Working as designed; 4 more phrasings fixed |

### Verified correct

- **Headline arithmetic.** Every headline figure recomputes exactly from SQL ($4,896,212,653,646; 669;
  $300,927,716,854; 135; 35,959; 36,094).
- **Totals exclude what they should.** Corrections contribute $0, non-USD awards are excluded, and
  obligated, cumulative and with-options values are never summed into announced value.
- **Clean database structure.** No duplicate articles (by ID, URL or content), no broken references,
  and no published record with an open error.

### Outstanding uncertainties

- **No independent inventory against the official site.** The official site refuses automated access,
  and this audit's own requests to the Internet Archive were blocked by the command sandbox. The
  inventory tool is built (`audit-inventory`) but must be run from your terminal.
- **253 "similar description" restatement links** were reduced to 119 by the corrected rule. Those
  remaining should be spot-checked.
- **The 98 merge-candidate records** were judged from a sample of 11, so the count of about 60 true
  merges is an estimate.

---

## 2. Announcement coverage

### How discovery works (Phase 1)

- **Source.** `war.gov/News/Contracts/?Page=N`, pages 1–250. Because war.gov blocks automated access,
  every page comes from Internet Archive copies of the same URLs (original bytes, `id_` modifier).
- **Discovery.** The scraper reads the listing widgets' `article-url` attributes. It doesn't depend on
  sequential article IDs. The audit found **3 ID inversions** (for example, ID 3902891 = Sep 11, 2024
  but ID 3843433 = Sep 12, 2024), which confirms IDs aren't sequential.
- **Pagination failure mode.** Each page number's archive copy comes from a different date, while the
  site's pagination shifts every business day. Stitching copies together skipped whole months (F3, F4).
- **Backfill.** Fills gaps from roughly weekly archived copies of the main listing page, with
  fast exact-URL index lookups.
- **Dates.** The announcement date comes from the title ("Contracts for Sept. 26, 2014"), checked
  against the URL slug. **No date mismatches** were found among announcements whose listing carries
  publication metadata (`publish-date-jss`).
- **Duplicates.** One date has two articles titled "Contracts for Sept. 28, 2026" (4613098,
  4614322); both were awaiting extraction, to be compared once extracted.

### Annual coverage

"Known" means discovered by the scraper plus backfill. An independent inventory is still to be run (§8).

| Year | Known announcements | Scraped and extracted | Missing | Coverage | Business days | Notes |
|---|---:|---:|---:|---:|---:|---|
| 2015 (from Nov 25) | 24 | 24 | 0 | 100% | 25 | |
| 2016 | 248 | 248 | 0 | 100% | 251 | |
| 2017 | 244 | 243 | 1 | 99.6% | 250 | Mar 10, 2017: `<br>` format, 0 entries (fixed) |
| 2018 | 243 | 242 | 1 | 99.6% | 251 | Nov 23, 2018: empty archived copy |
| 2019 | 246 | 246 | 0 | 100% | 251 | |
| 2020 | 248 | 248 | 0 | 100% | 252 | |
| 2021 | 249 | 249 | 0 | 100% | 250 | |
| 2022 | 248 | 248 | 0 | 100% | 250 | |
| 2023 | 247 | 246 | 1 | 99.6% | 249 | Feb 6, 2023: empty archived copy |
| 2024 | 249 | 249 | 0 | 100% | 251 | |
| **2025** | **188** | 172 | 16 | 91.5% of known | 250 | **About 62 business days with no known announcement (Sep 12 – Dec 7)** |
| **2026** (to Sep 30) | **187** | 58 | 129 | 31% of known | 188 | 129 fetched, awaiting extraction during the audit |

- **Monthly table:** `reports/audit/coverage_by_month.csv`.
- **Every unscraped announcement with its official URL:** `reports/audit/missing_announcements.csv`.
- **Every business day with no known announcement:** `reports/audit/business_days_without_announcement.csv`
  (98 days in the full range, mostly late 2025).
- **Weekdays without an announcement aren't assumed to be missing data.** 2016–2024 show 1–8 such days a
  year, which may be genuine non-publication days.

---

## 3. Extraction accuracy (Phase 3)

### Method: independent of the parser

`backend/audit/independent.py` re-reads the stored original HTML with plain BeautifulSoup text extraction
and **shares no code with the production parser**. Each entry is anchored on the sentence that closes
virtually every DoD contract entry: "…, is the contracting activity" or "The contracting activity is …".

Each anchor is assigned one-to-one, most specific first, to the database record that contains it:
- **unassigned anchor** = missing entry;
- **record containing two or more anchors** = merge candidate;
- **record containing no anchor** = possible fragment.

Fields are checked against the source text (contractor verbatim, amount phrase, agency heading
recomputed from the source). A manual reading of 51 records adds what an automated check can't judge.

### Full reconciliation: all 2,477 stored announcements

| Measure | Value |
|---|---:|
| Source entries (independent count) | 35,102 |
| Database records | 36,094 (includes 608 corrections and 317 "awardee added" notices, which often have no anchor) |
| Entries found in exactly one record | 35,028 |
| **Entry recall (structural)** | **99.79%** |
| Missing entries | 74 (`reports/audit/missing_entries.csv`, with anchor text and source URL) |
| Records with two or more anchors | 98 (sample: 6 of 11 true merges, 2 source repetitions, 3 unclear) → **about 60 true merges** |
| **Recall adjusted for merges** | **about 99.6%** |
| Records without an anchor | 1,121 (608 corrections; sample of 15 others: 14 valid, 1 junk fragment) |
| **Estimated record precision** | **about 99.7%** (false or junk records ≈ 0.1%, merged ≈ 0.2%) |

### Complete months and stratified sample

Seed 20261119; `reports/audit/sample_validation.csv`.

| Stratum | Announcements | Source entries | Recall | Contractor errors | Amount errors | Agency errors |
|---|---:|---:|---:|---:|---:|---:|
| **All of March 2016** | 23 | 338 | 99.7% | 0 | 0 | 0 / 347 |
| **All of August 2025** | 21 | 284 | 100% | 0 | 0 | 0 / 296 |
| 2 random dates per month, 2015–2026 | 250 | 3,474 | 99.94% | 11 | 0 | 7 / 3,586 |
| Most contracts per day | 8 | 870 | 100% | 0 | 0 | 1 |
| Fewest contracts per day | 8 | 8 | 100% | 1 | 0 | 0 |
| Multiple contractors | 10 | 109 | 100% | 3 | 0 | 0 |
| Modifications and options | 10 | 118 | 100% | 1 | 0 | 0 |
| Corrections | 10 | 176 | 99.4% | 1 | 0 | 0 |
| Multiple dollar amounts | 10 | 128 | 100% | 0 | 0 | 0 |
| Older format (2015–17) | 10 | 101 | 100% | 0 | 0 | 1 |
| Newer format (2025–26) | 10 | 171 | 100% | 2 | 0 | 0 |

"Contractor errors" means the name isn't verbatim in the source. Validation flags these, and most are
among the withheld records.

### Manual reading: 25 random records against source text

| Field | Correct |
|---|---|
| Contractor, amount, action type, agency, contract type | 25 / 25 |
| Value-type label | 23 / 25 |
| Description | 19 / 25 |

- **Value-type errors:** "estimated at $153.6M for the base year" (Coast Produce, Feb 4, 2019) and "maximum
  amount of $30,000,000" (Bamforth, Sep 27, 2019) were both labelled single award.
- **Description errors:** 5 were left empty because the phrasing wasn't recognized ("contract **to
  design**…", "to acquire…"), and 1 picked up the next sentence.

### Representative discrepancies

All are in the CSVs, with source URL and original text.

- **Mar 10, 2017** ([source](https://www.war.gov/News/Contracts/Contract/Article/1110160/contracts-for-mar-10-2017/)):
  0 of 12 entries extracted, because entries are separated by `<br>` inside `<div>`.
- **May 30, 2023**, article 3410580: "PRIDE Industries … (W911RX-23-D-0001). **The Solution Foundry LLC**,*
  Woodstock, Georgia, was awarded a $73,000,000…" became one record; the second award's $73M and its
  contractor were lost.
- **Apr 21, 2016**, article 740066: "Sodexo Management Inc. … **is receiving** $17,228,710 for modification
  P00058" was missing.
- **Sep 19, 2024**, article 3911782: the junk record "BBGS SP." (a foreign company name's suffix
  "SP. z o.o.") was split off as its own record.

---

## 4. Financial reconciliation (Phase 4)

| Metric | Original reported value | Independently recomputed | Verified / uncertain |
|---|---:|---:|---|
| Published records | 35,959 | 35,959 | **Verified** (SQL). Value is overstated by restatement errors (F1/F2) and understated by missing and merged entries (F5/F6). |
| Total records | 36,094 | 36,094 | **Verified** |
| Distinct contractors | 13,843 | 13,843 entities; 17,678 raw names; 13,575 corporate groups | **Verified as defined** ("entities with counted awards"). Distinct organizations are lower and uncertain (up to ≈8% variants). |
| Announced value | $4.90T | $4,896,212,653,646 (as defined); **≈ $5.015T under the evidence-based rule** (dry run) | **Arithmetic verified; figure not accepted.** About $119B understated by F1/F2. |
| Restated ceilings | 669 | 664 published (5 unpublished); **319 supported by evidence** | **Not verified.** 510 links lacked evidence. |
| Double-counting adjustment | $300.9B | $300,927,716,854 as computed; **$179.8B supported by evidence** | **Not verified** |
| Withheld records | 135 | 135 | **Verified**: all have a genuine traceability error (§7) |

### What the $4.90T consists of

Breakdown by value type, so the measures aren't mixed:

| Value type | Records | Counted USD |
|---|---:|---:|
| Single award (announced face value) | 16,006 | $2,135.5B |
| Shared multi-award ceiling (counted once per action) | 2,154 | $1,104.3B |
| Incremental modification value | 7,607 | $720.2B |
| Maximum or not-to-exceed (single vendor) | 4,136 | $578.4B |
| Option exercise | 2,628 | $152.4B |
| Order | 1,933 | $76.5B |
| Sum of published company-specific amounts | 133 | $58.6B |
| Estimated, with options, per-contractor | 485 | $70.4B |
| No amount stated (null) | 296 | — |

**Never summed into announced value:** obligated at award, cumulative face value, total if all options
are exercised, corrected or restated values, and non-USD amounts (12 records).

### The 12 financial risk checks

| # | Risk | Finding |
|---:|---|---|
| 1 | Scale notation | One "$49,000,000 million" source typo, already corrected through the audited manual-correction path. Now flagged automatically. |
| 2 | Ceiling vs obligated | Stored in separate fields and never summed. 174 records with obligated greater than announced come from inconsistencies in the source (e.g. "$11,296,807" vs "$11,296,897"). |
| 3 | Same ceiling counted repeatedly | **F1/F2.** |
| 4 | Option exercises repeating earlier values | 66 option→option pairs with equal value. **Each is a separate year's real option**; the old rule wrongly excluded 36 of them, and the new rule keeps numbered options counted. |
| 5 | IDIQ / multiple-award ceilings | Each action counted once. On-ramp re-announcements of shared ceilings are now linked only with description evidence. |
| 6 | Shared ceiling attributed to every awardee | Not the case: direct value counts sole-awardee actions only, and allocations are never invented. 8 withheld records flagged where a collective value equalled one company's amount. |
| 7 | Modification increase vs cumulative | 214 records where announced equals cumulative; in the sample, the source itself states it (new contract with no options, or first modification). 42 modifications ($6.45B) remain **uncertain**. |
| 8 | Negative obligations | No negative amounts are extracted. 20 records mention decreases; these are kept, and no negative values are inferred. |
| 9 | Corrections counted as awards | Verified $0 counted. |
| 10 | Superseded announcements | 354 corrections are linked to their originals. The originals stay counted unless a reviewer marks them superseded (0 currently); this policy is documented. |
| 11 | Duplicates across announcements | 456 contract-number-and-value groups. new award → new award duplicates: $16.2B (F2). new award → modification and modification → modification repeats are mostly numbered increments, so additional value. |
| 12 | Several values in one paragraph | Every amount is typed separately in `award_amounts`; the announced value is the first amount in the award clause, never the largest. 101 records are flagged as ambiguous. |

### The 669 restated ceilings in detail

Evidence class for each link:

| Evidence | Records | Value | Verdict |
|---|---:|---:|---|
| Shares a contract number with the original | 39 | $28.0B | Correct |
| Same office and value, similar description | 253 | $173.8B | **Mostly wrong**: 334 single-vendor maximums are separate contracts (e.g. "facilities MRO supplies" vendors) |
| Same office and value, different description | 314 | $91.8B | **Wrong** (e.g. "dental supplies" linked to "optical lenses", both $15M) |
| Numbered modification or option | 63 | $7.3B | **Wrong**: these are additional value |

Every link is listed with both descriptions in `reports/audit/restatement_audit.csv`.

**The corrected rule** (`restatement_links()` in `backend/validation/validate.py`) links a record only when:
1. it carries a contract number already announced with the same value and currency, and it isn't a
   numbered modification or option, regardless of time gap; or
2. both records are **shared** multi-award ceilings from the same issuing office, with the same value,
   within two years, with similar descriptions.

**Dry-run effect:** 154 links kept, 510 removed ($139.4B returned to totals), 165 added ($20.7B removed
from totals). Raw published values are always preserved (`announced_value`); only `counted_value` changes.

---

## 5. Root causes

| Finding | Location | Cause |
|---|---|---|
| F1, F2 | `link_restated_ceilings()`, `backend/validation/validate.py` | Same value plus same DoDAAC treated as sufficient evidence; included single-vendor `maximum`; 2-year window applied even to identical contract numbers |
| F3, F4 | Discovery design (`backend/crawler/discovery.py`) plus archive snapshots | Stitching listing pages captured on different dates while pagination shifts |
| F5 (format) | `_iter_blocks()`, `backend/parsers/article.py` | Only `<p>`/`<h*>`/`<li>`/`<td>` were read; `<div>` text and `<br>` breaks ignored |
| F5 (phrasing) | `AWARD_VERB_RE`, `backend/parsers/segment.py` | Award verbs missing: "is/are (each) receiving", "will receive", "issued a contract modification", "will exercise", "is competitively awarded", "have collectively/both been awarded", "have been added to", and source typos "was a awarded", "been a warded", ", been awarded" |
| F6 | `split_independent_awards()`, `backend/parsers/extract.py` | Any sentence starting with "The" was excluded from opening a new award |
| F7 | `fetch()`, `backend/crawler/fetch.py` | HTTP 200 accepted without checking that the body contained announcement text |
| Withheld 135 | Extraction and validation | Unrecognized verb → wrong span taken as company (60); two companies with no separator in the source (34); other phrasing issues |

---

## 6. Corrections and tests

### Code changes (all with regression tests)

1. **Evidence-based restatements.** `restatement_links()` (rules above). Review items from the old rule
   are **dismissed with a note, never deleted**.
2. **Block reader.** `_iter_blocks()` walks the document and breaks at block elements and at `<br>`;
   the old reader is kept as a fallback.
3. **13 new award phrasings** in `AWARD_VERB_RE`, each taken from a real missed entry.
4. **"The <Company> …" opens a new award** unless "The" is followed by a generic noun (contract,
   modification, award, …).
5. **Incomplete-capture detection.** `has_announcement_content()`: an empty archived copy triggers a
   retry with the copy nearest the publication date. Otherwise the article is marked `incomplete` and
   logged as `incomplete_capture` in `crawl_errors`.
6. **Audit tooling.** `backend/audit/`: independent enumerator and reconciliation, stratified sampling,
   inventory and coverage report. CLI commands `audit-inventory` and `audit-report`.
   Read-only SQL in `sql/audit_integrity.sql`; production integrity tests in
   `tests/test_integrity_production.py`.

### Tests

| Suite | Result |
|---|---|
| Full suite | **102 passed** (was 80 at the start of the audit) |
| New regression tests, `tests/test_audit_regressions.py` | Two real failing pages saved as fixtures (`tests/fixtures/real/article_1110160.html`, `article_1407632.html`); 9 phrasings; 5 restatement rules; the "The …" merge |
| `tests/test_wayback.py` | Empty-capture retry |
| Production integrity tests (`AUDIT_DB=1`), on the pre-fix snapshot | Fail exactly where expected: unsupported restatements, and published junk records with under 20 characters of source text |

### Database changes made

| Change | Reversibility |
|---|---|
| Full backup before any change | — |
| Two empty-capture articles set to `crawl_status = 'incomplete'` so a re-fetch retries them | Logged in `audit_log`; reversible |
| `PARSER_VERSION` bumped to 1.3.0, so cached extractions are recomputed on re-run | Code only |

No award records were deleted or altered by the audit.

### Proposed, not yet applied

**A clean re-processing run** after the concurrent process finishes (§9). Expected effects:
- about +74 entries recovered and about 60 merges split;
- 2,646 articles including the 170 backfilled;
- restatements recomputed under the new rule (about $5.0T plus the value of recovered and split
  entries);
- withheld records reduced.

This is reversible: re-processing rebuilds derived rows from stored HTML, raw sources are untouched,
and human corrections are re-applied by source hash.

---

## 7. Integrity checks and withheld records (Phase 7)

`sql/audit_integrity.sql` results on the audited state:

| Check | Result |
|---|---|
| Duplicate articles by ID, URL or body; same-date duplicates | 0 / 0 / 0 / 0. After backfill: one date with 2 articles titled Sept. 28, 2026, to check |
| Orphan actions, orphan company links, dangling or self restatements | 0 |
| Corrections with counted value | 0 |
| Published records with an open error | 0 |
| Published records with under 40 characters of source text | 5 (junk fragments such as "BBGS SP.") |
| Published records with no contractor / no agency | 24 / 23 |
| Dates out of range; values ≤ 0; values over $100B | 0 / 0 / 0 |
| API total vs direct SQL | Identical |

### The 135 withheld records

None were deleted or repaired.

| Cause | Records |
|---|---:|
| Amount or verb text captured as company name (unrecognized phrasing, e.g. "will exercise", "has been a warded") | 60 |
| Two companies with no separator in the source | 34 |
| Other name not verbatim | 19 |
| Collective value equals one company's allocation | 8 |
| Parenthetical or identifier left in the name | 7 |
| Sentence fragment as company name | 6 |
| Verb phrase in company name | 2 |

Several of the phrasings are fixed in code (§6); the rest need human review on the Review page.

### Action-type classification (Phase 5)

- `action_type` is a single column, so categories are **mutually exclusive by construction**.
- Keyword consistency: 1 new award whose first sentence mentions "modification"; 0 options without the
  word "option"; 0 modifications without "modif"/"definitiz".
- The categories match the source language. "awardee_added" (317 records) is a category the source
  actually uses (DLA "UPDATE: X has been added as an awardee…").

### Cross-validation with USAspending (Phase 6)

From the enrichment added by the concurrent session:
- 214 contracts looked up: 69 matched, 145 not found (IDV and order filing differences, reporting lags);
- recipient names agree for **53 of 55** matched contracts;
- 30 of 55 were signed within 7 days of the first announcement (24 more than 30 days apart, usually
  because the first announced action is a later modification);
- only 7 of 31 announced values are within 1% of "base and all options".

This confirms identifiers and recipients and **confirms that announced values and FPDS values are not
interchangeable**. The sample is too small for population-level claims.

---

## 8. Final coverage by year and remaining issues

**Best supported counts.** "Source entries" is the independent count from the stored source pages, so
it's verified for the announcements we hold. "Known announcements" isn't verified against an
independent inventory.

| Year | Known announcements | Business days | Source entries in stored pages (independent) | Extracted (matched) | Missing entries | Status |
|---|---:|---:|---:|---:|---:|---|
| 2015 (from Nov 25) | 24 | 25 | 314 | 313 | 1 | Verified complete for stored pages |
| 2016 | 248 | 251 | 3,411 | 3,400 | 11 | Verified (fix recovers most) |
| 2017 | 244 | 250 | 3,386 | 3,353 | 33 | Verified (fix recovers 31) |
| 2018 | 243 | 251 | 3,819 | 3,807 | 12 | 1 empty capture not counted |
| 2019 | 246 | 251 | 3,857 | 3,854 | 3 | Verified |
| 2020 | 248 | 252 | 3,857 | 3,853 | 4 | Verified |
| 2021 | 249 | 250 | 3,580 | 3,577 | 3 | Verified |
| 2022 | 248 | 250 | 3,283 | 3,282 | 1 | Verified |
| 2023 | 247 | 249 | 3,313 | 3,312 | 1 | 1 empty capture not counted |
| 2024 | 249 | 251 | 3,355 | 3,352 | 3 | Verified |
| **2025** | 188 | 250 | 2,084 (173 pages) | 2,083 | 1 | **Incomplete**: about 62 business days missing (≈750 entries, estimated) |
| **2026** | 187 | 188 | 843 (58 pages) | 842 | 1 | **Incomplete in the audited state**: 129 announcements awaiting extraction (≈1,800 entries, estimated) |

### Remaining issues

1. **Sep 12 – Dec 7, 2025 hole.** Run
   `python -m backend.cli capture-counts 2025-09-12 2025-12-07` to see whether the archive holds the
   listing under another address form. Federal-shutdown effects (Oct 1 – Nov 12, 2025) on DoD
   publishing are **unverified**.
2. **Independent inventory not yet run.** Run `python -m backend.cli audit-inventory` (archive access;
   resumable; roughly 30–60 minutes), then `audit-report`. This replaces "known announcements" with
   an independently sourced inventory and lists every announcement the scraper never saw.
3. **Two empty archived copies** (Feb 6, 2023; Nov 23, 2018) need re-fetching:
   `python -m backend.cli fetch --source wayback`.
4. **Clean re-processing** (§9) to apply F1, F2, F5, F6.
5. **Possible duplicate announcement** "Contracts for Sept. 28, 2026" (two articles).
6. **Remaining uncertain cases:** 119 shared-ceiling restatement links with description evidence only;
   42 modifications where announced equals cumulative; ≈1,068 contractor-name variants (manual merges
   via Review); 296 records with no amount in the source (null, never invented).
7. **Description field quality:** about 24% of a 25-record sample was empty or contaminated. The field
   is informational and not used in totals, but category assignment depends on it.

---

## 9. How to reproduce and finish

From `c:\Users\jackm\defense_spending`, **after the concurrent process has finished**:

```powershell
# finish data collection (needs archive access)
.venv\Scripts\python -m backend.cli fetch --source wayback               # incl. the 2 empty captures
.venv\Scripts\python -m backend.cli capture-counts 2025-09-12 2025-12-07
.venv\Scripts\python -m backend.cli audit-inventory                       # independent inventory -> reports/audit/inventory.csv

# clean re-processing with the audited parser (offline, ~60 min)
.venv\Scripts\python -m backend.cli segment --all --force
.venv\Scripts\python -m backend.cli extract --all --force
.venv\Scripts\python -m backend.cli normalize --all --force
.venv\Scripts\python -m backend.cli validate
.venv\Scripts\python -m backend.cli publish

# re-audit
.venv\Scripts\python -m backend.cli audit-report
psql -h localhost -p 5433 -U dpi -d defense_procurement -f sql/audit_integrity.sql
$env:AUDIT_DB=1; .venv\Scripts\python -m pytest tests/test_integrity_production.py -q
.venv\Scripts\python -m pytest -q
```

**Acceptance status:**

| Criterion | Status |
|---|---|
| Inventory reconciled | Partial: database vs business days; independent inventory pending |
| Extraction quality measured independently | **Met** |
| Totals reproducible | **Met** |
| Ceiling treatment evidence-based | **Met in code**, pending re-run |
| Contractor definitions documented | **Met** |
| Every missing day and record reported | **Met** for known announcements (CSV files); pending for the independent inventory |
| Corrections covered by tests | **Met** |
| No undocumented alteration | **Met** |
