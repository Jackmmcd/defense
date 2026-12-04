-- =============================================================================
-- Read-only integrity and financial reconciliation checks (scraper accuracy audit)
-- Run:  psql -h localhost -p 5433 -U dpi -d defense_procurement -f sql/audit_integrity.sql
-- Every query is a SELECT; nothing is modified.
-- =============================================================================
\pset footer off

\echo '== A1. Headline figures recomputed directly'
SELECT count(*)                                                        AS total_records,
       count(*) FILTER (WHERE published_at IS NOT NULL)                AS published_records,
       count(*) FILTER (WHERE published_at IS NULL)                    AS withheld_records,
       count(*) FILTER (WHERE action_type = 'correction')              AS corrections,
       count(*) FILTER (WHERE restates_award_action_id IS NOT NULL)    AS restated_ceilings,
       sum(announced_value) FILTER (WHERE restates_award_action_id IS NOT NULL) AS restated_value_excluded,
       sum(counted_value) FILTER (WHERE published_at IS NOT NULL AND action_type <> 'correction'
                                   AND review_status <> 'superseded') AS counted_total_usd,
       sum(announced_value) FILTER (WHERE published_at IS NOT NULL AND action_type <> 'correction')
                                                                       AS raw_announced_total_all_currencies
FROM award_actions;

\echo '== A2. Contractor counts under different definitions'
SELECT (SELECT count(DISTINCT published_name) FROM award_companies)                     AS raw_published_names,
       (SELECT count(*) FROM companies)                                                 AS company_entities_all,
       (SELECT count(DISTINCT ac.company_id) FROM award_companies ac
          JOIN award_actions a ON a.id = ac.award_action_id
         WHERE a.published_at IS NOT NULL AND a.action_type <> 'correction' AND a.currency = 'USD'
           AND a.review_status <> 'superseded')                                         AS entities_with_counted_awards,
       (SELECT count(DISTINCT coalesce(c.parent_company_id, c.id)) FROM award_companies ac
          JOIN companies c ON c.id = ac.company_id
          JOIN award_actions a ON a.id = ac.award_action_id
         WHERE a.published_at IS NOT NULL AND a.action_type <> 'correction' AND a.currency = 'USD'
           AND a.review_status <> 'superseded')                                         AS corporate_groups_with_counted_awards,
       (SELECT count(*) FROM companies c WHERE NOT EXISTS
          (SELECT 1 FROM award_companies ac WHERE ac.company_id = c.id))                AS entities_without_any_award;

\echo '== A3. Value by value_type (what the total is made of)'
SELECT value_type, count(*) AS n, sum(counted_value) AS counted_usd,
       count(*) FILTER (WHERE restates_award_action_id IS NOT NULL) AS restated
FROM award_actions WHERE published_at IS NOT NULL AND action_type <> 'correction'
GROUP BY 1 ORDER BY 3 DESC NULLS LAST;

\echo '== B1. Duplicate source articles (same external id / same canonical URL / same body)'
SELECT 'external_id' AS kind, count(*) FROM (SELECT external_article_id FROM articles WHERE external_article_id IS NOT NULL
  GROUP BY 1 HAVING count(*) > 1) x
UNION ALL SELECT 'canonical_url', count(*) FROM (SELECT canonical_url FROM articles GROUP BY 1 HAVING count(*) > 1) x
UNION ALL SELECT 'body_hash', count(*) FROM (SELECT body_hash FROM articles WHERE body_hash IS NOT NULL
  GROUP BY 1 HAVING count(*) > 1) x
UNION ALL SELECT 'same_announcement_date', count(*) FROM (SELECT announcement_date FROM articles
  WHERE announcement_date IS NOT NULL AND crawl_status = 'fetched' GROUP BY 1 HAVING count(*) > 1) x;

\echo '== B2. Same contract number + same amount announced in different articles'
SELECT count(*) AS groups, sum(n - 1) AS extra_records FROM (
  SELECT ci.normalized_identifier, a.announced_value, count(DISTINCT a.article_id) n
  FROM contract_identifiers ci JOIN award_actions a ON a.id = ci.award_action_id
  WHERE ci.identifier_type = 'piid' AND a.announced_value IS NOT NULL AND a.published_at IS NOT NULL
    AND a.action_type <> 'correction'
  GROUP BY 1, 2 HAVING count(DISTINCT a.article_id) > 1) x;

\echo '== B3. Missing / invalid fields on published, non-correction records'
SELECT count(*) FILTER (WHERE a.raw_text IS NULL OR length(a.raw_text) < 40)            AS short_or_missing_source_text,
       count(*) FILTER (WHERE r.canonical_url IS NULL)                                    AS missing_source_url,
       count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM award_companies ac WHERE ac.award_action_id = a.id)) AS no_contractor,
       count(*) FILTER (WHERE a.announcement_date IS NULL)                               AS no_date,
       count(*) FILTER (WHERE a.announcement_date < '2015-11-01' OR a.announcement_date > current_date) AS date_out_of_range,
       count(*) FILTER (WHERE a.announced_value <= 0)                                    AS non_positive_value,
       count(*) FILTER (WHERE a.announced_value > 100000000000)                          AS over_100bn,
       count(*) FILTER (WHERE a.agency_id IS NULL)                                       AS no_agency
FROM award_actions a JOIN articles r ON r.id = a.article_id
WHERE a.published_at IS NOT NULL AND a.action_type <> 'correction';

\echo '== B4. Broken references (should all be 0)'
SELECT (SELECT count(*) FROM award_actions a WHERE NOT EXISTS (SELECT 1 FROM articles r WHERE r.id = a.article_id)) AS orphan_actions,
       (SELECT count(*) FROM award_companies ac WHERE ac.company_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM companies c WHERE c.id = ac.company_id))  AS orphan_company_links,
       (SELECT count(*) FROM award_actions a WHERE a.restates_award_action_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM award_actions b WHERE b.id = a.restates_award_action_id)) AS dangling_restatements,
       (SELECT count(*) FROM award_actions a WHERE a.restates_award_action_id = a.id)  AS self_restatements;

\echo '== B5. Corrections contributing to totals (should be 0)'
SELECT count(*) AS corrections_with_counted_value, sum(counted_value)
FROM award_actions WHERE action_type = 'correction' AND counted_value IS NOT NULL;

\echo '== B6. Published records that still have an open ERROR review item (should be 0)'
SELECT count(DISTINCT a.id) FROM award_actions a JOIN review_queue r ON r.award_action_id = a.id
WHERE a.published_at IS NOT NULL AND r.severity = 'error' AND r.resolution_status IN ('open', 'unresolved');

\echo '== B7. Withheld records by error type'
SELECT r.reason_code, count(DISTINCT a.id)
FROM award_actions a JOIN review_queue r ON r.award_action_id = a.id
WHERE a.published_at IS NULL AND r.severity = 'error' AND r.resolution_status IN ('open', 'unresolved')
GROUP BY 1 ORDER BY 2 DESC;

\echo '== C1. Financial semantics: scale-word conflicts, cumulative-as-announced, obligated > announced'
SELECT count(*) FILTER (WHERE EXISTS (SELECT 1 FROM review_queue r WHERE r.award_action_id = a.id
                                      AND r.reason_code = 'amount_scale_conflict'))             AS scale_conflicts,
       count(*) FILTER (WHERE a.cumulative_value IS NOT NULL AND a.announced_value = a.cumulative_value) AS announced_equals_cumulative,
       count(*) FILTER (WHERE a.obligated_value > a.announced_value)                            AS obligated_exceeds_announced,
       count(*) FILTER (WHERE a.raw_text ~* '\m(decrease|deobligat|reduc\w+ the (total|ceiling|value)|negative)') AS mentions_decrease
FROM award_actions a WHERE a.published_at IS NOT NULL AND a.action_type <> 'correction';

\echo '== C2. Option exercises / modifications whose value equals an earlier announcement of the same contract'
SELECT count(*) AS repeats FROM award_actions a
JOIN contract_identifiers ci ON ci.award_action_id = a.id AND ci.identifier_type = 'piid'
WHERE a.action_type IN ('modification', 'option_exercise') AND a.published_at IS NOT NULL AND a.announced_value IS NOT NULL
  AND EXISTS (SELECT 1 FROM award_actions b JOIN contract_identifiers cj ON cj.award_action_id = b.id
              WHERE cj.normalized_identifier = ci.normalized_identifier AND b.id <> a.id
                AND b.announcement_date < a.announcement_date AND b.announced_value = a.announced_value);

\echo '== D1. Action type exclusivity and keyword consistency'
SELECT action_type, count(*) AS n,
       count(*) FILTER (WHERE action_type = 'new_award' AND split_part(raw_text, '. ', 1) ~* '\mmodification') AS new_award_mentioning_modification,
       count(*) FILTER (WHERE action_type = 'option_exercise' AND raw_text !~* 'option')                       AS option_without_option_word,
       count(*) FILTER (WHERE action_type = 'modification' AND raw_text !~* 'modif|definitiz')                  AS mod_without_mod_word
FROM award_actions GROUP BY 1 ORDER BY 2 DESC;
