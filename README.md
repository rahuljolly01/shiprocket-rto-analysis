# Reducing Return-to-Origin Loss in Indian E-Commerce Logistics

A product analytics case study: SQL, risk modelling, experiment design and a
shipping recommendation, built around failed deliveries in Indian e-commerce.

**Dashboard:** `dashboard/index.html` — open it in a browser, or
[view it live](https://claude.ai/artifact/51WwRH6tQu2HjGU7xipYTA)
(link works once sharing is enabled on it).
**Full report:** `docs/`

---

## Read this first

**The dataset is simulated.** Shiprocket publishes no shipment-level data and no
public dataset of Indian COD shipments exists. I generated 180,000 shipments and
calibrated every parameter to a published benchmark, each cited in the report's
Appendix A.

What that means: the method, the SQL, the model, the experiment design and the
decision logic are real and reproducible. The rupee figures size an opportunity
using published rates. They are **not** measurements of any company's actual
performance.

I decided to label this prominently rather than bury it. A reviewer who
discovers synthetic data after being impressed by the numbers will discount
everything else in the project.

---

## The question

> At what level of predicted delivery risk does a pre-dispatch intervention pay
> for itself, and what is the right targeting depth once the cost of unintended
> cancellations is accounted for?

Return-to-origin is the largest controllable cost in Indian e-commerce
logistics. Cash on delivery is 60–65% of orders here against 10–20% in Western
markets, and COD gives the buyer a free option to refuse at the door after the
seller has already paid to ship.

---

## What the analysis found

**1. COD fails at every stage, not just at the door.**
64.8% first-attempt success against 83.7% for prepaid; 16.9% recovery of
failures against 76.7%. The gap compounds down the funnel. A COD failure is
roughly four and a half times harder to rescue than a prepaid one.

**2. The largest failure reason is the least fixable.**
Refusal at the door is 28.0% of all failures and recovers 10.1% of the time.
This caps what any post-failure process can achieve and forces the intervention
before dispatch.

**3. The risk model barely beats a one-line SQL rule.**
At broad targeting depth the model reaches 93.4% of returns; `WHERE
payment_mode = 'COD'` reaches 93.3%. A 2.3-point precision gain for the entire
cost of building and serving a model. It earns its keep only at shallow depth
(55.3% precision in the top two deciles), where per-contact cost is high.

This was the opposite of what I expected, and it reshaped the recommendation.

**4. The decision turns on a number nobody has measured.**
Induced cancellation — buyers who would have accepted delivery but cancel
because the confirmation message handed them an easy exit — moves optimal
targeting depth from 70% of volume to 30% and cuts net benefit by 59%. Vendor
materials advertise effectiveness and are silent on this. It became the
experiment's primary guardrail.

---

## The recommendation

| | Tier 1 | Tier 2 |
|---|---|---|
| **Trigger** | `payment_mode = 'COD'`, no model | Risk decile 9–10, by rank |
| **Action** | Automated WhatsApp confirmation | Voice/IVR or prepaid-conversion offer |
| **Coverage** | 64.2% of volume → 93.3% of returns | 20.1% of volume → 48.9% of returns |
| **Precision** | 33.1% | 55.3% |
| **Why** | Model adds 2.3 pts here — not worth serving | Precision supports a higher contact cost |

Tier 1 yields **₹6.85** net per shipment against **₹7.16** at the decile-6
optimum, so the simple rule forgoes 4.3% of available benefit. That is the
price of keeping a scoring service out of the request path, and I take it
deliberately — at a 20% gap the decision would reverse. Break-even at 13.6%
risk against a 29.3% COD base rate.

---

## Running it

Requires PostgreSQL and Python 3 with `numpy pandas scikit-learn scipy
sqlalchemy psycopg2-binary`.

```bash
createdb shiprocket_rto
./run_all.sh
```

The generator uses a fixed seed and the pipeline runs end to end from one
script, so two runs produce identical numbers. Every figure in the report traces
to a file in `outputs/`.

---

## Repository

```
run_all.sh                      Reproduces everything from scratch
python/
  generate_dataset.py           Simulation with per-cell calibration solver
  risk_model.py                 Risk model, three-way split, Platt calibration
  experiment_design.py          Power and precision sizing, scaled business case
sql/
  01_schema.sql                 Star schema, funnel logic encoded as constraints
  02_load.sql                   Load with six integrity checks
  03_funnel.sql                 Funnel, payment mode, cost layering, failure reasons
  04_segmentation.sql           Category, tier, value, buyer history, concentration
  05_risk_deciles.sql           Decile lift, cumulative capture, model vs baseline
  06_economics.sql              Break-even grid, net benefit by depth, sensitivity
dashboard/index.html            Published interactive dashboard
docs/
  RTO Analysis - Product Case Study.docx    Full report
  powerbi_build_spec.md         Power BI rebuild specification with DAX
outputs/                        Raw output of every query and script
```

---

## Technical notes worth reading

**Leakage discipline.** The risk model uses only pre-dispatch signals. Delivery
attempts, failure flags, failure reasons, response times and final status are
excluded. Including any would produce a near-perfect model that is useless in
production — the most common single error in risk and churn projects.

**Three-way time split, not random.** Train to 17 Aug, calibrate to 31 Aug, test
on an untouched September. AUC 0.8216 out-of-sample with no degradation from
training.

**A calibration failure I kept rather than hid.** The model ranks correctly but
understates absolute risk in September by up to 6.7 points. Platt scaling on the
held-out window closed only part of the gap, because the festive window starts
5 September and the calibration data contains no festive shipments — a
calibrator cannot learn a shift it has never seen. Consequence: a rule written
as "intervene when probability exceeds X" under-triggers during the festive
peak, when RTO is most expensive. The recommendation therefore triggers on
decile rank, which is stable.

**A feature I removed.** A festive-window indicator has zero variance in the
training data, so the model could carry a coefficient while having learned
nothing. Removed, and the drift reported as a measured limitation instead.

**A contradiction I had to resolve.** My economics put the optimum at deciles
6–10 (50% of volume) but my recommendation fired on all COD (64%). Those are
different populations and I had quoted the optimum's ₹7.16 against the broader
rule. Pricing them separately gives ₹6.85 for the shipped rule — a 4.3% gap that
is worth paying to keep a model out of the request path, but it had to be stated
rather than glossed.

**A confound I caught.** Raw figures show RTO rising steeply with order value
(19.4% → 33.1%). But cheap categories are also low-risk categories. Holding
category fixed, the effect shrinks to about a quarter of that — a mean swing of
3.7 points across the eight categories against a raw gradient of 13.7, clear in
footwear and beauty but absent in home furnishings and packaged food. Reporting
the raw gradient would have overstated the case for value-based targeting by
close to four times.

**A conflict between published sources.** The widely-circulated category
benchmark table puts prepaid RTO for fashion at 8–15%. Aggregate measurements
say 1.5–5.28%. A five-fold discrepancy is not noise: the category table almost
certainly measures total returns including customer-initiated size and fit
returns, which is a different phenomenon from a failed delivery. I used it for
relative ordering and anchored the absolute level to the aggregate sources.

**Experiment sizing.** Three things. The test runs on the population actually
shipped to (all COD), not the decile optimum — effect size and cancellation both
vary with risk, so testing a higher-risk slice overstates both for the deployed
rule. The guardrail governs the sample, not the headline metric: 861 per arm
against 471. And enrolment is not duration — returns take a median of 11 and a
95th-percentile 17 days to close, so reading at the end of enrolment counts
in-flight shipments as non-returns and biases toward control.

---

## Limitations

The data is simulated, which is binding and no amount of method compensates for
it. Two model features (phone reachability, pincode serviceability) are
unrealistically clean latent values; production equivalents would be noisier, so
real-world AUC should be expected below 0.82. Effectiveness is assumed at 25%,
not measured. Margin is a flat 20% of order value, which varies widely in
reality. No behavioural response is modelled — if confirmation messaging becomes
universal, buyers habituate.

Full limitations in Section 8 of the report.

---

*Rahul Jolly · December 2026*
