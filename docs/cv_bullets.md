# CV and portfolio wording

Three versions by length. Use the short one if the project sits in a list with
others; the medium one if it gets its own block.

---

## Short (two lines, for a dense Projects section)

**RTO Loss Analysis — E-Commerce Logistics** · [dashboard link] · [GitHub link]
Analysed 180k simulated shipments in PostgreSQL to find where failed deliveries
destroy value; built a pre-dispatch risk model (AUC 0.82, out-of-sample) and
sized the A/B test. Found the model added only 2.3 points of precision over a
one-line SQL rule at broad targeting depth, and recommended a two-tier design
accordingly.

---

## Medium (four bullets, project gets its own block)

**RTO Loss Analysis — Indian E-Commerce Logistics** *(self-directed)*
*PostgreSQL · Python · scikit-learn · Power BI*

- Modelled the delivery funnel across 180,000 shipments to locate value leakage;
  found failure recovery, not first-attempt delivery, was the weak stage — COD
  recovers 16.9% of failed deliveries against 76.7% for prepaid.
- Built a pre-dispatch RTO risk model (logistic regression, AUC 0.82 on an
  unseen month, three-way time-based split) with strict leakage control, then
  benchmarked it against the trivial "target all COD" rule and found it added
  only 2.3 points of precision at broad depth — recommending a two-tier design
  that uses the model only where per-contact cost is high.
- Modelled intervention economics including induced cancellation, an effect
  vendor materials omit; showed it moves optimal targeting depth from 70% of
  volume to 30% and cuts net benefit 59%, making it the experiment's primary
  guardrail.
- Sized the A/B test on the guardrail rather than the headline metric (861 vs
  471 per arm) and accounted for the 17-day outcome maturation lag that would
  otherwise bias results toward control.

---

## Long (for a portfolio page or the project README)

Use the README in the repository root. It is written for this purpose.

---

## LinkedIn post, if you want one

> Spent a few days on a question that looked simple: when is it worth sending a
> confirmation message before shipping a cash-on-delivery order?
>
> Return-to-origin is the biggest controllable cost in Indian e-commerce. COD is
> ~64% of orders and returns at ~29% against ~4% for prepaid. A confirmation
> message costs about ₹2.49 and saves a return worth about ₹249. Hundred to one.
> Obvious, surely.
>
> Two things came out of the analysis that I did not expect.
>
> First, the risk model I built barely beat a one-line SQL filter on payment
> mode — 93.4% of returns reached versus 93.3%. All that work for 2.3 points of
> precision. It only earns its keep where each contact is expensive enough that
> you can afford to touch 20% of volume instead of 60%.
>
> Second, the decision doesn't actually hinge on how well the message works. It
> hinges on how many buyers cancel because the message handed them an easy exit
> — a number no vendor publishes. Move it from 0% to 8% and the optimal
> targeting depth goes from 70% of volume to 30%.
>
> So the recommendation became: build it, but measure the cancellation rate
> first, and size the test on that guardrail rather than the headline metric.
>
> Data is simulated and calibrated to published benchmarks — no shipment-level
> data is public. Method, SQL and model are real. Repo and dashboard in comments.

---

## Questions you should expect, and short answers

**"Is this real data?"**
No, and I say so on page one. No shipment-level data is public for Indian
logistics. I generated it and calibrated every parameter to a published
benchmark — the calibration table and sources are in the appendix. The method is
what I am showing; the rupee figures size an opportunity using published rates.

Do not get defensive here. Volunteering it first is much stronger than being
caught.

**"Why logistic regression and not gradient boosting?"**
Three reasons. The coefficients are interpretable, which matters when an
operations team has to trust a hold decision. The relationships here are mostly
monotonic, so trees buy little. And it was beating a trivial baseline by only
2.3 points — spending more model capacity on a problem where the cheap rule
nearly wins would have been the wrong call. If per-contact cost were higher I
would test gradient boosting on the top deciles.

**"What was the hardest part?"**
Realising the model wasn't worth much at the depth I'd assumed. I built it,
benchmarked it against `WHERE payment_mode = 'COD'`, and the baseline reached
the same share of returns. Rather than bury that, I restructured the
recommendation around it — the model moved to a second tier where precision
actually pays.

**"What would you do differently with real data?"**
Measure cannibalisation first, since it is the single highest-value unknown.
Then test whether buyer risk transfers across sellers — if it does, a
platform-level buyer score is a far stronger asset than any individual seller
could build.

**"Walk me through a query."**
Use `sql/04_segmentation.sql` query 4.9, the confound control. It shows RTO by
order value within category, and demonstrates that the raw value gradient was
roughly double the real effect because cheap categories are also low-risk
categories. It is the query that best shows you check your own findings.
