-- ============================================================================
-- 05_risk_deciles.sql
-- Q3. Does the risk score separate shipments well enough to target on?
--
-- Requires: python/risk_model.py to have been run (creates shipment_risk_scores).
--
-- Everything here is restricted to OUT-OF-SAMPLE rows (the September test
-- month). Reporting lift on rows the model was fitted on would overstate it.
-- ============================================================================

\pset numericlocale on

-- ----------------------------------------------------------------------------
-- 5.1  Decile lift, out-of-sample
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 5.1 RTO rate and cost by risk decile (out-of-sample month only) ==='

WITH scored AS (
    SELECT
        r.risk_decile,
        r.p_rto,
        s.final_status,
        s.payment_mode,
        s.order_value_inr,
        s.rto_cost_inr
    FROM shipment_risk_scores r
    JOIN shipments s ON s.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), base AS (
    SELECT AVG((final_status = 'RTO')::INT) AS base_rate FROM scored
)
SELECT
    sc.risk_decile,
    to_char(count(*), 'FM999,999')                                               AS shipments,
    to_char(100.0 * AVG(sc.p_rto), 'FM990.0') || '%'                             AS predicted_rto,
    to_char(100.0 * AVG((sc.final_status = 'RTO')::INT), 'FM990.0') || '%'       AS actual_rto,
    to_char(AVG((sc.final_status = 'RTO')::INT) / b.base_rate, 'FM990.00') || 'x' AS lift,
    to_char(100.0 * AVG((sc.payment_mode = 'COD')::INT), 'FM990') || '%'         AS cod_share,
    to_char(100.0 * SUM((sc.final_status = 'RTO')::INT)
            / SUM(SUM((sc.final_status = 'RTO')::INT)) OVER (), 'FM990.0') || '%' AS pct_of_all_rtos,
    to_char(SUM(sc.rto_cost_inr), 'FM999,999')                                   AS rto_cost_inr
FROM scored sc, base b
GROUP BY sc.risk_decile, b.base_rate
ORDER BY sc.risk_decile DESC;

-- ----------------------------------------------------------------------------
-- 5.2  Cumulative capture. The operational question is "if I can only act on
--      N% of shipments, what share of RTOs do I reach?"
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 5.2 Cumulative RTO capture, targeting from highest risk down ==='

WITH scored AS (
    SELECT r.risk_decile, s.final_status, s.rto_cost_inr
    FROM shipment_risk_scores r
    JOIN shipments s ON s.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), by_decile AS (
    SELECT
        risk_decile,
        count(*)                                        AS shipments,
        SUM((final_status = 'RTO')::INT)                AS rtos,
        SUM(rto_cost_inr)                               AS rto_cost
    FROM scored
    GROUP BY risk_decile
), cum AS (
    SELECT
        risk_decile,
        SUM(shipments) OVER w AS cum_shipments,
        SUM(rtos)      OVER w AS cum_rtos,
        SUM(rto_cost)  OVER w AS cum_cost,
        SUM(shipments) OVER () AS tot_shipments,
        SUM(rtos)      OVER () AS tot_rtos,
        SUM(rto_cost)  OVER () AS tot_cost
    FROM by_decile
    WINDOW w AS (ORDER BY risk_decile DESC ROWS UNBOUNDED PRECEDING)
)
SELECT
    'Top ' || to_char(ROUND(100.0 * cum_shipments / tot_shipments), 'FM990') || '% of shipments'
                                                                         AS targeting_depth,
    'deciles 10 down to ' || risk_decile                                 AS deciles_included,
    to_char(100.0 * cum_rtos / tot_rtos, 'FM990.0') || '%'               AS rtos_captured,
    to_char(100.0 * cum_cost / tot_cost, 'FM990.0') || '%'               AS rto_cost_captured
FROM cum
ORDER BY risk_decile DESC;

-- ----------------------------------------------------------------------------
-- 5.3  Is the score adding anything beyond "is it COD"?
--      A fair challenge: COD alone is a strong rule and costs nothing to build.
--      Compare the model against that baseline on the same month.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 5.3 Model vs the simple "target all COD" rule ==='

WITH scored AS (
    SELECT r.risk_decile, s.final_status, s.payment_mode
    FROM shipment_risk_scores r
    JOIN shipments s ON s.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), tot AS (
    SELECT count(*) AS n, SUM((final_status = 'RTO')::INT) AS rtos FROM scored
)
SELECT
    rule,
    to_char(targeted, 'FM999,999')                                        AS shipments_targeted,
    to_char(100.0 * targeted / n, 'FM990.0') || '%'                       AS pct_of_volume,
    to_char(rtos_hit, 'FM999,999')                                        AS rtos_reached,
    to_char(100.0 * rtos_hit / rtos, 'FM990.0') || '%'                    AS pct_of_rtos_reached,
    to_char(100.0 * rtos_hit / NULLIF(targeted, 0), 'FM990.0') || '%'     AS precision_rto_rate
FROM tot,
LATERAL (VALUES
    ('Target all COD',
     (SELECT count(*) FROM scored WHERE payment_mode = 'COD'),
     (SELECT count(*) FROM scored WHERE payment_mode = 'COD' AND final_status = 'RTO')),
    ('Model: top 6 deciles',
     (SELECT count(*) FROM scored WHERE risk_decile >= 5),
     (SELECT count(*) FROM scored WHERE risk_decile >= 5 AND final_status = 'RTO')),
    ('Model: top 4 deciles',
     (SELECT count(*) FROM scored WHERE risk_decile >= 7),
     (SELECT count(*) FROM scored WHERE risk_decile >= 7 AND final_status = 'RTO')),
    ('Model: top 2 deciles',
     (SELECT count(*) FROM scored WHERE risk_decile >= 9),
     (SELECT count(*) FROM scored WHERE risk_decile >= 9 AND final_status = 'RTO'))
) AS t(rule, targeted, rtos_hit);

\echo ''
\echo 'Read the last column as precision. A rule that reaches the same share of'
\echo 'RTOs while touching fewer shipments is cheaper to run and annoys fewer buyers.'
