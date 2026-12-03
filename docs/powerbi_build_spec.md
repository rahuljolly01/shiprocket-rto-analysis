# Power BI build specification

Rebuild the published dashboard in Power BI Desktop. Doing this yourself matters:
"built a Power BI dashboard" is only a credible CV line if you can open the file
in an interview and change a measure while someone watches.

Budget about three to four hours.

---

## 1. Connect

**Get Data → PostgreSQL database**

| Field    | Value            |
|----------|------------------|
| Server   | `localhost`      |
| Database | `shiprocket_rto` |
| Mode     | Import           |

Import mode, not DirectQuery. The dataset is 180,000 rows, which Power BI holds
in memory without difficulty, and Import keeps the visuals responsive.

Load these four tables: `shipments`, `sellers`, `pincodes`, `buyers`, plus
`shipment_risk_scores` once `risk_model.py` has created it.

---

## 2. Model

In **Model view**, create these relationships. Power BI will auto-detect some of
them; check every one, because an auto-detected relationship pointing the wrong
way silently breaks the filters.

| From                              | To                           | Cardinality | Direction |
|-----------------------------------|------------------------------|-------------|-----------|
| `shipments[seller_id]`            | `sellers[seller_id]`         | Many to one | Single    |
| `shipments[pincode]`              | `pincodes[pincode]`          | Many to one | Single    |
| `shipments[buyer_id]`             | `buyers[buyer_id]`           | Many to one | Single    |
| `shipments[shipment_id]`          | `shipment_risk_scores[shipment_id]` | One to one | Both |

Add a date table, because time intelligence needs one and `order_date` alone
will not do:

```
Calendar =
ADDCOLUMNS(
    CALENDAR(DATE(2026,4,1), DATE(2026,10,31)),
    "Year",        YEAR([Date]),
    "Month",       FORMAT([Date], "MMM YYYY"),
    "MonthSort",   YEAR([Date]) * 100 + MONTH([Date]),
    "Week",        WEEKNUM([Date]),
    "DayOfWeek",   FORMAT([Date], "ddd"),
    "IsFestive",   [Date] >= DATE(2026,9,5)
)
```

Mark it as a date table (**Table tools → Mark as date table → Date**), relate
`shipments[order_date]` to `Calendar[Date]`, and sort the `Month` column by
`MonthSort` or your months will appear alphabetically.

---

## 3. Measures

Put every measure in one dedicated table so they do not scatter across the
model. **Home → Enter data**, name it `_Measures`, load one empty column,
then hide that column.

### Core rates

```
Shipments = COUNTROWS(shipments)

Picked Up =
CALCULATE([Shipments], shipments[final_status] <> "Pickup Failed")

RTO Count =
CALCULATE([Shipments], shipments[final_status] = "RTO")

RTO Rate =
DIVIDE([RTO Count], [Picked Up])

First Attempt Success =
DIVIDE(
    CALCULATE([Shipments], shipments[delivery_attempts] = 1),
    [Picked Up]
)

NDR Count =
CALCULATE([Shipments], shipments[ndr_raised_flag] = TRUE())

NDR Rate = DIVIDE([NDR Count], [Picked Up])

NDR Recovery Rate =
DIVIDE(
    CALCULATE([Shipments],
        shipments[ndr_raised_flag] = TRUE(),
        shipments[final_status] = "Delivered"),
    [NDR Count]
)
```

`DIVIDE` rather than `/` throughout. It returns blank on a zero denominator
instead of an error, which matters the moment a slicer empties a segment.

### Cost

```
Direct RTO Cost = SUM(shipments[rto_cost_inr])

Avg Cost per RTO = DIVIDE([Direct RTO Cost], [RTO Count])

GMV = SUM(shipments[order_value_inr])

GMV Not Realised =
CALCULATE([GMV], shipments[final_status] = "RTO")

GMV Loss Rate = DIVIDE([GMV Not Realised], [GMV])

Wasted CAC = [RTO Count] * 500

Fully Loaded RTO Cost = [Direct RTO Cost] + [Wasted CAC]
```

### Economics, driven by what-if parameters

Create three what-if parameters (**Modeling → New parameter → Numeric range**).
These are what make the dashboard worth opening rather than a static picture.

| Parameter          | Min  | Max  | Increment | Default |
|--------------------|------|------|-----------|---------|
| `Effectiveness`    | 0.05 | 0.50 | 0.05      | 0.25    |
| `Cannibalisation`  | 0.00 | 0.10 | 0.005     | 0.03    |
| `Intervention Cost`| 1.00 | 25.00| 0.50      | 2.49    |

Then:

```
Margin Rate = 0.20

Gross Benefit =
SUMX(
    shipments,
    RELATED(shipment_risk_scores[p_rto])
        * 'Effectiveness'[Effectiveness Value]
        * [Avg Cost per RTO]
)

Margin Leakage =
SUMX(
    shipments,
    'Cannibalisation'[Cannibalisation Value]
        * (1 - RELATED(shipment_risk_scores[p_rto]))
        * shipments[order_value_inr]
        * [Margin Rate]
)

Intervention Spend =
[Shipments] * 'Intervention Cost'[Intervention Cost Value]

Net Benefit = [Gross Benefit] - [Margin Leakage] - [Intervention Spend]

Breakeven RTO Probability =
VAR C   = 'Intervention Cost'[Intervention Cost Value]
VAR K   = 'Cannibalisation'[Cannibalisation Value]
VAR M   = AVERAGE(shipments[order_value_inr]) * [Margin Rate]
VAR R   = 'Effectiveness'[Effectiveness Value]
RETURN DIVIDE(C + K * M, R * [Avg Cost per RTO] + K * M)
```

`[Avg Cost per RTO]` inside `SUMX` is evaluated once in the outer filter
context, not per row, which is what you want and is worth being able to explain.
If an interviewer asks why the measure is not slower, that is the answer.

### Formatting

Set these on the measure, not on the visual, or the formatting disappears the
moment the measure is reused.

- Rates: Percentage, 1 decimal
- Rupee amounts: Whole number, thousands separator, `₹` prefix via custom format `₹#,0`
- Counts: Whole number, thousands separator

---

## 4. Pages

### Page 1 — Overview

- Five card visuals across the top: `RTO Rate`, COD RTO, prepaid RTO,
  `Direct RTO Cost`, `GMV Loss Rate`.
  For the COD and prepaid cards, use a card with `RTO Rate` filtered by
  `payment_mode` in the visual-level filter rather than writing two more measures.
- Funnel visual: stages from `Shipments` down to `RTO Count`.
- Clustered column: `RTO Rate` by `category`, legend `payment_mode`.
- Line: `RTO Rate` by `Calendar[Date]`, with a reference line at the
  overall mean (**Analytics pane → Average line**).
- Slicers: `Calendar[Month]`, `payment_mode`, `city_tier`, `sellers[plan_tier]`.

Set **Edit interactions** so the slicers filter every visual but the cards do
not cross-filter each other.

### Page 2 — Failure diagnosis

- Bar: `NDR Count` by `ndr_reason`, sorted descending.
- Line on a secondary axis: `NDR Recovery Rate` by the same reason.
  Use a line-and-clustered-column chart; do not fake it with two overlaid visuals.
- Column: `NDR Recovery Rate` by a response-latency band. Create the band as a
  calculated column, because a measure cannot be used on an axis:

```
Response Band =
SWITCH(
    TRUE(),
    ISBLANK(shipments[ndr_response_hours]), "No NDR",
    shipments[ndr_response_hours] <  1, "1. Under 1 hr",
    shipments[ndr_response_hours] <  4, "2. 1-4 hrs",
    shipments[ndr_response_hours] < 12, "3. 4-12 hrs",
    shipments[ndr_response_hours] < 24, "4. 12-24 hrs",
    "5. Over 24 hrs"
)
```

- Matrix: `city_tier` on rows, `category` on columns, `RTO Rate` in values,
  with conditional background colour on a red scale.
  Set **Format → Cell elements → Background colour → Advanced controls**, and
  choose "Diverging" with the midpoint at the overall rate, so the matrix shows
  which cells are worse than average rather than merely which are large.

### Page 3 — Risk and economics

- Column: actual `RTO Rate` by `risk_decile`, filtered to
  `is_out_of_sample = TRUE`. Put that filter at page level, not visual level,
  so you cannot forget it on a visual you add later.
- Line: `Net Benefit` by `risk_decile`, cumulative. Add:

```
Cumulative Net Benefit =
VAR CurrentDecile = MAX(shipment_risk_scores[risk_decile])
RETURN
CALCULATE(
    [Net Benefit],
    FILTER(ALL(shipment_risk_scores[risk_decile]),
           shipment_risk_scores[risk_decile] >= CurrentDecile)
)
```

- The three what-if slicers beside that chart. This is the centrepiece: dragging
  cannibalisation from 0% to 8% moves the optimum visibly, which is the single
  most persuasive thing in the whole dashboard.
- Card: `Breakeven RTO Probability`.
- Table: targeting depth, volume touched, returns reached, precision.

---

## 5. Finish

- **View → Page view → Fit to page**, canvas 1280 × 720.
- Give every page a title text box. Untitled pages look unfinished.
- Add the simulated-data disclaimer as a text box on page 1. Do not bury it in a
  tooltip. If an interviewer finds out the data is synthetic after being
  impressed by it, the impression inverts.
- Set the default slicer state and **View → Bookmarks → Add** a "Reset" bookmark
  wired to a button, so a demo that wanders can be brought back in one click.
- File → Export → Power BI template (`.pbit`) for the repository. The `.pbix`
  carries the imported data and will be large; the `.pbit` carries only the
  structure, which is what belongs in version control.

---

## What to be ready to answer

Three questions come up almost every time, and all three have answers in this
build:

**"Why Import over DirectQuery?"** 180,000 rows fits comfortably in memory, the
data is a fixed historical extract rather than a live feed, and Import keeps
the what-if parameters responsive. DirectQuery would push a query to PostgreSQL
on every slicer change for no benefit here.

**"Why is the risk decile filtered to out-of-sample?"** Because the model was
fitted on the earlier months. Showing lift on rows the model trained on would
overstate it. The September test month is the only honest read.

**"What does the cannibalisation slider actually represent?"** Buyers who would
have accepted delivery but cancel when the confirmation message gives them an
easy exit. It is the one parameter in the model that has not been measured,
which is why the recommendation is to measure it in the A/B test before
choosing a rollout depth.
