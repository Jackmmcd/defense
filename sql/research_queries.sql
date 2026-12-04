-- =============================================================================
-- Research queries for the defense procurement dataset (PostgreSQL)
-- =============================================================================
-- METHODOLOGICAL WARNINGS - read before interpreting any result:
--  * announced_value is the value AS PUBLISHED (often a ceiling / face value).
--    It is NOT an expenditure and NOT an obligation. Never sum it with
--    obligated_value, cumulative_value or total_with_options_value.
--  * Daily announcements only cover contracts above the publication threshold
--    (historically $7M). Counts are not the universe of DoD contracts.
--  * Coverage is limited to ingested archive pages; check coverage first (Q0).
--  * Sum counted_value, not announced_value: it excludes non-USD awards and ceilings
--    restated in later announcements (restates_award_action_id).
--  * Collective (multi-company) ceilings must be counted ONCE per award action.
--    Never join award_companies and then SUM(a.announced_value) without the
--    company_count = 1 restriction (or DISTINCT on the action).
--  * A NULL bid_count means "not disclosed", not zero bids.
--  * Correction notices (action_type = 'correction') carry no value; exclude
--    superseded records (review_status = 'superseded') from totals.
--  * Exclude synthetic fixtures: articles.is_synthetic = false.
--
-- The view below encodes the standard counting policy; every query uses it.
-- =============================================================================

DROP VIEW IF EXISTS counted_awards;
CREATE VIEW counted_awards AS
SELECT a.*, ag.canonical_name AS agency, c.name AS category, sc.name AS subcategory,
       extract(year FROM a.announcement_date)::int AS year
FROM award_actions a
JOIN articles ar ON ar.id = a.article_id AND NOT ar.is_synthetic
LEFT JOIN agencies ag ON ag.id = a.agency_id
LEFT JOIN categories c ON c.id = a.category_id
LEFT JOIN categories sc ON sc.id = a.subcategory_id
WHERE a.published_at IS NOT NULL
  AND a.action_type <> 'correction'
  AND a.review_status <> 'superseded'
  AND a.currency = 'USD';   -- never add EUR/GBP awards into dollar totals

-- Q0. Coverage: what period and how many announcements does the dataset represent?
SELECT min(announcement_date) AS first_day, max(announcement_date) AS last_day,
       count(DISTINCT article_id) AS announcements, count(*) AS award_actions
FROM counted_awards;

-- Q1. Contractors with the largest DIRECTLY attributable announced value, by year
--     (sole-awardee actions only; shared vehicles are reported separately in Q1b).
SELECT ca.year, co.canonical_name, sum(ca.counted_value) AS direct_announced_value, count(*) AS awards
FROM counted_awards ca
JOIN award_companies ac ON ac.award_action_id = ca.id
JOIN companies co ON co.id = ac.company_id
WHERE ca.company_count = 1 AND ca.counted_value IS NOT NULL
GROUP BY 1, 2
ORDER BY 1, 3 DESC;

-- Q1b. Participation in shared (collective) award vehicles - NOT attributable value.
SELECT co.canonical_name, count(*) AS shared_vehicles, sum(ca.counted_value) AS combined_ceiling_of_vehicles
FROM counted_awards ca
JOIN award_companies ac ON ac.award_action_id = ca.id
JOIN companies co ON co.id = ac.company_id
WHERE ca.company_count > 1
GROUP BY 1 ORDER BY 2 DESC;

-- Q2. Announced awards per year by contracting organization.
SELECT year, agency, count(*) AS awards, sum(counted_value) AS announced_value
FROM counted_awards GROUP BY 1, 2 ORDER BY 1, 3 DESC;

-- Q3. Contractors appearing in the most distinct military branches / agencies.
SELECT co.canonical_name, count(DISTINCT ca.agency_id) AS agencies,
       string_agg(DISTINCT ca.agency, ', ') AS agency_list
FROM counted_awards ca JOIN award_companies ac ON ac.award_action_id = ca.id
JOIN companies co ON co.id = ac.company_id
GROUP BY 1 HAVING count(DISTINCT ca.agency_id) > 1 ORDER BY 2 DESC;

-- Q4. Share of announced value associated with cybersecurity, per year
--     (primary category OR cyber technology tag; value counted once per action).
WITH flagged AS (
  SELECT ca.id, ca.year, ca.counted_value AS announced_value,
         (ca.category = 'Cybersecurity' OR EXISTS (
            SELECT 1 FROM award_tags t JOIN tags g ON g.id = t.tag_id
            WHERE t.award_action_id = ca.id AND g.name = 'cyber')) AS is_cyber
  FROM counted_awards ca WHERE ca.counted_value IS NOT NULL)
SELECT year, sum(announced_value) FILTER (WHERE is_cyber) AS cyber_value, sum(announced_value) AS all_value,
       round(sum(announced_value) FILTER (WHERE is_cyber) / nullif(sum(announced_value), 0), 4) AS cyber_share
FROM flagged GROUP BY 1 ORDER BY 1;

-- Q5. When do autonomy / AI / machine-learning terms appear? (counts of awards per year)
SELECT ca.year, g.name AS tag, count(DISTINCT ca.id) AS awards
FROM counted_awards ca JOIN award_tags t ON t.award_action_id = ca.id JOIN tags g ON g.id = t.tag_id
WHERE g.name IN ('autonomy', 'artificial intelligence', 'machine learning')
GROUP BY 1, 2 ORDER BY 1, 2;
-- Raw-text alternative independent of the taxonomy version:
SELECT year, count(*) FILTER (WHERE raw_text ~* '\m(unmanned|autonomous|drone)') AS autonomy_mentions,
       count(*) FILTER (WHERE raw_text ~* '\m(artificial intelligence|machine learning)') AS ai_ml_mentions,
       count(*) AS awards
FROM counted_awards GROUP BY 1 ORDER BY 1;

-- Q6. Contractors becoming more prominent within a technology category (year-over-year).
SELECT co.canonical_name, ca.year, count(*) AS awards, sum(ca.counted_value) FILTER (WHERE ca.company_count = 1) AS direct_value
FROM counted_awards ca JOIN award_companies ac ON ac.award_action_id = ca.id
JOIN companies co ON co.id = ac.company_id
WHERE ca.category = 'Autonomous Systems and Drones'
GROUP BY 1, 2 ORDER BY 1, 2;

-- Q7. Concentration within categories (CR4 and HHI on sole-awardee announced value).
WITH v AS (
  SELECT ca.category, ac.company_id, sum(ca.counted_value) AS val
  FROM counted_awards ca JOIN award_companies ac ON ac.award_action_id = ca.id
  WHERE ca.company_count = 1 AND ca.counted_value IS NOT NULL GROUP BY 1, 2),
s AS (SELECT *, val / sum(val) OVER (PARTITION BY category) AS share,
             row_number() OVER (PARTITION BY category ORDER BY val DESC) AS rn FROM v)
SELECT category, count(*) AS companies, round(sum(share) FILTER (WHERE rn <= 4), 4) AS cr4,
       round(sum((share * 100) ^ 2), 0) AS hhi
FROM s GROUP BY 1 ORDER BY hhi DESC;

-- Q8. Proportion of awards disclosing exactly one bid - among those that DISCLOSE a count.
SELECT year, count(*) FILTER (WHERE bid_count IS NOT NULL) AS disclosed,
       count(*) FILTER (WHERE bid_count = 1) AS one_bid,
       round(count(*) FILTER (WHERE bid_count = 1)::numeric / nullif(count(*) FILTER (WHERE bid_count IS NOT NULL), 0), 4) AS one_bid_share,
       count(*) FILTER (WHERE bid_count IS NULL) AS not_disclosed
FROM counted_awards GROUP BY 1 ORDER BY 1;

-- Q9. Programs recurring in modifications / option exercises.
SELECT program_name, count(*) AS mod_actions, sum(counted_value) AS modification_value,
       count(DISTINCT contract_id) AS distinct_contracts
FROM counted_awards WHERE action_type IN ('modification', 'option_exercise') AND program_name IS NOT NULL
GROUP BY 1 ORDER BY 2 DESC;

-- Q9b. Contract action histories (linked only where a contract number provides evidence).
SELECT ct.display_number, ca.announcement_date, ca.action_type, ca.announced_value, ca.value_type
FROM contracts ct JOIN counted_awards ca ON ca.contract_id = ct.id
WHERE ct.id IN (SELECT contract_id FROM counted_awards GROUP BY contract_id HAVING count(*) > 1)
ORDER BY 1, 2;

-- Q10. Are awards in each category getting larger? Median and p90 announced value per year.
SELECT category, year, count(*) AS awards,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY announced_value) AS median_value,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY announced_value) AS p90_value
FROM counted_awards WHERE announced_value IS NOT NULL AND value_type IN ('single_award', 'maximum')
GROUP BY 1, 2 ORDER BY 1, 2;

-- Q11. Contractors associated with the broadest variety of procurement categories.
SELECT co.canonical_name, count(DISTINCT ca.category_id) AS categories, count(*) AS awards
FROM counted_awards ca JOIN award_companies ac ON ac.award_action_id = ca.id
JOIN companies co ON co.id = ac.company_id
GROUP BY 1 ORDER BY 2 DESC, 3 DESC LIMIT 50;

-- Q12. Changes in contracting methods over time: contract-type and action-type mix.
SELECT year, contract_type, count(*) AS awards,
       round(count(*)::numeric / sum(count(*)) OVER (PARTITION BY year), 4) AS share_of_year
FROM counted_awards GROUP BY 1, 2 ORDER BY 1, 3 DESC;
SELECT year, count(*) FILTER (WHERE is_idiq) AS idiq, count(*) FILTER (WHERE is_multiple_award) AS multiple_award,
       count(*) FILTER (WHERE is_sole_source) AS stated_sole_source, count(*) AS awards
FROM counted_awards GROUP BY 1 ORDER BY 1;

-- Data-quality companion: records awaiting review and why.
SELECT reason_code, severity, count(*) FROM review_queue
WHERE resolution_status IN ('open', 'unresolved') GROUP BY 1, 2 ORDER BY 3 DESC;
