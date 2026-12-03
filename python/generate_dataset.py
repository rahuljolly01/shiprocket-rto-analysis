"""
generate_dataset.py
===================
Builds a SIMULATED shipment-level dataset for the Shiprocket RTO analysis.

IMPORTANT — READ THIS FIRST
---------------------------
This dataset is synthetic. Shiprocket does not publish shipment-level data, and
no public dataset of Indian COD shipments exists. Every parameter below is
calibrated to a PUBLISHED benchmark, and each one is cited in
docs/data_calibration.md and in the project report.

The dataset is therefore useful for two honest purposes:
  1. Demonstrating the analytical method end to end (SQL, funnel, segmentation,
     risk scoring, experiment sizing, dashboard).
  2. Sizing the commercial opportunity using published rates.

It is NOT evidence about Shiprocket's actual RTO performance, and the report
says so plainly.

Generative design
-----------------
Outcomes are not drawn from flat probabilities. Each buyer, pincode and order
carries latent attributes, and the funnel outcome is drawn from a logistic
model over those attributes. This means:
  - drivers interact (COD x high AOV x poor address compounds),
  - a risk model trained on observable columns genuinely has to recover signal,
  - the economic optimisation has a real answer rather than a planted one.

Author: Rahul Jolly
"""

import numpy as np
import pandas as pd

RNG = np.random.default_rng(20261203)

# ----------------------------------------------------------------------------
# 1. SIMULATION SCALE
# ----------------------------------------------------------------------------
N_SHIPMENTS = 180_000
N_SELLERS = 850
N_BUYERS = 72_000
N_PINCODES = 420
START_DATE = pd.Timestamp("2026-04-01")
END_DATE = pd.Timestamp("2026-09-30")   # mirrors Shiprocket Q1-Q2 FY27

# ----------------------------------------------------------------------------
# 2. CALIBRATION TARGETS  (sources in docs/data_calibration.md)
# ----------------------------------------------------------------------------
TARGET_COD_SHARE = 0.64        # 60-65% of Indian e-commerce orders are COD
TARGET_FADSR = 0.716           # first-attempt delivery success rate, blended
RTO_COST_PER_SHIPMENT = 340.0  # ClickPost-style model: ~Rs 350 on a Rs 1,200 order
INTERVENTION_COST = 2.49       # Shiprocket Engage list price per order

# Category-level RTO targets.
#
# A NOTE ON CONFLICTING SOURCES -- this matters and is discussed in the report.
# The widely-circulated category table (getlokally, 2025-26) puts prepaid RTO
# for fashion at 8-15%. That conflicts with every aggregate measurement:
# Qikink's 416,887-shipment dataset reports 1.5% prepaid RTO, Razorpay reports
# 2-3%, ClickPost 2-5.28%. The category table is almost certainly measuring
# TOTAL RETURNS (including customer-initiated size/fit returns, which are huge
# in fashion) rather than return-to-origin, which is a failed delivery.
#
# Decision taken: use the category table for the RELATIVE ordering, but anchor
# the absolute prepaid level to the aggregate sources. COD targets sit in the
# upper-middle of each published category band.
CATEGORY_RTO_TARGETS = {
    # category                  COD     Prepaid
    "Fashion & Apparel":       (0.420,  0.055),
    "Footwear":                (0.370,  0.050),
    "Jewellery & Imitation":   (0.320,  0.042),
    "Home & Furnishings":      (0.280,  0.036),
    "Fitness & Sports":        (0.240,  0.032),
    "Electronics Accessories": (0.200,  0.026),
    "Beauty & Personal Care":  (0.170,  0.024),
    "FMCG / Packaged Food":    (0.130,  0.016),
}


def solve_intercept(base_logit, eligible, target_rate, lo=-12.0, hi=12.0, iters=60):
    """Bisection-solve an added intercept so mean sigmoid over `eligible` hits target.

    Used instead of post-hoc reclassification so the calibrated dataset keeps a
    single coherent generative model: every shipment's outcome still comes from
    its own attributes, only the baseline level is shifted.
    """
    if eligible.sum() == 0:
        return 0.0
    z = base_logit[eligible]
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        rate = np.mean(1.0 / (1.0 + np.exp(-(z + mid))))
        if rate < target_rate:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0

# ----------------------------------------------------------------------------
# 3. REFERENCE DIMENSIONS
# ----------------------------------------------------------------------------
# Category mix and relative RTO pressure. Ordering of categories by RTO risk
# follows published category benchmarks (fashion/footwear highest, FMCG lowest).
CATEGORIES = [
    # name,                 share, aov_mean, aov_sd, rto_logit_shift
    ("Fashion & Apparel",   0.265,  1_100,     520,   0.62),
    ("Footwear",            0.092,  1_400,     610,   0.55),
    ("Jewellery & Imitation", 0.078,   850,     430,   0.34),
    ("Home & Furnishings",  0.104,  1_650,     780,   0.12),
    ("Fitness & Sports",    0.061,  1_900,     900,   0.02),
    ("Electronics Accessories", 0.158,  950,    470,  -0.18),
    ("Beauty & Personal Care", 0.142,   750,    360,  -0.34),
    ("FMCG / Packaged Food", 0.100,   520,     240,  -0.72),
]

# City tier mix. Tier 2/3 carried ~62% of shipments in FY2025 (Redseer).
TIERS = [
    ("Tier 1", 0.380, -0.22),
    ("Tier 2", 0.337,  0.10),
    ("Tier 3", 0.283,  0.34),
]

COURIERS = [
    ("Delhivery",   0.247, -0.06),
    ("Ekart",       0.191,  0.05),
    ("Bluedart",    0.129, -0.19),
    ("XpressBees",  0.158,  0.03),
    ("DTDC",        0.104,  0.11),
    ("Ecom Express",0.113,  0.02),
    ("Shadowfax",   0.058,  0.09),
]

NDR_REASONS = [
    "Customer unavailable",
    "Address incomplete or not found",
    "Customer refused delivery",
    "Customer asked to reschedule",
    "Phone unreachable",
    "COD amount not ready",
]


def weighted_pick(spec, size):
    """Pick from a list of (name, share, effect) tuples. Returns names + effects."""
    names = [s[0] for s in spec]
    shares = np.array([s[1] for s in spec], dtype=float)
    shares = shares / shares.sum()
    effects = {s[0]: s[2] for s in spec}
    drawn = RNG.choice(names, size=size, p=shares)
    return drawn, np.array([effects[d] for d in drawn])


# ----------------------------------------------------------------------------
# 4. SELLERS
# ----------------------------------------------------------------------------
# Shiprocket's revenue is highly concentrated: ~4.7% of merchants produced ~89%
# of FY26 revenue. Shipment volume per seller is therefore heavy-tailed.
seller_ids = np.arange(1, N_SELLERS + 1)
seller_volume_weight = RNG.pareto(1.15, N_SELLERS) + 0.25
seller_volume_weight = seller_volume_weight / seller_volume_weight.sum()

seller_cat, _ = weighted_pick(CATEGORIES, N_SELLERS)

seller_plan = np.where(
    seller_volume_weight > np.quantile(seller_volume_weight, 0.953), "Enterprise",
    np.where(seller_volume_weight > np.quantile(seller_volume_weight, 0.78), "Growth", "Starter")
)

# Seller operational maturity drives address hygiene and NDR response speed.
# It is correlated with seller size, because larger sellers can afford a
# dedicated operations team while the long tail cannot. The correlation is
# deliberately loose -- some small sellers run tight operations and some large
# ones do not, which is what makes maturity worth measuring separately from plan.
_size_rank = seller_volume_weight.argsort().argsort() / (N_SELLERS - 1)
seller_maturity = np.clip(
    0.26 + 0.42 * _size_rank + RNG.normal(0, 0.14, N_SELLERS), 0.02, 0.98
)

sellers = pd.DataFrame({
    "seller_id": seller_ids,
    "seller_name": [f"SELLER_{i:04d}" for i in seller_ids],
    "primary_category": seller_cat,
    "plan_tier": seller_plan,
    "ops_maturity_score": np.round(seller_maturity, 4),
})

# ----------------------------------------------------------------------------
# 5. PINCODES
# ----------------------------------------------------------------------------
pin_codes = RNG.choice(np.arange(110001, 860000), size=N_PINCODES, replace=False)
pin_tier, pin_tier_effect = weighted_pick(TIERS, N_PINCODES)
# Latent serviceability: how hard this pincode is to deliver into. Correlated
# with tier but with real within-tier spread -- this is what makes a pincode
# blocklist a better idea than a tier blocklist.
pin_serviceability = np.clip(
    RNG.normal(0.0, 1.0, N_PINCODES) * 0.62 + pin_tier_effect * 2.1, -2.6, 2.9
)
# Shipment weight per pincode is heavy-tailed (a few metro pincodes dominate),
# but normalised WITHIN tier so the realised tier mix matches the published
# split: Tier 2/3 carried ~62% of Indian e-commerce shipments in FY2025.
pin_weight = RNG.pareto(1.5, N_PINCODES) + 0.4
_tier_target = {t[0]: t[1] for t in TIERS}
for _t, _share in _tier_target.items():
    _m = pin_tier == _t
    pin_weight[_m] = pin_weight[_m] / pin_weight[_m].sum() * _share
pin_weight = pin_weight / pin_weight.sum()

pincodes = pd.DataFrame({
    "pincode": pin_codes,
    "city_tier": pin_tier,
    "serviceability_index": np.round(pin_serviceability, 4),
})

# ----------------------------------------------------------------------------
# 6. BUYERS
# ----------------------------------------------------------------------------
buyer_ids = np.arange(1, N_BUYERS + 1)
# Latent buyer intent quality -- the single strongest unobserved driver.
buyer_intent = RNG.normal(0.0, 1.0, N_BUYERS)
# Shopping FREQUENCY is a separate trait from RELIABILITY. Conflating them is a
# modelling error: it would make every frequent shopper look risky (because
# frequent shoppers accumulate more RTOs in absolute terms) and every first-time
# buyer look safe, which is the opposite of how risk actually behaves.
# Keeping them independent means buyer history carries the right signal:
#   no history            -> unknown, near base rate
#   history, zero RTOs    -> genuinely low risk
#   history, several RTOs  -> genuinely high risk
buyer_frequency = RNG.normal(0.0, 1.0, N_BUYERS)
# Phone reachability, partly independent of intent.
buyer_reachable = np.clip(RNG.beta(5.0, 2.2, N_BUYERS) + buyer_intent * 0.045, 0.02, 0.99)
buyer_home_pin = RNG.choice(pin_codes, size=N_BUYERS, p=pin_weight)
buyer_activity = RNG.pareto(1.8, N_BUYERS) + 0.3
buyer_activity = buyer_activity / buyer_activity.sum()

buyers = pd.DataFrame({
    "buyer_id": buyer_ids,
    "buyer_pincode": buyer_home_pin,
    "phone_reachability": np.round(buyer_reachable, 4),
})

# ----------------------------------------------------------------------------
# 7. SHIPMENTS
# ----------------------------------------------------------------------------
n = N_SHIPMENTS
s_seller = RNG.choice(seller_ids, size=n, p=seller_volume_weight)
s_buyer = RNG.choice(buyer_ids, size=n, p=buyer_activity)

sel = sellers.set_index("seller_id")
s_category = sel.loc[s_seller, "primary_category"].to_numpy()
s_plan = sel.loc[s_seller, "plan_tier"].to_numpy()
s_maturity = sel.loc[s_seller, "ops_maturity_score"].to_numpy()

buy = buyers.set_index("buyer_id")
s_pincode = buy.loc[s_buyer, "buyer_pincode"].to_numpy()
s_reach = buy.loc[s_buyer, "phone_reachability"].to_numpy()
s_intent = buyer_intent[s_buyer - 1]

pin = pincodes.set_index("pincode")
s_tier = pin.loc[s_pincode, "city_tier"].to_numpy()
s_service = pin.loc[s_pincode, "serviceability_index"].to_numpy()

cat_shift = {c[0]: c[4] for c in CATEGORIES}
cat_aov_mean = {c[0]: c[2] for c in CATEGORIES}
cat_aov_sd = {c[0]: c[3] for c in CATEGORIES}
s_cat_shift = np.array([cat_shift[c] for c in s_category])

# Order value: lognormal-ish around the category mean.
aov_mu = np.array([cat_aov_mean[c] for c in s_category])
aov_sd = np.array([cat_aov_sd[c] for c in s_category])
sigma = np.sqrt(np.log(1 + (aov_sd / aov_mu) ** 2))
mu = np.log(aov_mu) - 0.5 * sigma ** 2
s_value = np.round(np.exp(RNG.normal(mu, sigma)), 0)
s_value = np.clip(s_value, 149, 24_999)

# Payment mode. Higher-value orders skew slightly MORE to COD in India
# (buyers hedge risk on bigger baskets), and tier 3 skews to COD.
cod_logit = (
    0.58
    + 0.19 * (np.log(s_value) - np.log(1000))
    + np.where(s_tier == "Tier 3", 0.33, np.where(s_tier == "Tier 2", 0.14, -0.22))
    - 0.25 * s_intent
)
s_is_cod = RNG.random(n) < 1 / (1 + np.exp(-cod_logit))
# Trim to the published 60-65% COD share.
cur = s_is_cod.mean()
if cur > TARGET_COD_SHARE:
    flip = np.where(s_is_cod)[0]
    k = int((cur - TARGET_COD_SHARE) * n)
    s_is_cod[RNG.choice(flip, size=k, replace=False)] = False

# Address quality: seller ops maturity + noise. Independent of buyer intent.
s_addr_quality = np.clip(RNG.normal(0.0, 1.0, n) * 0.78 + (s_maturity - 0.42) * 1.55, -3.0, 3.0)
s_addr_complete = (s_addr_quality > -0.72)   # observable flag a seller can see

# Buyer RTO history, observable at order time.
# Prior ORDER COUNT comes from shopping frequency; prior RTO RATE comes from
# intent. The two are independent, so the observable history is informative
# about reliability without being contaminated by how often someone shops.
hist_lambda = np.exp(-0.15 + 0.70 * buyer_frequency[s_buyer - 1])
s_prior_orders = RNG.poisson(np.clip(hist_lambda * 2.4, 0.03, 16))
prior_rto_rate = np.clip(1 / (1 + np.exp(-(-1.05 - 1.15 * s_intent))), 0.0, 0.95)
s_prior_rto = RNG.binomial(np.maximum(s_prior_orders, 0), prior_rto_rate)

# Order dates with mild festive lift in Sept (pre-Diwali build-up).
span = (END_DATE - START_DATE).days
day_offset = RNG.integers(0, span + 1, n)
s_order_date = pd.DatetimeIndex(START_DATE + pd.to_timedelta(day_offset, unit="D"))
festive = np.asarray(s_order_date >= pd.Timestamp("2026-09-05"))

s_courier, s_courier_effect = weighted_pick(COURIERS, n)
tier_eff_map = {t[0]: t[2] for t in TIERS}
s_tier_effect = np.array([tier_eff_map[t] for t in s_tier])

# ----------------------------------------------------------------------------
# 8. FUNNEL OUTCOMES  (logistic models over the latent attributes)
# ----------------------------------------------------------------------------
# Stage A: pickup. Mostly a seller-side operational issue.
pickup_fail_logit = -3.85 - 1.35 * s_maturity + 0.42 * festive
picked_up = RNG.random(n) >= 1 / (1 + np.exp(-pickup_fail_logit))

# Stage B: first delivery attempt. Intercept solved so blended FADSR = 71.6%.
first_attempt_logit = (
    - 0.95 * s_is_cod
    - 0.52 * s_service
    + 0.44 * s_addr_quality      # higher address quality -> MORE likely to land
    + 0.62 * s_intent
    + 1.05 * (s_reach - 0.70)
    - 0.80 * s_cat_shift
    - 0.26 * s_tier_effect
    - 0.55 * s_courier_effect
    - 0.17 * (np.log(s_value) - np.log(1000))
    - 0.33 * festive
    # Mature sellers choose couriers better, label correctly and pack properly,
    # which lifts first-attempt success independently of address quality.
    + 0.55 * (s_maturity - 0.45)
)
_b0_first = solve_intercept(first_attempt_logit, picked_up, TARGET_FADSR)
first_attempt_logit = first_attempt_logit + _b0_first
p_first = 1 / (1 + np.exp(-first_attempt_logit))
delivered_first = picked_up & (RNG.random(n) < p_first)

# Stage C: NDR raised for everything picked up but not delivered first time.
ndr_raised = picked_up & ~delivered_first

# NDR reason, driven by which latent factor was worst for that shipment.
reason_scores = np.vstack([
    1.10 - 1.25 * s_reach + 0.30 * s_tier_effect,              # customer unavailable
    -0.35 - 1.05 * s_addr_quality,                              # address incomplete
    -0.55 - 0.85 * s_intent + 0.70 * s_is_cod
        + 0.34 * (np.log(s_value) - np.log(1000)),              # refused
    -0.30 - 0.42 * s_intent + 0.18 * s_tier_effect,             # reschedule
    0.25 - 1.55 * s_reach,                                      # phone unreachable
    -1.25 + 0.95 * s_is_cod
        + 0.40 * (np.log(s_value) - np.log(1000)),              # COD not ready
]).T
reason_scores += RNG.gumbel(0, 1.0, reason_scores.shape)
s_ndr_reason = np.array(NDR_REASONS, dtype=object)[reason_scores.argmax(axis=1)]
s_ndr_reason = np.where(ndr_raised, s_ndr_reason, None)

# Stage D: seller NDR response latency (hours). Mature sellers respond faster.
resp_mu = np.exp(2.40 - 1.05 * s_maturity + 0.22 * festive)
s_ndr_response_hrs = np.where(ndr_raised, np.round(RNG.gamma(2.0, resp_mu / 2.0), 2), np.nan)

# Stage E: NDR resolution. Published evidence: contact inside ~15 min gives ~44%
# reattempt conversion, beyond 4 hours it falls under 14%; reaching the buyer
# before the 2nd attempt gives 60-70%.
resp_for_calc = np.nan_to_num(s_ndr_response_hrs, nan=999.0)
resolve_logit = (
    - 0.58 * np.log1p(resp_for_calc)
    + 0.72 * s_intent
    + 1.35 * (s_reach - 0.70)
    - 0.62 * s_is_cod
    - 0.40 * s_service
    + 0.35 * s_addr_quality      # a good address is easier to recover on retry
    + np.where(s_ndr_reason == "Customer asked to reschedule", 0.95, 0.0)
    + np.where(s_ndr_reason == "Customer refused delivery", -1.65, 0.0)
    + np.where(s_ndr_reason == "Address incomplete or not found", -0.30, 0.0)
)

# Solve a separate resolution intercept per (payment_mode, category) cell so the
# final RTO rate in each cell lands on its published target. Because
#     RTO_rate = NDR_rate * (1 - resolution_rate),
# the required resolution rate follows directly from the observed NDR rate.
_calib_rows = []
for _cat, (_cod_t, _pre_t) in CATEGORY_RTO_TARGETS.items():
    for _is_cod, _target in ((True, _cod_t), (False, _pre_t)):
        cell = picked_up & (s_category == _cat) & (s_is_cod == _is_cod)
        cell_ndr = cell & ndr_raised
        if cell.sum() == 0 or cell_ndr.sum() == 0:
            continue
        ndr_rate = cell_ndr.sum() / cell.sum()
        if ndr_rate <= _target:
            # Infeasible: cannot reach the target RTO rate even with zero
            # resolution. Record it rather than silently distorting the data.
            need_res = 0.0
            _calib_rows.append((_cat, "COD" if _is_cod else "Prepaid",
                                ndr_rate, _target, np.nan, "INFEASIBLE"))
        else:
            need_res = 1.0 - (_target / ndr_rate)
            _calib_rows.append((_cat, "COD" if _is_cod else "Prepaid",
                                ndr_rate, _target, need_res, "ok"))
        b0 = solve_intercept(resolve_logit, cell_ndr, need_res)
        resolve_logit = resolve_logit + b0 * cell_ndr

resolved = ndr_raised & (RNG.random(n) < 1 / (1 + np.exp(-resolve_logit)))

s_attempts = np.where(delivered_first, 1, np.where(ndr_raised & resolved, 2, np.where(ndr_raised, 3, 0)))

# Final status
status = np.full(n, "Delivered", dtype=object)
status[~picked_up] = "Pickup Failed"
status[ndr_raised & ~resolved] = "RTO"

# Transit days and RTO return leg
transit = np.round(
    np.clip(RNG.gamma(3.2, 0.95, n) + 1.0 + 1.9 * (s_tier == "Tier 3") + 1.0 * (s_tier == "Tier 2"), 1, 22), 0
)
delivered_date = s_order_date + pd.to_timedelta(transit, unit="D")
rto_extra = np.round(np.clip(RNG.gamma(3.0, 1.45, n) + 2.0, 2, 26), 0)
closed_date = np.where(status == "RTO",
                       (s_order_date + pd.to_timedelta(transit + rto_extra, unit="D")).to_numpy(),
                       delivered_date.to_numpy())

# ----------------------------------------------------------------------------
# COST MODEL
# ----------------------------------------------------------------------------
# Layered deliberately, because published "cost of an RTO" figures bundle very
# different things and quoting one number hides that.
#
#   freight_cost_inr  forward leg only. GoKwik puts one-way delivery at ~Rs 85.
#   rto_cost_inr      DIRECT logistics cost of a failed delivery to the seller:
#                     wasted forward leg + reverse leg + packaging + handling
#                     + (for COD) the wasted cash-collection attempt.
#
# This deliberately EXCLUDES wasted customer-acquisition cost. Published
# all-in figures of Rs 300-850 per RTO include CAC, which is a marketing cost
# and not something a logistics platform controls. The report adds CAC as a
# separate layer so the reader can see which number is which.
PACKAGING_COST = 15.0        # GoKwik
HANDLING_COST = 25.0         # inbound QC, restocking, reconciliation
COD_COLLECTION_COST = 30.0   # GoKwik: cash collection cost per COD order

freight = np.round(
    58 + 0.018 * np.minimum(s_value, 6000)
    + 22 * (s_tier == "Tier 3") + 11 * (s_tier == "Tier 2"), 2
)
cod_fee = np.where(s_is_cod, np.round(np.maximum(25, 0.0125 * s_value), 2), 0.0)

# Working capital drag: cash locked up for the full round trip, 1.5% per month.
wc_days = np.where(status == "RTO", transit + rto_extra, transit)
wc_cost = np.round(s_value * 0.015 * (wc_days / 30.0), 2)

rto_cost = np.where(
    status == "RTO",
    np.round(
        freight                                  # forward leg, wasted
        + freight * 0.88                         # reverse leg
        + PACKAGING_COST
        + HANDLING_COST
        + np.where(s_is_cod, COD_COLLECTION_COST, 0.0)
        + wc_cost,
        2,
    ),
    0.0,
)

shipments = pd.DataFrame({
    "shipment_id": [f"SR{i:08d}" for i in range(1, n + 1)],
    "seller_id": s_seller,
    "buyer_id": s_buyer,
    "order_date": s_order_date,
    "closed_date": pd.to_datetime(closed_date),
    "category": s_category,
    "seller_plan_tier": s_plan,
    "pincode": s_pincode,
    "city_tier": s_tier,
    "courier_partner": s_courier,
    "payment_mode": np.where(s_is_cod, "COD", "Prepaid"),
    "order_value_inr": s_value.astype(int),
    "freight_cost_inr": freight,
    "cod_fee_inr": cod_fee,
    "working_capital_cost_inr": wc_cost,
    "rto_cost_inr": rto_cost,
    "address_complete_flag": s_addr_complete,
    "buyer_phone_reachability": np.round(s_reach, 4),
    "buyer_prior_orders": s_prior_orders.astype(int),
    "buyer_prior_rto_count": s_prior_rto.astype(int),
    "pincode_serviceability_index": np.round(s_service, 4),
    "seller_ops_maturity_score": np.round(s_maturity, 4),
    "delivery_attempts": s_attempts.astype(int),
    "ndr_raised_flag": ndr_raised,
    "ndr_reason": s_ndr_reason,
    "ndr_response_hours": np.round(s_ndr_response_hrs, 2),
    "final_status": status,
    "is_festive_window": festive,
})

# ----------------------------------------------------------------------------
# 9. WRITE OUT
# ----------------------------------------------------------------------------
shipments.to_csv("../data/shipments.csv", index=False)
sellers.to_csv("../data/sellers.csv", index=False)
buyers.to_csv("../data/buyers.csv", index=False)
pincodes.to_csv("../data/pincodes.csv", index=False)

# ----------------------------------------------------------------------------
# 10. CALIBRATION CHECK -- printed so it can be pasted into the report
# ----------------------------------------------------------------------------
tot = len(shipments)
cod = shipments[shipments.payment_mode == "COD"]
pre = shipments[shipments.payment_mode == "Prepaid"]
picked = shipments[shipments.final_status != "Pickup Failed"]

print("=" * 66)
print("CALIBRATION CHECK  (simulated vs published benchmark)")
print("=" * 66)
print(f"Shipments                      {tot:>12,}")
print(f"Sellers / buyers / pincodes    {N_SELLERS:,} / {N_BUYERS:,} / {N_PINCODES:,}")
print(f"Date range                     {shipments.order_date.min().date()} to {shipments.order_date.max().date()}")
print("-" * 66)
print(f"COD share of orders            {len(cod)/tot:>11.1%}   target 60-65%")
print(f"COD RTO rate                   {(cod.final_status=='RTO').mean():>11.1%}   target 25-30%")
print(f"Prepaid RTO rate               {(pre.final_status=='RTO').mean():>11.1%}   target 1.5-5.3%")
print(f"Blended RTO rate               {(shipments.final_status=='RTO').mean():>11.1%}   see note below")
print(f"First-attempt success (FADSR)  {(picked.delivery_attempts==1).mean():>11.1%}   target 71.6%")
print(f"NDR rate (of picked up)        {picked.ndr_raised_flag.mean():>11.1%}")
print(f"NDR resolution rate            {(picked[picked.ndr_raised_flag].final_status=='Delivered').mean():>11.1%}   target 30-40%")
print(f"Pickup failure rate            {(shipments.final_status=='Pickup Failed').mean():>11.1%}")
print("-" * 66)
rto_n = (shipments.final_status == "RTO").sum()
rto_rows = shipments[shipments.final_status == "RTO"]
print(f"RTO shipments                  {rto_n:>12,}")
print(f"Mean direct cost per RTO       Rs {rto_rows.rto_cost_inr.mean():>11,.0f}   excl. CAC")
print(f"  + wasted CAC at Rs 500       Rs {rto_rows.rto_cost_inr.mean()+500:>11,.0f}   target band 300-850")
print(f"Total direct RTO cost          Rs {shipments.rto_cost_inr.sum():>11,.0f}")
print(f"GMV not realised               Rs {rto_rows.order_value_inr.sum():>11,.0f}")
print(f"Mean AOV                       Rs {shipments.order_value_inr.mean():>11,.0f}")
print("=" * 66)
print("\nPer-cell calibration feasibility:")
_cal = pd.DataFrame(_calib_rows, columns=["category", "mode", "ndr_rate", "target_rto",
                                          "required_resolution", "status"])
print(_cal.to_string(index=False, float_format=lambda v: f"{v:.3f}"))

print("\nRTO rate by category, achieved vs target:")
_chk = []
for _cat, (_cod_t, _pre_t) in CATEGORY_RTO_TARGETS.items():
    c = cod[cod.category == _cat]
    p = pre[pre.category == _cat]
    _chk.append((_cat,
                 (c.final_status == "RTO").mean(), _cod_t,
                 (p.final_status == "RTO").mean(), _pre_t))
print(pd.DataFrame(_chk, columns=["category", "cod_actual", "cod_target",
                                  "prepaid_actual", "prepaid_target"])
      .to_string(index=False, float_format=lambda v: f"{v:.3f}"))

print("""
NOTE ON THE BLENDED RATE
------------------------
The blended rate above is an arithmetic consequence of the COD share and the
two payment-mode rates, all of which sit inside their published bands. It lands
slightly BELOW the commonly-cited 20-25% blended benchmark. That gap is real
and not a calibration error: the aggregate blended figure circulating in the
market implies either a higher COD share or a higher COD RTO rate than the
component benchmarks support. This is discussed in the report.""")
