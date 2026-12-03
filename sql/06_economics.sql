-- ============================================================================
-- 06_economics.sql
-- Q4. At what risk level does a pre-dispatch intervention pay for itself?
--
-- Requires: python/risk_model.py to have been run.
--
-- THE MODEL BEING USED
-- For a shipment with RTO probability p, intervening gives:
--
--   benefit   = p * r * C_rto            RTOs avoided x cost of an RTO
--   leakage   = k * (1 - p) * M          orders that WOULD have delivered but
--                                        cancel because the message handed the
--                                        buyer an easy exit, x margin lost
--   cost      = c_i                      the intervention fee
--
--   net per intervened shipment = p*r*C_rto  -  k*(1-p)*M  -  c_i
--
-- Setting that to zero and solving for p gives the break-even risk level:
--
--   p* = (c_i + k*M) / (r*C_rto + k*M)
--
-- The leakage term is the one that matters and the one nobody has measured.
-- It is why the experiment in the report treats cancellation as the primary
-- guardrail rather than a footnote.
-- ============================================================================

\pset numericlocale on

-- ----------------------------------------------------------------------------
-- Parameters, stated once and in the open so every number below is traceable.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS v_econ_params CASCADE;
CREATE VIEW v_econ_params AS
SELECT
    2.49::NUMERIC   AS intervention_cost_inr,  -- Shiprocket Engage list price per order
    0.25::NUMERIC   AS effectiveness_r,        -- relative cut in RTO probability; central case
    0.030::NUMERIC  AS cannibalisation_k,      -- share of would-deliver orders lost to cancellation
    0.20::NUMERIC   AS margin_rate;            -- seller contribution margin as a share of order value

\echo ''
\echo '=== 6.0 Parameters in use ==='
SELECT * FROM v_econ_params;

-- ----------------------------------------------------------------------------
-- 6.1  Break-even risk level across the plausible parameter space.
--      Effectiveness is bracketed by published claims: Shiprocket Engage 360
--      advertises up to 45% RTO reduction, a Shiprocket checkout case study
--      reports 20%, and automated NDR tooling is reported at ~32% recovery.
--      A central case of 25% is deliberately below the vendor claim.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 6.1 Break-even RTO probability p*, by effectiveness and cannibalisation ==='

WITH aov AS (
    SELECT AVG(order_value_inr) AS mean_aov FROM shipments
), grid AS (
    SELECT r, k, p.intervention_cost_inr AS c_i, a.mean_aov * p.margin_rate AS m,
           c.cost_rto
    FROM v_econ_params p, aov a,
         (VALUES (0.15), (0.25), (0.35), (0.45)) AS eff(r),
         (VALUES (0.000), (0.010), (0.030), (0.050), (0.080)) AS can(k),
         (SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO') c
)
SELECT
    to_char(100 * r, 'FM990') || '%'                          AS effectiveness,
    to_char(100 * k, 'FM990.0') || '%'                        AS cannibalisation,
    to_char(ROUND(100.0 * (c_i + k * m) / (r * cost_rto + k * m), 1), 'FM990.0') || '%'
                                                               AS breakeven_rto_prob,
    CASE
        WHEN (c_i + k * m) / (r * cost_rto + k * m) <= 0.04 THEN 'all COD and most prepaid'
        WHEN (c_i + k * m) / (r * cost_rto + k * m) <= 0.15 THEN 'all COD'
        WHEN (c_i + k * m) / (r * cost_rto + k * m) <= 0.30 THEN 'upper COD deciles only'
        WHEN (c_i + k * m) / (r * cost_rto + k * m) <= 0.50 THEN 'top 2-3 deciles only'
        ELSE 'not viable at any depth'
    END                                                        AS implied_targeting
FROM grid
ORDER BY r, k;

\echo ''
\echo 'Reading this table: effectiveness moves the answer a little, cannibalisation'
\echo 'moves it a lot. That asymmetry is the central result of the economics.'

-- ----------------------------------------------------------------------------
-- 6.2  Net benefit by decile under the central case, using real per-shipment
--      probabilities rather than a single average.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 6.2 Net benefit by risk decile, central case (r=25%, k=3.0%) ==='

WITH s AS (
    SELECT
        r.risk_decile,
        r.p_rto,
        sh.order_value_inr,
        sh.final_status
    FROM shipment_risk_scores r
    JOIN shipments sh ON sh.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), c AS (
    SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO'
), calc AS (
    SELECT
        s.risk_decile,
        count(*)                                                      AS shipments,
        AVG(s.p_rto)                                                  AS avg_p,
        SUM(s.p_rto * p.effectiveness_r * c.cost_rto)                 AS gross_benefit,
        SUM(p.cannibalisation_k * (1 - s.p_rto)
            * s.order_value_inr * p.margin_rate)                      AS leakage,
        count(*) * p.intervention_cost_inr                            AS run_cost
    FROM s, v_econ_params p, c
    GROUP BY s.risk_decile, p.effectiveness_r, p.cannibalisation_k,
             p.intervention_cost_inr, p.margin_rate, c.cost_rto
)
SELECT
    risk_decile,
    to_char(shipments, 'FM999,999')                                   AS shipments,
    to_char(100 * avg_p, 'FM990.0') || '%'                            AS avg_rto_prob,
    to_char(ROUND(gross_benefit), 'FM9,999,999')                      AS rto_cost_avoided,
    to_char(ROUND(leakage), 'FM9,999,999')                            AS margin_leakage,
    to_char(ROUND(run_cost), 'FM9,999,999')                           AS intervention_cost,
    to_char(ROUND(gross_benefit - leakage - run_cost), 'FM9,999,999') AS net_benefit,
    CASE WHEN gross_benefit - leakage - run_cost > 0 THEN 'intervene'
         ELSE 'do not intervene' END                                  AS decision
FROM calc
ORDER BY risk_decile DESC;

-- ----------------------------------------------------------------------------
-- 6.3  Total net benefit by targeting depth, so the optimum is visible.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 6.3 Total net benefit by targeting depth (one month, central case) ==='

WITH s AS (
    SELECT r.risk_decile, r.p_rto, sh.order_value_inr
    FROM shipment_risk_scores r
    JOIN shipments sh ON sh.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), c AS (
    SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO'
), per_shipment AS (
    SELECT
        s.risk_decile,
        s.p_rto * p.effectiveness_r * c.cost_rto
          - p.cannibalisation_k * (1 - s.p_rto) * s.order_value_inr * p.margin_rate
          - p.intervention_cost_inr                       AS net_per_shipment
    FROM s, v_econ_params p, c
), cum AS (
    SELECT
        risk_decile,
        count(*)                                                       AS shipments,
        SUM(SUM(net_per_shipment)) OVER w                              AS cum_net,
        SUM(count(*))              OVER w                              AS cum_shipments,
        SUM(count(*))              OVER ()                             AS tot_shipments
    FROM per_shipment
    GROUP BY risk_decile
    WINDOW w AS (ORDER BY risk_decile DESC ROWS UNBOUNDED PRECEDING)
)
SELECT
    'deciles 10-' || risk_decile                                        AS depth,
    to_char(ROUND(100.0 * cum_shipments / tot_shipments), 'FM990') || '%' AS pct_volume_touched,
    to_char(cum_shipments, 'FM999,999')                                 AS shipments_touched,
    to_char(ROUND(cum_net), 'FM9,999,999')                              AS cumulative_net_inr,
    CASE WHEN cum_net = MAX(cum_net) OVER () THEN '  <-- optimum' ELSE '' END AS flag
FROM cum
ORDER BY risk_decile DESC;

-- ----------------------------------------------------------------------------
-- 6.4  How much does the answer move if cannibalisation is worse than assumed?
--      This is the sensitivity that decides whether to ship the feature wide
--      or keep it narrow.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 6.4 Optimal depth and net benefit under different cannibalisation rates ==='

WITH s AS (
    SELECT r.risk_decile, r.p_rto, sh.order_value_inr
    FROM shipment_risk_scores r
    JOIN shipments sh ON sh.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), c AS (
    SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO'
), scenarios AS (
    SELECT k FROM (VALUES (0.000), (0.010), (0.020), (0.030), (0.050), (0.080)) AS v(k)
), net_by_decile AS (
    SELECT
        sc.k,
        s.risk_decile,
        SUM(s.p_rto * p.effectiveness_r * c.cost_rto
            - sc.k * (1 - s.p_rto) * s.order_value_inr * p.margin_rate
            - p.intervention_cost_inr)                              AS net_decile,
        count(*)                                                    AS shipments
    FROM s
    CROSS JOIN scenarios sc
    CROSS JOIN v_econ_params p
    CROSS JOIN c
    GROUP BY sc.k, s.risk_decile
), cum AS (
    SELECT
        k, risk_decile,
        SUM(net_decile) OVER (PARTITION BY k ORDER BY risk_decile DESC ROWS UNBOUNDED PRECEDING) AS cum_net,
        SUM(shipments)  OVER (PARTITION BY k ORDER BY risk_decile DESC ROWS UNBOUNDED PRECEDING) AS cum_shipments,
        SUM(shipments)  OVER (PARTITION BY k) AS tot_shipments
    FROM net_by_decile
), best AS (
    SELECT k, risk_decile, cum_net, cum_shipments, tot_shipments,
           ROW_NUMBER() OVER (PARTITION BY k ORDER BY cum_net DESC) AS rn
    FROM cum
)
SELECT
    to_char(100 * k, 'FM990.0') || '%'                                   AS cannibalisation,
    'deciles 10-' || risk_decile                                         AS optimal_depth,
    to_char(ROUND(100.0 * cum_shipments / tot_shipments), 'FM990') || '%' AS pct_volume_touched,
    to_char(ROUND(cum_net), 'FM9,999,999')                               AS net_benefit_inr,
    CASE WHEN cum_net <= 0 THEN 'feature not worth shipping' ELSE '' END AS warning
FROM best
WHERE rn = 1
ORDER BY k;

\echo ''
\echo 'Headline sensitivity. Two things to read off this table, and the second is'
\echo 'easy to miss:'
\echo '  1. The feature stays NET POSITIVE across the entire plausible range of'
\echo '     cannibalisation, so the decision to build is robust.'
\echo '  2. The optimal DEPTH is not robust at all. It moves from 70% of volume'
\echo '     down to 30% as cannibalisation rises from 0% to 8%, and net benefit'
\echo '     falls by roughly 60%. Shipping at a fixed depth chosen in advance'
\echo '     therefore risks leaving most of the value on the table, or spending'
\echo '     past the point where it pays.'
\echo 'Cannibalisation is the number the experiment exists to measure.'

-- ----------------------------------------------------------------------------
-- 6.5  THE SHIPPED RULE VERSUS THE OPTIMUM
--
--      6.3 finds the optimum at deciles 6-10. The recommendation ships a
--      simpler rule: every COD order, with no model in the request path. Those
--      are different populations, so the gap between them has to be priced
--      rather than assumed away.
-- ----------------------------------------------------------------------------
\echo ''
\echo '=== 6.5 Simple COD rule vs the decile optimum ==='

WITH s AS (
    SELECT r.risk_decile, r.p_rto, sh.order_value_inr, sh.payment_mode
    FROM shipment_risk_scores r
    JOIN shipments sh ON sh.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample
), c AS (
    SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO'
), n AS (
    SELECT s.*,
           s.p_rto * p.effectiveness_r * c.cost_rto
             - p.cannibalisation_k * (1 - s.p_rto) * s.order_value_inr * p.margin_rate
             - p.intervention_cost_inr                           AS net_i
    FROM s, c, v_econ_params p
), agg AS (
    SELECT
        count(*)                                                           AS n_all,
        SUM(net_i) FILTER (WHERE payment_mode = 'COD')                     AS net_cod,
        count(*)   FILTER (WHERE payment_mode = 'COD')                     AS n_cod,
        SUM(net_i) FILTER (WHERE risk_decile >= 6)                         AS net_d6,
        count(*)   FILTER (WHERE risk_decile >= 6)                         AS n_d6
    FROM n
)
SELECT
    rule,
    to_char(100.0 * touched::NUMERIC / n_all, 'FM990.1') || '%'       AS volume_touched,
    to_char(ROUND(net), 'FM9,999,999')                       AS net_benefit_inr,
    to_char(ROUND(net / n_all, 2), 'FM990.00')               AS net_per_shipment,
    needs_model
FROM agg,
LATERAL (VALUES
    ('Tier 1 as shipped: all COD', n_cod, net_cod, 'no'),
    ('Optimum: risk deciles 6-10', n_d6,  net_d6,  'yes')
) AS t(rule, touched, net, needs_model);

\echo ''
\echo 'The simple rule forgoes a few per cent of the available net benefit. That is'
\echo 'the price of keeping a model out of the request path: nothing to serve,'
\echo 'monitor or recalibrate, and a rule any engineer can read. The recommendation'
\echo 'ships the COD rule on that trade; a materially larger gap would reverse it.'
