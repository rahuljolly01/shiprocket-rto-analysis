"""
experiment_design.py
====================
Sizes the A/B test for the pre-dispatch intervention, and scales the economics
to Shiprocket's disclosed platform volume.

Two things are sized, because they need different sample sizes and the larger
one governs:
  1. the PRIMARY metric -- RTO rate, where a relative cut of ~25% is expected
  2. the GUARDRAIL metric -- pre-dispatch cancellation, where the effect is
     small and the test needs to detect it reliably enough to trust the rollout

The guardrail almost always needs the larger sample. Sizing on the primary
metric alone is a standard mistake: the test reaches significance on the
headline number while remaining underpowered on the thing that could make the
feature net-negative.

Author: Rahul Jolly
"""

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import create_engine

engine = create_engine("postgresql+psycopg2://rto_user:rto_pass@localhost:5432/shiprocket_rto")

ALPHA = 0.05
POWER = 0.80


def sample_size_two_proportions(p1, p2, alpha=ALPHA, power=POWER, ratio=1.0):
    """Per-arm sample size for a two-sided test of two proportions.

    Uses the standard normal approximation with a pooled-variance term, which
    is accurate at these proportions and sample sizes.
    """
    z_a = stats.norm.ppf(1 - alpha / 2)
    z_b = stats.norm.ppf(power)
    p_bar = (p1 + ratio * p2) / (1 + ratio)
    num = (z_a * np.sqrt(p_bar * (1 - p_bar) * (1 + 1 / ratio))
           + z_b * np.sqrt(p1 * (1 - p1) + p2 * (1 - p2) / ratio)) ** 2
    return int(np.ceil(num / (p1 - p2) ** 2))


# ----------------------------------------------------------------------------
# 1. BASELINES FROM THE DATA
# ----------------------------------------------------------------------------
# The eligible population is the rule actually being SHIPPED, which is Tier 1:
# every COD order. It is deliberately NOT the decile-6-and-above optimum.
# Testing a population you are not going to ship to is a common and quiet error:
# the effect size and the cancellation rate both vary with risk, so a test run
# on a higher-risk slice overstates both for the rule you actually deploy.
baseline = pd.read_sql("""
    SELECT
        count(*)                                           AS shipments,
        AVG((s.final_status = 'RTO')::INT)                 AS rto_rate,
        AVG(s.order_value_inr)                             AS aov,
        AVG(r.p_rto)                                       AS avg_p_rto
    FROM shipment_risk_scores r
    JOIN shipments s ON s.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample AND s.payment_mode = 'COD'
""", engine).iloc[0]

daily = pd.read_sql("""
    SELECT count(*) / COUNT(DISTINCT s.order_date)::NUMERIC AS shipments_per_day
    FROM shipment_risk_scores r
    JOIN shipments s ON s.shipment_id = r.shipment_id
    WHERE r.is_out_of_sample AND s.payment_mode = 'COD'
""", engine).iloc[0, 0]

# Outcome maturation, computed rather than assumed, because the whole duration
# calculation rests on it.
mat = pd.read_sql("""
    SELECT
        percentile_disc(0.50) WITHIN GROUP (ORDER BY closed_date - order_date) AS p50,
        percentile_disc(0.95) WITHIN GROUP (ORDER BY closed_date - order_date) AS p95,
        MAX(closed_date - order_date)                                          AS max_days,
        count(*)                                                               AS n
    FROM shipments WHERE final_status = 'RTO'
""", engine).iloc[0]
MAT_P50, MAT_P95, MAT_MAX = int(mat["p50"]), int(mat["p95"]), int(mat["max_days"])

p_rto_control = float(baseline["rto_rate"])
aov = float(baseline["aov"])
per_day = float(daily)

print("=" * 74)
print("EXPERIMENT DESIGN -- Tier 1 pre-dispatch intervention, all COD orders")
print("=" * 74)
print(f"Eligible population        all COD orders (the Tier 1 rule as shipped)")
print(f"Baseline RTO rate          {p_rto_control:.1%}")
print(f"Eligible shipments per day {per_day:,.0f}  (in this simulated dataset)")
print(f"Mean order value           Rs {aov:,.0f}")
print(f"RTO closure lag            median {MAT_P50} d, p95 {MAT_P95} d, max {MAT_MAX} d  (n={int(mat['n']):,})")

# ----------------------------------------------------------------------------
# 2. PRIMARY METRIC -- RTO rate
# ----------------------------------------------------------------------------
print("\n" + "-" * 74)
print("PRIMARY METRIC: RTO rate (lower is better)")
print("-" * 74)
print(f"{'rel. cut':>9} {'treat rate':>11} {'abs. change':>12} {'n per arm':>11} {'days (50/50)':>13}")
rows = []
for rel in (0.10, 0.15, 0.20, 0.25, 0.35):
    p_treat = p_rto_control * (1 - rel)
    n = sample_size_two_proportions(p_rto_control, p_treat)
    days = 2 * n / per_day
    rows.append((rel, p_treat, n, days))
    print(f"{rel:>8.0%} {p_treat:>11.2%} {p_rto_control - p_treat:>11.2%}pp "
          f"{n:>11,} {days:>13.1f}")

# ----------------------------------------------------------------------------
# 3. GUARDRAIL METRIC -- pre-dispatch cancellation
# ----------------------------------------------------------------------------
# The control arm has no pre-dispatch confirmation step, so its induced
# cancellation rate is ~0. The economics break at roughly k = 5%, so the test
# must be able to rule out a cancellation rate at or above that level.
print("\n" + "-" * 74)
print("GUARDRAIL METRIC: pre-dispatch cancellation among would-deliver orders")
print("-" * 74)
print("Control arm has no confirmation step, so assume a 0.5% background rate.")
print(f"{'detect k of':>12} {'n per arm':>11} {'days (50/50)':>13}  note")
k_control = 0.005
guard_rows = []
for k in (0.01, 0.02, 0.03, 0.05, 0.08):
    n = sample_size_two_proportions(k, k_control)
    days = 2 * n / per_day
    note = "<- economics break near here" if abs(k - 0.05) < 1e-9 else ""
    guard_rows.append((k, n, days))
    print(f"{k:>12.1%} {n:>11,} {days:>13.1f}  {note}")

# ----------------------------------------------------------------------------
# 4. WHICH METRIC GOVERNS THE SIZE
# ----------------------------------------------------------------------------
n_primary = sample_size_two_proportions(p_rto_control, p_rto_control * 0.75)
n_guard = sample_size_two_proportions(0.02, k_control)
n_required = max(n_primary, n_guard)
days_required = 2 * n_required / per_day

# ----------------------------------------------------------------------------
# 3b. GUARDRAIL SIZED FOR PRECISION, NOT JUST FOR POWER
# ----------------------------------------------------------------------------
# Power sizing answers "can I reject k = 0?". That is the wrong question here.
# The economics showed the optimal targeting depth swings from 70% of volume to
# 30% as k moves from 0% to 8%, so what is needed is an ESTIMATE of k precise
# enough to choose a depth. That is a confidence-interval width requirement.
print("\n" + "-" * 74)
print("GUARDRAIL SIZED FOR PRECISION (95% CI half-width on k, assuming k ~ 2%)")
print("-" * 74)
K_ASSUMED = 0.02
z = stats.norm.ppf(0.975)
print(f"{'CI half-width':>14} {'n per arm':>11} {'days (50/50)':>13}  decision value")
precision_rows = []
for hw in (0.030, 0.020, 0.010, 0.005):
    n = int(np.ceil(z ** 2 * K_ASSUMED * (1 - K_ASSUMED) / hw ** 2))
    note = {0.030: "too wide to choose a depth",
            0.020: "still spans two depth choices",
            0.010: "enough to pick a depth",
            0.005: "more precision than the decision needs"}[hw]
    precision_rows.append((hw, n, 2 * n / per_day))
    print(f"{hw:>13.1%} {n:>11,} {2*n/per_day:>13.1f}  {note}")

n_precision = int(np.ceil(z ** 2 * K_ASSUMED * (1 - K_ASSUMED) / 0.010 ** 2))

# ----------------------------------------------------------------------------
# 4. WHICH REQUIREMENT GOVERNS, AND HOW LONG THE TEST ACTUALLY RUNS
# ----------------------------------------------------------------------------
n_required = max(n_primary, n_guard, n_precision)
enrol_days = 2 * n_required / per_day

# Outcome maturation. An RTO is not observable until the parcel comes back.
# Measured from the data above, not assumed.
MATURATION_P95_DAYS = MAT_P95
enrol_weeks = int(np.ceil(enrol_days / 7))
total_weeks = enrol_weeks + int(np.ceil(MATURATION_P95_DAYS / 7))

print("\n" + "=" * 74)
print("SIZING DECISION")
print("=" * 74)
print(f"Primary   (power to detect a 25% relative cut in RTO):   {n_primary:>8,} per arm")
print(f"Guardrail (power to detect k of 2.0% vs 0.5%):           {n_guard:>8,} per arm")
print(f"Guardrail (precision: 95% CI on k to within 1.0pp):      {n_precision:>8,} per arm")
print("-" * 74)
_gov = ("GUARDRAIL PRECISION" if n_precision >= max(n_primary, n_guard)
        else "GUARDRAIL POWER" if n_guard >= n_primary else "PRIMARY")
print(f"Binding requirement:                                     {n_required:>8,} per arm")
print(f"  governed by: {_gov}")
print(f"  total shipments enrolled: {2*n_required:,}")
print(f"\nDuration, which is NOT the same as the enrolment period:")
print(f"  enrolment at {per_day:,.0f} eligible shipments/day   {enrol_days:>5.1f} days"
      f"  -> round up to {enrol_weeks} whole week(s)")
print(f"  outcome maturation (RTO p95 closure lag)      {MATURATION_P95_DAYS:>5} days"
      f"   median {MAT_P50} d")
print(f"  TOTAL calendar time before a clean read       ~{total_weeks} weeks")
print(f"""
Three things this sizing makes explicit, each of which is a common way these
tests go wrong:

1. The GUARDRAIL governs the sample size, not the primary metric. Sizing on the
   RTO effect alone would call for ~{n_primary:,} shipments per arm, reach significance
   on the headline number, and still leave the cancellation rate too imprecise
   to choose a targeting depth.

2. Enrolment is short but the test is not. RTO outcomes mature over roughly
   two and a half weeks (median {MAT_P50} days, p95 {MAT_P95}). Reading results at the
   end of enrolment would count
   in-flight shipments as non-RTO and understate the RTO rate in both arms --
   biased toward the control arm, because the treatment arm's recovered orders
   close sooner. Wait for the enrolled cohort to close, and analyse a fixed
   cohort rather than a rolling window.

3. Run whole weeks. Delivery behaviour differs across weekdays and weekends, so
   an arm that ends mid-week carries that imbalance into the result.""")

# ----------------------------------------------------------------------------
# 5. SCALING THE ECONOMICS TO DISCLOSED PLATFORM VOLUME
# ----------------------------------------------------------------------------
# Shiprocket disclosures (Q1 FY27): 216 million transactions on a trailing
# twelve-month basis, ~224,000 active merchants, GMV ~Rs 34,662 crore.
PLATFORM_TXN_TTM = 216_000_000
rules = pd.read_sql("""
    WITH s AS (
        SELECT r.risk_decile, r.p_rto, sh.order_value_inr, sh.payment_mode
        FROM shipment_risk_scores r
        JOIN shipments sh ON sh.shipment_id = r.shipment_id
        WHERE r.is_out_of_sample
    ), c AS (
        SELECT AVG(rto_cost_inr) AS cost_rto FROM shipments WHERE final_status = 'RTO'
    ), n AS (
        SELECT s.*, c.cost_rto,
               s.p_rto * 0.25 * c.cost_rto
                 - 0.030 * (1 - s.p_rto) * s.order_value_inr * 0.20
                 - 2.49                                    AS net_i
        FROM s, c
    )
    SELECT
        SUM(CASE WHEN payment_mode = 'COD' THEN net_i ELSE 0 END) / count(*)  AS net_ps_allcod,
        AVG((payment_mode = 'COD')::INT)                                      AS share_allcod,
        SUM(CASE WHEN risk_decile >= 6 THEN net_i ELSE 0 END) / count(*)      AS net_ps_d6,
        AVG((risk_decile >= 6)::INT)                                          AS share_d6
    FROM n
""", engine).iloc[0]

# The SHIPPED rule is Tier 1 (all COD), not the decile optimum. Report the
# shipped rule as the headline and the optimum as the thing it trades against.
net_ps = float(rules["net_ps_allcod"])
share_touched = float(rules["share_allcod"])
net_ps_opt = float(rules["net_ps_d6"])
share_opt = float(rules["share_d6"])

seller_saving_yr = net_ps * PLATFORM_TXN_TTM
platform_rev_yr = 2.49 * share_touched * PLATFORM_TXN_TTM

print("=" * 74)
print("THE SHIPPED RULE VERSUS THE THEORETICAL OPTIMUM")
print("=" * 74)
print(f"{'rule':<34} {'volume':>8} {'net / shipment':>15}")
print(f"{'Tier 1 as shipped: all COD':<34} {share_touched:>8.1%} {net_ps:>14.2f}")
print(f"{'Optimum: risk deciles 6-10':<34} {share_opt:>8.1%} {net_ps_opt:>14.2f}")
_gap = (net_ps_opt - net_ps) / net_ps_opt
print(f"\nShipping the simple COD rule forgoes {_gap:.1%} of the available net benefit.")
print("""That is the price of keeping a model out of the request path: no scoring
service to build, serve, monitor or recalibrate, and a rule any engineer can
read. At this gap the simplicity is worth more than the residual, which is why
the recommendation ships the COD rule rather than the decile cut. Had the gap
been 20% rather than this, the decision would go the other way.""")

print("\n" + "=" * 74)
print("SCALED BUSINESS CASE  (illustrative -- see the caveat below)")
print("=" * 74)
print(f"Net seller saving per shipment on platform      Rs {net_ps:>10.2f}")
print(f"Share of shipments touched                      {share_touched:>12.0%}")
print(f"Platform transactions, TTM (disclosed)          {PLATFORM_TXN_TTM:>12,}")
print("-" * 74)
print(f"Annual seller saving across the platform        Rs {seller_saving_yr/1e7:>9,.0f} crore")
print(f"Annual platform fee revenue at Rs 2.49/order    Rs {platform_rev_yr/1e7:>9,.0f} crore")
print(f"""
CAVEAT, and it is a real one
This scale-up assumes the simulated category, payment and tier mix matches
Shiprocket's actual book. It does not, and cannot be checked from outside.
Treat the per-shipment figure of Rs {net_ps:.2f} as the result and the crore figures
as an order-of-magnitude illustration only. Against FY26 revenue of about
Rs 2,024 crore, the fee line would sit in the low single digits as a percentage
of revenue -- material, and in the emerging-business segment that grew ~70%
year on year, but not transformative on its own.""")
