-- ============================================================================
-- 01_schema.sql
-- Shiprocket RTO Analysis -- PostgreSQL schema
--
-- Run order: 01_schema.sql -> 02_load.sql -> 03_funnel.sql -> ...
-- Tested on PostgreSQL 16.
-- ============================================================================

DROP TABLE IF EXISTS shipments CASCADE;
DROP TABLE IF EXISTS sellers CASCADE;
DROP TABLE IF EXISTS buyers CASCADE;
DROP TABLE IF EXISTS pincodes CASCADE;

-- ----------------------------------------------------------------------------
-- Dimension: sellers (Shiprocket's paying customer)
-- ----------------------------------------------------------------------------
CREATE TABLE sellers (
    seller_id          INTEGER PRIMARY KEY,
    seller_name        TEXT        NOT NULL,
    primary_category   TEXT        NOT NULL,
    plan_tier          TEXT        NOT NULL
                       CHECK (plan_tier IN ('Starter', 'Growth', 'Enterprise')),
    ops_maturity_score NUMERIC(6,4) NOT NULL
                       CHECK (ops_maturity_score BETWEEN 0 AND 1)
);

-- ----------------------------------------------------------------------------
-- Dimension: destination pincodes
-- ----------------------------------------------------------------------------
CREATE TABLE pincodes (
    pincode              INTEGER PRIMARY KEY,
    city_tier            TEXT NOT NULL
                         CHECK (city_tier IN ('Tier 1', 'Tier 2', 'Tier 3')),
    -- Higher = harder to deliver into. Latent in the simulation; in production
    -- this would be a modelled score from historical delivery outcomes.
    serviceability_index NUMERIC(8,4) NOT NULL
);

-- ----------------------------------------------------------------------------
-- Dimension: buyers (end consumers)
-- ----------------------------------------------------------------------------
CREATE TABLE buyers (
    buyer_id           INTEGER PRIMARY KEY,
    buyer_pincode      INTEGER NOT NULL REFERENCES pincodes (pincode),
    phone_reachability NUMERIC(6,4) NOT NULL
                       CHECK (phone_reachability BETWEEN 0 AND 1)
);

-- ----------------------------------------------------------------------------
-- Fact: shipments. One row per shipment.
-- ----------------------------------------------------------------------------
CREATE TABLE shipments (
    shipment_id                  TEXT PRIMARY KEY,
    seller_id                    INTEGER NOT NULL REFERENCES sellers (seller_id),
    buyer_id                     INTEGER NOT NULL REFERENCES buyers (buyer_id),

    order_date                   DATE NOT NULL,
    closed_date                  DATE NOT NULL,

    category                     TEXT NOT NULL,
    seller_plan_tier             TEXT NOT NULL,
    pincode                      INTEGER NOT NULL REFERENCES pincodes (pincode),
    city_tier                    TEXT NOT NULL,
    courier_partner              TEXT NOT NULL,

    payment_mode                 TEXT NOT NULL
                                 CHECK (payment_mode IN ('COD', 'Prepaid')),
    order_value_inr              INTEGER NOT NULL CHECK (order_value_inr > 0),
    freight_cost_inr             NUMERIC(10,2) NOT NULL,
    cod_fee_inr                  NUMERIC(10,2) NOT NULL,
    working_capital_cost_inr     NUMERIC(10,2) NOT NULL,
    -- Direct logistics cost of a failed delivery. Zero for delivered shipments.
    -- Excludes wasted customer-acquisition cost by design.
    rto_cost_inr                 NUMERIC(10,2) NOT NULL,

    -- Signals observable at or before dispatch. These are the only columns the
    -- risk model is allowed to use.
    address_complete_flag        BOOLEAN NOT NULL,
    buyer_phone_reachability     NUMERIC(6,4) NOT NULL,
    buyer_prior_orders           INTEGER NOT NULL CHECK (buyer_prior_orders >= 0),
    buyer_prior_rto_count        INTEGER NOT NULL CHECK (buyer_prior_rto_count >= 0),
    pincode_serviceability_index NUMERIC(8,4) NOT NULL,
    seller_ops_maturity_score    NUMERIC(6,4) NOT NULL,

    -- Outcomes
    delivery_attempts            SMALLINT NOT NULL,
    ndr_raised_flag              BOOLEAN NOT NULL,
    ndr_reason                   TEXT,
    ndr_response_hours           NUMERIC(10,2),
    final_status                 TEXT NOT NULL
                                 CHECK (final_status IN ('Delivered', 'RTO', 'Pickup Failed')),
    is_festive_window            BOOLEAN NOT NULL,

    -- Integrity rules that encode the business logic of the funnel
    CONSTRAINT chk_prior_rto_le_orders
        CHECK (buyer_prior_rto_count <= buyer_prior_orders),
    CONSTRAINT chk_ndr_reason_present
        CHECK ((ndr_raised_flag AND ndr_reason IS NOT NULL)
            OR (NOT ndr_raised_flag AND ndr_reason IS NULL)),
    CONSTRAINT chk_rto_implies_ndr
        CHECK (final_status <> 'RTO' OR ndr_raised_flag),
    CONSTRAINT chk_closed_after_order
        CHECK (closed_date >= order_date)
);

-- ----------------------------------------------------------------------------
-- Indexes sized for the analysis queries that follow
-- ----------------------------------------------------------------------------
CREATE INDEX idx_ship_status      ON shipments (final_status);
CREATE INDEX idx_ship_mode_status ON shipments (payment_mode, final_status);
CREATE INDEX idx_ship_order_date  ON shipments (order_date);
CREATE INDEX idx_ship_seller      ON shipments (seller_id);
CREATE INDEX idx_ship_pincode     ON shipments (pincode);
CREATE INDEX idx_ship_category    ON shipments (category);
CREATE INDEX idx_ship_ndr         ON shipments (ndr_raised_flag) WHERE ndr_raised_flag;
