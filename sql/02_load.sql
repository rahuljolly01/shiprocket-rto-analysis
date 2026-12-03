-- ============================================================================
-- 02_load.sql
-- Loads the generated CSVs into PostgreSQL and runs integrity checks.
--
-- IMPORTANT: run this from the repository root, so the relative paths resolve:
--   cd shiprocket-rto-analysis
--   psql -d shiprocket_rto -f sql/01_schema.sql
--   psql -d shiprocket_rto -f sql/02_load.sql
--
-- \copy runs client-side, so it needs no superuser rights and no server-side
-- file access.
-- ============================================================================

\set ON_ERROR_STOP on

-- Order matters: pincodes before buyers (FK), sellers/buyers before shipments.
\copy pincodes FROM 'data/pincodes.csv' WITH (FORMAT csv, HEADER true)
\copy sellers  FROM 'data/sellers.csv'  WITH (FORMAT csv, HEADER true)
\copy buyers   FROM 'data/buyers.csv'   WITH (FORMAT csv, HEADER true)

-- Shipments: column list is explicit so a change in CSV column order cannot
-- silently load values into the wrong fields.
\copy shipments (shipment_id, seller_id, buyer_id, order_date, closed_date, category, seller_plan_tier, pincode, city_tier, courier_partner, payment_mode, order_value_inr, freight_cost_inr, cod_fee_inr, working_capital_cost_inr, rto_cost_inr, address_complete_flag, buyer_phone_reachability, buyer_prior_orders, buyer_prior_rto_count, pincode_serviceability_index, seller_ops_maturity_score, delivery_attempts, ndr_raised_flag, ndr_reason, ndr_response_hours, final_status, is_festive_window) FROM 'data/shipments.csv' WITH (FORMAT csv, HEADER true)

ANALYZE shipments;
ANALYZE sellers;
ANALYZE buyers;
ANALYZE pincodes;

-- ----------------------------------------------------------------------------
-- Integrity checks. Every one of these must return 0 rows / pass.
-- A load that silently half-works is worse than one that fails loudly.
-- ----------------------------------------------------------------------------
\echo '--- Row counts ---'
SELECT 'shipments' AS tbl, count(*) FROM shipments
UNION ALL SELECT 'sellers',  count(*) FROM sellers
UNION ALL SELECT 'buyers',   count(*) FROM buyers
UNION ALL SELECT 'pincodes', count(*) FROM pincodes;

\echo '--- Check: every RTO has an NDR (expect 0) ---'
SELECT count(*) AS violations
FROM shipments
WHERE final_status = 'RTO' AND NOT ndr_raised_flag;

\echo '--- Check: no NDR reason without an NDR (expect 0) ---'
SELECT count(*) AS violations
FROM shipments
WHERE (ndr_reason IS NOT NULL) <> ndr_raised_flag;

\echo '--- Check: delivered-first-attempt never has an NDR (expect 0) ---'
SELECT count(*) AS violations
FROM shipments
WHERE delivery_attempts = 1 AND ndr_raised_flag;

\echo '--- Check: prior RTO count never exceeds prior orders (expect 0) ---'
SELECT count(*) AS violations
FROM shipments
WHERE buyer_prior_rto_count > buyer_prior_orders;

\echo '--- Check: RTO cost is zero for non-RTO shipments (expect 0) ---'
SELECT count(*) AS violations
FROM shipments
WHERE final_status <> 'RTO' AND rto_cost_inr <> 0;

\echo '--- Check: no orphan foreign keys (expect 0 each) ---'
SELECT
    (SELECT count(*) FROM shipments s LEFT JOIN sellers  d ON s.seller_id = d.seller_id WHERE d.seller_id IS NULL) AS orphan_sellers,
    (SELECT count(*) FROM shipments s LEFT JOIN buyers   b ON s.buyer_id  = b.buyer_id  WHERE b.buyer_id  IS NULL) AS orphan_buyers,
    (SELECT count(*) FROM shipments s LEFT JOIN pincodes p ON s.pincode   = p.pincode   WHERE p.pincode   IS NULL) AS orphan_pincodes;
