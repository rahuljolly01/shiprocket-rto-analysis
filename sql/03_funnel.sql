-- ============================================================================
-- 03_funnel.sql
-- Q1. Where in the delivery funnel is value lost, and how much?
--
-- The funnel deliberately uses PICKED-UP shipments as the denominator for
-- delivery metrics. Including pickup failures in a delivery rate mixes a
-- seller-warehouse problem with a last-mile problem, and they have different
-- owners and different fixes.
-- ============================================================================

\pset numericlocale on

-- ----------------------------------------------------------------------------
-- 3.1  Headline funnel
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 3.1 Delivery funnel, all shipments ==='

WITH base AS (
    SELECT
        count(*)                                                       AS orders_shipped,
        count(*) FILTER (WHERE final_status <> 'Pickup Failed')        AS picked_up,
        count(*) FILTER (WHERE delivery_attempts = 1)                  AS delivered_first_attempt,
        count(*) FILTER (WHERE ndr_raised_flag)                        AS ndr_raised,
        count(*) FILTER (WHERE ndr_raised_flag
                           AND final_status = 'Delivered')             AS ndr_recovered,
        count(*) FILTER (WHERE final_status = 'RTO')                   AS rto,
        count(*) FILTER (WHERE final_status = 'Delivered')             AS delivered_total
    FROM shipments
)
SELECT
    stage,
    to_char(shipments, 'FM999,999,999')                                 AS shipments,
    to_char(100.0 * shipments / NULLIF(pct_base, 0), 'FM990.0')  || '%' AS pct_of_base,
    base_label
FROM base,
LATERAL (VALUES
    ('1. Orders shipped',            orders_shipped,          orders_shipped, 'of shipped'),
    ('2. Picked up by courier',      picked_up,               orders_shipped, 'of shipped'),
    ('3. Delivered on 1st attempt',  delivered_first_attempt, picked_up,      'of picked up'),
    ('4. NDR raised',                ndr_raised,              picked_up,      'of picked up'),
    ('5. NDR recovered to delivery', ndr_recovered,           ndr_raised,     'of NDRs'),
    ('6. Returned to origin (RTO)',  rto,                     picked_up,      'of picked up'),
    ('7. Delivered, total',          delivered_total,         picked_up,      'of picked up')
) AS t(stage, shipments, pct_base, base_label)
ORDER BY stage;

-- ----------------------------------------------------------------------------
-- 3.2  The same funnel split by payment mode.
--      This is the single most important cut in the whole analysis.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 3.2 Funnel by payment mode ==='

SELECT
    payment_mode,
    to_char(count(*), 'FM999,999,999')                                       AS shipments,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%'      AS share_of_volume,
    to_char(100.0 * count(*) FILTER (WHERE delivery_attempts = 1)
            / count(*) FILTER (WHERE final_status <> 'Pickup Failed'),
            'FM990.0') || '%'                                                AS first_attempt_success,
    to_char(100.0 * count(*) FILTER (WHERE ndr_raised_flag)
            / count(*) FILTER (WHERE final_status <> 'Pickup Failed'),
            'FM990.0') || '%'                                                AS ndr_rate,
    to_char(100.0 * count(*) FILTER (WHERE ndr_raised_flag AND final_status = 'Delivered')
            / NULLIF(count(*) FILTER (WHERE ndr_raised_flag), 0),
            'FM990.0') || '%'                                                AS ndr_recovery_rate,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'RTO')
            / count(*) FILTER (WHERE final_status <> 'Pickup Failed'),
            'FM990.0') || '%'                                                AS rto_rate
FROM shipments
GROUP BY payment_mode
ORDER BY payment_mode;

-- ----------------------------------------------------------------------------
-- 3.3  What the failures cost.
--      Layered, because a single "cost of RTO" number hides what is in it.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 3.3 Cost of RTO, layered (6 months) ==='

WITH r AS (
    SELECT
        count(*)                      AS rto_shipments,
        SUM(rto_cost_inr)             AS direct_cost,
        SUM(order_value_inr)          AS gmv_lost,
        AVG(rto_cost_inr)             AS avg_direct_cost
    FROM shipments
    WHERE final_status = 'RTO'
), tot AS (
    SELECT SUM(order_value_inr) AS gmv_all FROM shipments
)
SELECT
    metric,
    to_char(val, 'FM999,999,999,999') AS value,
    unit,
    note
FROM r, tot,
LATERAL (VALUES
    ('RTO shipments',              rto_shipments,                     'shipments', 'volume, not cost'),
    ('Direct logistics cost',      direct_cost,                       'INR',       'wasted forward leg + reverse leg + packaging + handling + COD collection + working capital'),
    ('Avg direct cost per RTO',    ROUND(avg_direct_cost),            'INR',       'published Rs 300-850 figures include CAC, so are not comparable to this line'),
    ('Wasted CAC at Rs 500/order', rto_shipments * 500,               'INR',       'seller marketing spend; not controlled by the logistics platform'),
    ('Fully loaded cost',          direct_cost + rto_shipments * 500, 'INR',       'direct + CAC; this is the figure comparable to published benchmarks'),
    ('GMV not realised',           gmv_lost,                          'INR',       'order value that never converted to revenue'),
    ('GMV not realised',           ROUND(100.0 * gmv_lost / gmv_all), '% of GMV',  'share of total platform GMV lost to failed delivery')
) AS t(metric, val, unit, note);

-- ----------------------------------------------------------------------------
-- 3.4  Where is the recoverable loss?
--      An RTO caused by a refusal is a different problem from one caused by a
--      bad address or an unreachable phone. Only some of this is winnable.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 3.4 NDR reason mix and recovery rate by reason ==='

SELECT
    ndr_reason,
    to_char(count(*), 'FM999,999')                                          AS ndrs,
    to_char(100.0 * count(*) / SUM(count(*)) OVER (), 'FM990.0') || '%'     AS share_of_ndrs,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'Delivered')
            / count(*), 'FM990.0') || '%'                                   AS recovery_rate,
    to_char(count(*) FILTER (WHERE final_status = 'RTO'), 'FM999,999')      AS became_rto,
    to_char(ROUND(AVG(ndr_response_hours), 1), 'FM990.0')                   AS avg_response_hrs,
    to_char(SUM(rto_cost_inr), 'FM999,999,999')                             AS direct_cost_inr
FROM shipments
WHERE ndr_raised_flag
GROUP BY ndr_reason
ORDER BY count(*) FILTER (WHERE final_status = 'RTO') DESC;

-- ----------------------------------------------------------------------------
-- 3.5  Does NDR response speed actually matter?
--      Published claims say contact inside 15 minutes converts ~44% of
--      reattempts and that the rate collapses after 4 hours. Test it here.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 3.5 NDR recovery rate by seller response latency ==='

SELECT
    CASE
        WHEN ndr_response_hours <  1  THEN '1. Under 1 hour'
        WHEN ndr_response_hours <  4  THEN '2. 1 to 4 hours'
        WHEN ndr_response_hours < 12  THEN '3. 4 to 12 hours'
        WHEN ndr_response_hours < 24  THEN '4. 12 to 24 hours'
        WHEN ndr_response_hours < 48  THEN '5. 24 to 48 hours'
        ELSE                               '6. Over 48 hours'
    END                                                              AS response_bucket,
    to_char(count(*), 'FM999,999')                                   AS ndrs,
    to_char(100.0 * count(*) FILTER (WHERE final_status = 'Delivered')
            / count(*), 'FM990.0') || '%'                            AS recovery_rate,
    to_char(ROUND(AVG(order_value_inr)), 'FM99,999')                 AS avg_order_value
FROM shipments
WHERE ndr_raised_flag
GROUP BY 1
ORDER BY 1;
