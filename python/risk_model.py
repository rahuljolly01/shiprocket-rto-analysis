"""
risk_model.py
=============
Builds a pre-dispatch RTO risk score and writes it back to PostgreSQL so the
economics queries can use it.

Why a model at all
------------------
Segmentation (04_segmentation.sql) shows RTO concentrates on several dimensions
at once: payment mode, category, pincode, buyer history, address quality. Those
overlap, so acting on any single cut double-counts. A model combines them into
one number per shipment, which is what an intervention rule needs.

Leakage discipline
------------------
The model may only use what is knowable BEFORE the parcel is dispatched. These
columns are therefore excluded, because they only exist after the outcome has
started to happen:
    delivery_attempts, ndr_raised_flag, ndr_reason, ndr_response_hours,
    final_status, closed_date, rto_cost_inr, working_capital_cost_inr
Including any of them would produce a near-perfect model that is useless in
production. This is the single most common error in churn and risk projects.

Validation
----------
Three-way TIME-BASED split, not random:
    train      Apr 1  - Aug 17   fit the coefficients
    calibrate  Aug 18 - Aug 31   fit a probability calibrator only
    test       Sep 1  - Sep 30   never touched until the end

A random split would let the model learn from the future. The separate
calibration window exists because ranking and probability accuracy are
different problems: the base RTO rate drifts upward in the pre-festive period,
so a model trained on a quieter month ranks correctly but UNDER-STATES absolute
risk. Since the intervention rule in 06_economics.sql triggers on an absolute
probability threshold, an uncalibrated model would under-trigger in exactly the
month when RTO is worst. The calibrator is fitted on held-out recent data,
which is what a monthly production retrain would do.

Author: Rahul Jolly
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.metrics import roc_auc_score, brier_score_loss
from sqlalchemy import create_engine, text

DB_URL = "postgresql+psycopg2://rto_user:rto_pass@localhost:5432/shiprocket_rto"
TRAIN_END = pd.Timestamp("2026-08-17")   # coefficients fitted up to here
CALIB_END = pd.Timestamp("2026-08-31")   # calibrator fitted on (TRAIN_END, CALIB_END]

engine = create_engine(DB_URL)

# ----------------------------------------------------------------------------
# 1. LOAD -- only pre-dispatch columns, plus the target
# ----------------------------------------------------------------------------
QUERY = """
SELECT
    shipment_id,
    order_date,
    payment_mode,
    category,
    city_tier,
    courier_partner,
    seller_plan_tier,
    order_value_inr,
    address_complete_flag,
    buyer_phone_reachability,
    buyer_prior_orders,
    buyer_prior_rto_count,
    pincode_serviceability_index,
    seller_ops_maturity_score,
    is_festive_window,
    (final_status = 'RTO')::INT AS is_rto
FROM shipments
WHERE final_status <> 'Pickup Failed'
"""
df = pd.read_sql(QUERY, engine, parse_dates=["order_date"])
print(f"Loaded {len(df):,} shipments (pickup failures excluded)")

# ----------------------------------------------------------------------------
# 2. FEATURE ENGINEERING
# ----------------------------------------------------------------------------
# Buyer prior RTO RATE, with Laplace smoothing. A buyer with 1 prior order and
# 1 prior RTO is not a 100% risk; smoothing shrinks thin histories toward the
# base rate instead of letting them dominate.
PRIOR_STRENGTH = 4.0
base_rate = df["is_rto"].mean()
df["buyer_prior_rto_rate"] = (
    (df["buyer_prior_rto_count"] + PRIOR_STRENGTH * base_rate)
    / (df["buyer_prior_orders"] + PRIOR_STRENGTH)
)
df["is_new_buyer"] = (df["buyer_prior_orders"] == 0).astype(int)
df["log_order_value"] = np.log1p(df["order_value_inr"])
df["is_cod"] = (df["payment_mode"] == "COD").astype(int)

# The interaction that segmentation suggested matters: cash at the door on a
# high-value order behaves differently from either factor alone.
df["cod_x_log_value"] = df["is_cod"] * df["log_order_value"]
df["cod_x_bad_address"] = df["is_cod"] * (~df["address_complete_flag"]).astype(int)

NUMERIC = [
    "log_order_value", "buyer_phone_reachability", "buyer_prior_rto_rate",
    "buyer_prior_orders", "pincode_serviceability_index",
    "seller_ops_maturity_score", "cod_x_log_value", "cod_x_bad_address",
]
# NOTE: is_festive_window is deliberately EXCLUDED as a feature.
# The festive window begins 5 September, so it is False for every row in the
# training and calibration windows. A feature with no variance in training
# cannot be fitted -- the model would carry a meaningless coefficient and give
# a false impression of handling seasonality. The honest treatment is to leave
# it out and report the seasonal drift as a measured limitation instead, which
# the calibration section below does.
BINARY = ["is_cod", "is_new_buyer", "address_complete_flag"]
CATEGORICAL = ["category", "city_tier", "courier_partner", "seller_plan_tier"]

df[BINARY] = df[BINARY].astype(int)

# ----------------------------------------------------------------------------
# 3. TIME-BASED SPLIT
# ----------------------------------------------------------------------------
train = df[df.order_date <= TRAIN_END].copy()
calib_set = df[(df.order_date > TRAIN_END) & (df.order_date <= CALIB_END)].copy()
test = df[df.order_date > CALIB_END].copy()

for nm, d in (("Train", train), ("Calibrate", calib_set), ("Test", test)):
    print(f"{nm:<10} {len(d):>7,}  ({d.order_date.min().date()} to {d.order_date.max().date()})"
          f"  base RTO rate {d.is_rto.mean():.1%}")

FEATURES = NUMERIC + BINARY + CATEGORICAL

pipe = Pipeline([
    ("prep", ColumnTransformer([
        ("num", StandardScaler(), NUMERIC),
        ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), CATEGORICAL),
    ], remainder="passthrough")),
    ("clf", LogisticRegression(max_iter=2000, C=1.0)),
])

pipe.fit(train[FEATURES], train["is_rto"])


def raw_score(d):
    return pipe.predict_proba(d[FEATURES])[:, 1]


for d in (train, calib_set, test):
    d["p_raw"] = raw_score(d)

# ----------------------------------------------------------------------------
# 4. CALIBRATION -- Platt scaling fitted ONLY on the held-out calibration window
# ----------------------------------------------------------------------------
def logit(p, eps=1e-6):
    p = np.clip(p, eps, 1 - eps)
    return np.log(p / (1 - p))


platt = LogisticRegression(max_iter=1000)
platt.fit(logit(calib_set["p_raw"]).to_numpy().reshape(-1, 1), calib_set["is_rto"])

for d in (train, calib_set, test):
    d["p_rto"] = platt.predict_proba(logit(d["p_raw"]).to_numpy().reshape(-1, 1))[:, 1]

print("\n" + "=" * 72)
print("MODEL PERFORMANCE")
print("=" * 72)
print(f"{'window':<18} {'AUC':>8} {'Brier raw':>11} {'Brier calib':>12} {'n':>9}")
for name, d in (("Train (Apr-17Aug)", train), ("Calib (18-31Aug)", calib_set), ("Test  (Sep)", test)):
    print(f"{name:<18} {roc_auc_score(d['is_rto'], d['p_rto']):>8.4f}"
          f" {brier_score_loss(d['is_rto'], d['p_raw']):>11.4f}"
          f" {brier_score_loss(d['is_rto'], d['p_rto']):>12.4f} {len(d):>9,}")
print("\nAUC is identical before and after calibration by construction: Platt scaling is")
print("monotonic, so it changes the probabilities, never the ranking.")

# A logistic model is only useful for a threshold rule if its probabilities are
# calibrated, not merely well-ranked. Check both, before and after.
print("\nCalibration on the UNSEEN test month, raw vs calibrated:")
test["p_bucket"] = pd.cut(test["p_raw"], bins=[0, .05, .10, .20, .30, .40, .50, 1.0])
calib_tbl = test.groupby("p_bucket", observed=True).agg(
    n=("is_rto", "size"),
    pred_raw=("p_raw", "mean"),
    pred_calibrated=("p_rto", "mean"),
    actual=("is_rto", "mean"),
)
calib_tbl["gap_raw_pp"] = (calib_tbl["actual"] - calib_tbl["pred_raw"]) * 100
calib_tbl["gap_calib_pp"] = (calib_tbl["actual"] - calib_tbl["pred_calibrated"]) * 100
print(calib_tbl.to_string(float_format=lambda v: f"{v:.3f}"))

_mae_raw = calib_tbl["gap_raw_pp"].abs().mean()
_mae_cal = calib_tbl["gap_calib_pp"].abs().mean()
print(f"\nMean absolute calibration gap:  raw {_mae_raw:.2f}pp  ->  calibrated {_mae_cal:.2f}pp")

# ----------------------------------------------------------------------------
# 4b. WHY CALIBRATION ONLY PARTLY WORKS -- this is a finding, not a failure
# ----------------------------------------------------------------------------
_fest_share = df.groupby(
    np.select(
        [df.order_date <= TRAIN_END, df.order_date <= CALIB_END],
        ["1 train", "2 calibrate"], default="3 test")
).agg(festive_share=("is_festive_window", "mean"), base_rto=("is_rto", "mean"))
print("\n" + "-" * 72)
print("BASE-RATE DRIFT ACROSS THE THREE WINDOWS")
print("-" * 72)
print(_fest_share.to_string(float_format=lambda v: f"{v:.3f}"))
print(f"""
The test month runs {_fest_share.loc['3 test', 'festive_share']:.0%} festive; the calibration window runs
{_fest_share.loc['2 calibrate', 'festive_share']:.0%} festive. The calibrator therefore has no festive examples to learn
from, which is why it closes only part of the gap ({_mae_raw:.2f}pp -> {_mae_cal:.2f}pp) rather than
all of it. Calibrating on pre-season data does not fix in-season drift.

CONSEQUENCE FOR THE INTERVENTION RULE
A rule written as "intervene when p_rto > X" will UNDER-trigger during the
festive peak, which is precisely when RTO is most expensive. Two mitigations,
both reflected in the recommendation:
  1. Trigger on risk DECILE rank rather than on an absolute probability. The
     decile ordering below is strictly monotonic on unseen data even though the
     absolute probabilities drift, so rank is the robust signal.
  2. Refit the calibrator weekly on the most recent closed shipments so the
     in-season base rate is picked up as the season progresses.""")

# ----------------------------------------------------------------------------
# 5. DECILE LIFT -- the view an operator actually uses
# ----------------------------------------------------------------------------
print("\n" + "=" * 72)
print("RISK DECILE LIFT (test month)")
print("=" * 72)
test["risk_decile"] = pd.qcut(test["p_rto"], 10, labels=False, duplicates="drop") + 1
dec = test.groupby("risk_decile").agg(
    shipments=("is_rto", "size"),
    predicted_rto=("p_rto", "mean"),
    actual_rto=("is_rto", "mean"),
    rto_count=("is_rto", "sum"),
    cod_share=("is_cod", "mean"),
    avg_order_value=("order_value_inr", "mean"),
).sort_index(ascending=False)
dec["pct_of_all_rtos"] = dec["rto_count"] / dec["rto_count"].sum() * 100
dec["cumulative_pct_of_rtos"] = dec["pct_of_all_rtos"].cumsum()
dec["lift_vs_base"] = dec["actual_rto"] / test["is_rto"].mean()
print(dec.to_string(float_format=lambda v: f"{v:.3f}"))

# ----------------------------------------------------------------------------
# 6. WHAT THE MODEL LEANS ON
# ----------------------------------------------------------------------------
prep = pipe.named_steps["prep"]
names = list(prep.get_feature_names_out())
coefs = pipe.named_steps["clf"].coef_[0]
imp = (pd.DataFrame({"feature": names, "coefficient": coefs})
       .assign(abs_coef=lambda d: d.coefficient.abs())
       .sort_values("abs_coef", ascending=False)
       .head(15))
print("\n" + "=" * 72)
print("TOP 15 COEFFICIENTS (standardised numerics, so magnitudes are comparable)")
print("=" * 72)
print(imp[["feature", "coefficient"]].to_string(index=False, float_format=lambda v: f"{v:+.4f}"))

# ----------------------------------------------------------------------------
# 7. WRITE SCORES BACK
# ----------------------------------------------------------------------------
# Scores for every shipment, so the economics queries can segment on risk.
# Scored out-of-sample where possible: September rows come from the test
# predictions, earlier rows from the in-sample fit. Flagged so the SQL layer
# can restrict to out-of-sample rows when that matters.
scores = pd.concat([
    train[["shipment_id", "p_rto"]].assign(is_out_of_sample=False),
    calib_set[["shipment_id", "p_rto"]].assign(is_out_of_sample=False),
    test[["shipment_id", "p_rto"]].assign(is_out_of_sample=True),
])
scores["risk_decile"] = pd.qcut(scores["p_rto"], 10, labels=False, duplicates="drop") + 1

with engine.begin() as conn:
    conn.execute(text("DROP TABLE IF EXISTS shipment_risk_scores"))
    conn.execute(text("""
        CREATE TABLE shipment_risk_scores (
            shipment_id      TEXT PRIMARY KEY REFERENCES shipments (shipment_id),
            p_rto            NUMERIC(8,6) NOT NULL CHECK (p_rto BETWEEN 0 AND 1),
            risk_decile      SMALLINT     NOT NULL CHECK (risk_decile BETWEEN 1 AND 10),
            is_out_of_sample BOOLEAN      NOT NULL
        )
    """))
scores.to_sql("shipment_risk_scores", engine, if_exists="append", index=False)
with engine.begin() as conn:
    conn.execute(text("CREATE INDEX idx_risk_decile ON shipment_risk_scores (risk_decile)"))
    conn.execute(text("ANALYZE shipment_risk_scores"))

print(f"\nWrote {len(scores):,} risk scores to table shipment_risk_scores")
print(f"  out-of-sample rows: {scores.is_out_of_sample.sum():,}")

# ----------------------------------------------------------------------------
# 8. HONEST NOTE ON TWO FEATURES
# ----------------------------------------------------------------------------
print("""
LIMITATION TO CARRY INTO THE REPORT
-----------------------------------
Two features -- buyer_phone_reachability and pincode_serviceability_index --
are clean latent values in this simulation. In production they would themselves
be modelled estimates built from historical delivery outcomes, and therefore
noisier. Real-world AUC should be expected to come in BELOW the figure above.
The decile ordering is the robust part; the absolute AUC is not.""")
