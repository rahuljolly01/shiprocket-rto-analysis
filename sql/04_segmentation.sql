-- ============================================================================
-- 04_segmentation.sql
-- Q2. Is RTO spread evenly, or does it concentrate?
--
-- This matters commercially. A problem spread evenly across all shipments needs
-- a platform-wide fix. A problem concentrated in an identifiable slice can be
-- attacked with a targeted intervention that costs far less to run.
-- ============================================================================

\pset numericlocale on

-- ----------------------------------------------------------------------------
-- 4.1  Category x payment mode
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.1 RTO rate by category and payment mode ==='

SELECT
    category,
    to_char(count(*) FILTER (WHERE payment_mode = 'COD'), 'FM999,999')            AS cod_shipments,
    to_char(100.0 * count(*) FILTER (WHERE payment_mode = 'COD' AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE payment_mode = 'COD'), 0),
            'FM990.0') || '%'                                                      AS cod_rto,
    to_char(100.0 * count(*) FILTER (WHERE payment_mode = 'Prepaid' AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE payment_mode = 'Prepaid'), 0),
            'FM990.0') || '%'                                                      AS prepaid_rto,
    to_char(ROUND(AVG(order_value_inr)), 'FM99,999')                               AS avg_order_value,
    to_char(SUM(rto_cost_inr), 'FM9,999,999')                                      AS direct_rto_cost
FROM shipments
WHERE final_status <> 'Pickup Failed'
GROUP BY category
ORDER BY 100.0 * count(*) FILTER (WHERE payment_mode = 'COD' AND final_status = 'RTO')
         / NULLIF(count(*) FILTER (WHERE payment_mode = 'COD'), 0) DESC;

-- ----------------------------------------------------------------------------
-- 4.2  City tier. Tier 2/3 carried ~62% of Indian e-commerce shipments in
--      FY2025, so if RTO is worse there it is a volume problem, not a niche one.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.2 RTO rate by city tier (COD only) ==='

SELECT
    city_tier,
    to_char(count(*), 'FM999,999')                                        AS cod_shipments,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%'   AS share_of_cod,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                                 AS rto_rate,
    to_char(100.0 * count(*) FILTER (WHERE delivery_attempts = 1)
            / count(*), 'FM990.0') || '%'                                 AS first_attempt_success
FROM shipments
WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
GROUP BY city_tier
ORDER BY city_tier;

-- ----------------------------------------------------------------------------
-- 4.3  Order value band. Does the amount of cash at the door matter?
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.3 RTO rate by order value band (COD only) ==='

SELECT
    CASE
        WHEN order_value_inr <  500  THEN '1. Under Rs 500'
        WHEN order_value_inr < 1000  THEN '2. Rs 500-999'
        WHEN order_value_inr < 2000  THEN '3. Rs 1,000-1,999'
        WHEN order_value_inr < 3500  THEN '4. Rs 2,000-3,499'
        ELSE                              '5. Rs 3,500+'
    END                                                            AS value_band,
    to_char(count(*), 'FM999,999')                                 AS cod_shipments,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                          AS rto_rate,
    to_char(ROUND(AVG(rto_cost_inr) FILTER (WHERE final_status = 'RTO')),
            'FM9,999')                                             AS avg_cost_per_rto,
    to_char(SUM(rto_cost_inr), 'FM9,999,999')                      AS total_direct_cost
FROM shipments
WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
GROUP BY 1
ORDER BY 1;

-- ----------------------------------------------------------------------------
-- 4.4  Buyer repeat behaviour. The strongest single predictor available before
--      dispatch, and the one that justifies buyer-level risk scoring.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.4 RTO rate by buyer prior-RTO history (COD only) ==='

SELECT
    CASE
        WHEN buyer_prior_orders = 0       THEN '0. First-time buyer (no history)'
        WHEN buyer_prior_rto_count = 0    THEN '1. Has history, zero prior RTO'
        WHEN buyer_prior_rto_count = 1    THEN '2. 1 prior RTO'
        WHEN buyer_prior_rto_count = 2    THEN '3. 2 prior RTOs'
        ELSE                                   '4. 3+ prior RTOs'
    END                                                                  AS buyer_segment,
    to_char(count(*), 'FM999,999')                                       AS cod_shipments,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%'  AS share_of_cod,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                                AS rto_rate,
    to_char(SUM(rto_cost_inr), 'FM9,999,999')                            AS direct_rto_cost
FROM shipments
WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
GROUP BY 1
ORDER BY 1;

-- ----------------------------------------------------------------------------
-- 4.5  Address completeness. A flag the seller already has at order time.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.5 RTO rate by address completeness (COD only) ==='

SELECT
    CASE WHEN address_complete_flag THEN 'Address looks complete'
         ELSE 'Address incomplete' END                              AS address_state,
    to_char(count(*), 'FM999,999')                                  AS cod_shipments,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%' AS share_of_cod,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                           AS rto_rate,
    to_char(100.0 * count(*) FILTER (WHERE ndr_reason = 'Address incomplete or not found')
            / count(*), 'FM990.0') || '%'                           AS address_ndr_rate
FROM shipments
WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
GROUP BY 1
ORDER BY 1;

-- ----------------------------------------------------------------------------
-- 4.6  Pincode concentration. Tests whether a pincode blocklist or a
--      pincode-level COD rule would be worth building.
--      Pincodes with fewer than 100 COD shipments are excluded: a 60% RTO rate
--      on 5 shipments is noise, and acting on it would be a mistake.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.6 Worst 15 pincodes by COD RTO rate (min 100 COD shipments) ==='

SELECT
    s.pincode,
    p.city_tier,
    to_char(count(*), 'FM999,999')                                  AS cod_shipments,
    to_char(100.0 * count(*) FILTER (WHERE s.final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                           AS rto_rate,
    to_char(SUM(s.rto_cost_inr), 'FM999,999')                       AS direct_rto_cost
FROM shipments s
JOIN pincodes p ON p.pincode = s.pincode
WHERE s.payment_mode = 'COD' AND s.final_status <> 'Pickup Failed'
GROUP BY s.pincode, p.city_tier
HAVING count(*) >= 100
ORDER BY 100.0 * count(*) FILTER (WHERE s.final_status = 'RTO') / count(*) DESC
LIMIT 15;

-- ----------------------------------------------------------------------------
-- 4.7  How concentrated is the loss, really?
--      Builds a Lorenz-style view: what share of RTO cost sits in the worst
--      decile of pincodes? This is the number that decides whether a targeted
--      intervention beats a blanket one.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.7 Concentration of RTO cost across pincodes ==='

WITH pin_stats AS (
    SELECT
        pincode,
        count(*)                                          AS cod_shipments,
        count(*) FILTER (WHERE final_status = 'RTO')       AS rto_count,
        SUM(rto_cost_inr)                                 AS rto_cost
    FROM shipments
    WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
    GROUP BY pincode
    HAVING count(*) >= 100
), ranked AS (
    SELECT
        pincode, cod_shipments, rto_count, rto_cost,
        NTILE(10) OVER (ORDER BY rto_count::NUMERIC / cod_shipments DESC) AS risk_decile
    FROM pin_stats
)
SELECT
    risk_decile,
    count(*)                                                                   AS pincodes,
    to_char(SUM(cod_shipments), 'FM999,999')                                   AS cod_shipments,
    to_char(100.0 * SUM(cod_shipments) / SUM(SUM(cod_shipments)) OVER (),
            'FM990.0') || '%'                                                  AS pct_of_volume,
    to_char(100.0 * SUM(rto_count) / SUM(cod_shipments), 'FM990.0') || '%'     AS rto_rate,
    to_char(100.0 * SUM(rto_cost) / SUM(SUM(rto_cost)) OVER (),
            'FM990.0') || '%'                                                  AS pct_of_rto_cost
FROM ranked
GROUP BY risk_decile
ORDER BY risk_decile;

-- ----------------------------------------------------------------------------
-- 4.8  Seller concentration. Shiprocket's revenue is heavily concentrated
--      (~4.7% of merchants produced ~89% of FY26 revenue), so it matters
--      whether RTO pain sits with the big accounts or the long tail.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.8 RTO by seller plan tier ==='

SELECT
    sl.plan_tier,
    to_char(count(DISTINCT sl.seller_id), 'FM9,999')                           AS sellers,
    to_char(count(*), 'FM999,999')                                             AS shipments,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%'        AS share_of_volume,
    to_char(100.0 * count(*) FILTER (WHERE s.payment_mode = 'COD')
            / count(*), 'FM990.0') || '%'                                      AS cod_share,
    to_char(100.0 * count(*) FILTER (WHERE s.final_status = 'RTO')
            / count(*), 'FM990.0') || '%'                                      AS rto_rate,
    to_char(ROUND(AVG(sl.ops_maturity_score), 2), 'FM0.00')                    AS avg_ops_maturity,
    to_char(ROUND(AVG(s.ndr_response_hours) FILTER (WHERE s.ndr_raised_flag), 1),
            'FM990.0')                                                         AS avg_ndr_response_hrs
FROM shipments s
JOIN sellers sl ON sl.seller_id = s.seller_id
WHERE s.final_status <> 'Pickup Failed'
GROUP BY sl.plan_tier
ORDER BY count(*) DESC;

-- ----------------------------------------------------------------------------
-- 4.9  CONFOUND CHECK: is the order-value effect real, or just category mix?
--
--      Query 4.3 shows RTO rising with order value. But cheap categories
--      (FMCG) are also low-RTO categories and expensive ones (footwear) are
--      high-RTO, so 4.3 may be measuring category, not cash-at-the-door.
--      Holding category fixed separates the two. Reading this table ACROSS a
--      row gives the value effect with category controlled.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 4.9 COD RTO rate by value band WITHIN category (confound control) ==='

SELECT
    category,
    to_char(100.0 * count(*) FILTER (WHERE order_value_inr < 500 AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE order_value_inr < 500), 0), 'FM990.0') AS "<500",
    to_char(100.0 * count(*) FILTER (WHERE order_value_inr BETWEEN 500 AND 999 AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE order_value_inr BETWEEN 500 AND 999), 0), 'FM990.0') AS "500-999",
    to_char(100.0 * count(*) FILTER (WHERE order_value_inr BETWEEN 1000 AND 1999 AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE order_value_inr BETWEEN 1000 AND 1999), 0), 'FM990.0') AS "1k-2k",
    to_char(100.0 * count(*) FILTER (WHERE order_value_inr >= 2000 AND final_status = 'RTO')
            / NULLIF(count(*) FILTER (WHERE order_value_inr >= 2000), 0), 'FM990.0') AS "2k+",
    to_char(count(*), 'FM999,999') AS n_cod
FROM shipments
WHERE payment_mode = 'COD' AND final_status <> 'Pickup Failed'
GROUP BY category
ORDER BY category;

\echo ''
\echo 'Read ACROSS each row: that is the order-value effect with category held fixed.'
\echo 'Cells based on fewer than ~200 shipments are unstable; check n_cod before trusting.'
