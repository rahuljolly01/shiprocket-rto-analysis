const fs = require('fs');
const d = require('docx');
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  Table, TableRow, TableCell, WidthType, ShadingType, BorderStyle,
  PageBreak, LevelFormat, convertInchesToTwip, TableOfContents, PageOrientation
} = d;

// ---------------------------------------------------------------------------
// Design constants
// ---------------------------------------------------------------------------
const FONT = 'Calibri';
const HEAD = 'Calibri';
const INK = '1D1A16';
const MUTED = '56504A';
const ACCENT = 'B45309';
const CRIT = 'A8301B';
const OKC = '15803D';
const RULE = 'D8D2C8';
const HDRBG = '2E2A24';
const ZEBRA = 'F6F4F0';
const TIP = 'FDF4E8';

const PAGE_W = 12240, PAGE_H = 15840;             // US Letter, DXA
const MARGIN = convertInchesToTwip(0.9);
const CONTENT_W = PAGE_W - 2 * MARGIN;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function P(text, opt = {}) {
  const {
    size = 21, bold = false, italics = false, color = INK, align,
    before = 0, after = 110, font = FONT, indent, shading, border, keepNext
  } = opt;
  return new Paragraph({
    alignment: align,
    spacing: { before, after, line: 288 },
    indent,
    shading,
    border,
    keepNext,
    children: Array.isArray(text)
      ? text
      : [new TextRun({ text, size, bold, italics, color, font })]
  });
}

function R(text, opt = {}) {
  const { size = 21, bold = false, italics = false, color = INK, font = FONT } = opt;
  return new TextRun({ text, size, bold, italics, color, font });
}

function H1(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    spacing: { before: 360, after: 150 },
    border: { bottom: { style: BorderStyle.SINGLE, size: 10, color: ACCENT, space: 6 } },
    keepNext: true,
    children: [new TextRun({ text, size: 28, bold: true, color: INK, font: HEAD })]
  });
}

function H2(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_2,
    spacing: { before: 260, after: 100 },
    keepNext: true,
    children: [new TextRun({ text, size: 23, bold: true, color: ACCENT, font: HEAD })]
  });
}

function bullets(items, opt = {}) {
  return items.map(t => new Paragraph({
    numbering: { reference: 'dot', level: 0 },
    spacing: { after: 70, line: 288 },
    children: Array.isArray(t) ? t : [R(t, opt)]
  }));
}

function cell(text, o = {}) {
  const { w, bold = false, color = INK, bg, align = AlignmentType.LEFT, size = 19, italics = false } = o;
  return new TableCell({
    width: { size: w, type: WidthType.DXA },
    shading: bg ? { type: ShadingType.CLEAR, fill: bg, color: 'auto' } : undefined,
    margins: { top: 70, bottom: 70, left: 110, right: 110 },
    children: [new Paragraph({
      alignment: align,
      spacing: { after: 0, line: 264 },
      children: [new TextRun({ text: String(text), size, bold, color, font: FONT })]
    })]
  });
}

/** rows[0] is the header. aligns is per-column AlignmentType. */
function table(widths, rows, aligns, opts = {}) {
  const { zebra = true, highlight = -1 } = opts;
  const trs = rows.map((row, ri) => new TableRow({
    tableHeader: ri === 0,
    children: row.map((v, ci) => cell(v, {
      w: widths[ci],
      bold: ri === 0 || (highlight === ri),
      color: ri === 0 ? 'FFFFFF' : INK,
      bg: ri === 0 ? HDRBG : (highlight === ri ? TIP : (zebra && ri % 2 === 0 ? ZEBRA : undefined)),
      align: aligns ? aligns[ci] : AlignmentType.LEFT,
      size: ri === 0 ? 17 : 19
    }))
  }));
  return new Table({
    columnWidths: widths,
    width: { size: widths.reduce((a, b) => a + b, 0), type: WidthType.DXA },
    borders: {
      top: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      left: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      right: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      insideHorizontal: { style: BorderStyle.SINGLE, size: 2, color: RULE },
      insideVertical: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' }
    },
    rows: trs
  });
}

/** Callout box: a single-cell table with a left accent bar. */
function callout(title, body, barColor = ACCENT, bg = TIP) {
  return new Table({
    columnWidths: [CONTENT_W],
    width: { size: CONTENT_W, type: WidthType.DXA },
    borders: {
      top: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      bottom: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      left: { style: BorderStyle.SINGLE, size: 18, color: barColor },
      right: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      insideHorizontal: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' },
      insideVertical: { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' }
    },
    rows: [new TableRow({
      children: [new TableCell({
        width: { size: CONTENT_W, type: WidthType.DXA },
        shading: { type: ShadingType.CLEAR, fill: bg, color: 'auto' },
        margins: { top: 130, bottom: 130, left: 180, right: 160 },
        children: [
          ...(title ? [new Paragraph({
            spacing: { after: 60 },
            children: [R(title, { bold: true, size: 20, color: barColor })]
          })] : []),
          ...(Array.isArray(body) ? body : [new Paragraph({
            spacing: { after: 0, line: 288 },
            children: [R(body, { size: 20, color: INK })]
          })])
        ]
      })]
    })]
  });
}

const SP = (h = 150) => new Paragraph({ spacing: { after: h }, children: [] });
const AR = AlignmentType.RIGHT, AL = AlignmentType.LEFT, AC = AlignmentType.CENTER;

// ===========================================================================
// CONTENT
// ===========================================================================
const children = [];

// ---- Title block ----------------------------------------------------------
children.push(
  new Paragraph({
    spacing: { after: 60 },
    children: [R('PRODUCT ANALYTICS CASE STUDY', { size: 17, bold: true, color: ACCENT })]
  }),
  new Paragraph({
    spacing: { after: 140 },
    children: [R('Reducing Return-to-Origin Loss in Indian E-Commerce Logistics',
      { size: 40, bold: true, color: INK, font: HEAD })]
  }),
  new Paragraph({
    spacing: { after: 200 },
    border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: INK, space: 10 } },
    children: [R('A shipment-level analysis of where failed deliveries destroy value, and what it costs to prevent them',
      { size: 23, color: MUTED, italics: true })]
  }),
  P([R('Author  ', { color: MUTED, size: 19 }), R('Rahul Jolly', { bold: true, size: 19 }),
     R('     Date  ', { color: MUTED, size: 19 }), R('December 2026', { size: 19 }),
     R('     Context  ', { color: MUTED, size: 19 }),
     R('Self-directed portfolio project', { size: 19 })], { after: 200 })
);

children.push(callout(
  'Read this before any of the numbers',
  [
    new Paragraph({
      spacing: { after: 90, line: 288 },
      children: [
        R('This analysis runs on a simulated dataset. ', { bold: true, size: 20 }),
        R('Shiprocket publishes no shipment-level data, and no public dataset of Indian COD shipments exists. I generated 180,000 shipments and calibrated every parameter to a published benchmark, each of which is cited in Appendix A.', { size: 20 })
      ]
    }),
    new Paragraph({
      spacing: { after: 0, line: 288 },
      children: [R('What that means in practice: the analytical method, the SQL, the model, the experiment design and the decision logic are all real and reproducible. The specific rupee figures size an opportunity using published rates; they are not measurements of Shiprocket’s actual performance, and nothing here should be read as a claim about that company’s results.', { size: 20 })]
    })
  ],
  CRIT, 'FBEAE6'
));

children.push(SP(220));

// ---- Executive summary ----------------------------------------------------
children.push(H1('Executive summary'));

children.push(P([
  R('Return-to-origin is the single largest controllable cost in Indian e-commerce logistics. A parcel that ships, travels, fails to deliver and comes back consumes the forward freight, the reverse freight, packaging, handling and working capital, and returns nothing. At the rates published across the industry, closer to three COD shipments in ten end this way.', { size: 21 })
]));

children.push(P([
  R('I built a shipment-level dataset, traced the delivery funnel, modelled pre-dispatch risk, and worked out at what level of risk an intervention pays for itself. Four findings came out of it, and the third and fourth are the ones that changed the recommendation.', { size: 21 })
], { after: 160 }));

children.push(table(
  [620, 3760, 5580],
  [
    ['#', 'Finding', 'Why it matters'],
    ['1', 'COD fails at every stage, not just at the door',
      'COD lands 64.8% of first attempts against 83.7% for prepaid, and recovers only 16.9% of failures against 76.7%. The gap compounds down the funnel rather than appearing at the end.'],
    ['2', 'The largest failure reason is the least fixable',
      'Refusal at the door is 28.0% of all failures and recovers 10.1% of the time. This caps what any post-failure process can achieve and forces the intervention earlier, before dispatch.'],
    ['3', 'The risk model barely beats a one-line SQL rule',
      'At broad targeting depth the model reaches 93.4% of returns against 93.3% for "target all COD". It earns its cost only where each contact is expensive.'],
    ['4', 'The decision turns on a number nobody has measured',
      'Induced cancellation moves the optimal targeting depth from 70% of volume to 30% and cuts net benefit by 59%. It is unmeasured, so it becomes the experiment’s primary guardrail.']
  ],
  [AC, AL, AL]
));

children.push(SP(170));

children.push(P([R('Recommendation', { bold: true, size: 22, color: ACCENT })], { after: 80 }));

children.push(P([
  R('Ship a two-tier pre-dispatch intervention. ', { bold: true, size: 21 }),
  R('Tier 1 sends an automated confirmation message to every COD order, triggered on payment mode alone with no model in the path, because the analysis shows the model adds almost nothing at that depth. Tier 2 escalates to voice contact or a prepaid-conversion offer for the top two risk deciles only, where the model’s 55.3% precision supports a materially higher per-contact cost. Run a four-week test first, sized on the cancellation guardrail rather than on the headline metric.', { size: 21 })
], { after: 150 }));

children.push(table(
  [3400, 3280, 3280],
  [
    ['Measure', 'Value', 'Basis'],
    ['Net benefit per shipment', '₹ 6.85', 'Tier 1 as shipped; all shipments as denominator'],
    ['Theoretical optimum', '₹ 7.16', 'Deciles 6–10; Tier 1 forgoes 4.3% for simplicity'],
    ['Break-even risk level', '13.6%', 'Against a 29.3% COD base rate'],
    ['Experiment duration', '~4 weeks', '1 week enrolment + 17 days maturation']
  ],
  [AL, AR, AL]
));

children.push(new Paragraph({ children: [new PageBreak()] }));

// ---- 1. Problem -----------------------------------------------------------
children.push(H1('1.  The problem, and why it is worth a product’s attention'));

children.push(H2('1.1  What RTO is'));
children.push(P('A return-to-origin happens when a shipment leaves the seller, travels to the destination city, fails to be delivered, and is sent back. It is not a customer return: nobody received the goods, nobody changed their mind after unboxing. The parcel simply never landed.'));
children.push(P('India has an unusually severe version of this problem for one structural reason. Cash on delivery accounts for roughly 60 to 65 per cent of e-commerce orders here, against 10 to 20 per cent in most Western markets. COD gives the buyer a costless option to refuse at the door, exercised after the seller has already paid to ship. No equivalent option exists on a prepaid order.'));

children.push(H2('1.2  Why this is a product problem, not an operations problem'));
children.push(P('It would be easy to treat RTO as something for a logistics team to grind down through courier management. Three things argue otherwise.'));
children.push(...bullets([
  'The decision point sits before dispatch. Once a parcel is with a courier, the available levers are re-attempt scheduling and customer contact, and the analysis below shows those recover less than a third of failures. The leverage is in what happens between order placement and label generation, which is software.',
  'It is a monetisable feature, not a cost centre. Platforms already sell pre-dispatch confirmation as a paid add-on at roughly ₹2.49 per order. That makes RTO reduction a revenue line in the emerging-business segment, not merely a saving.',
  'It needs a targeting rule, and targeting rules need analysis. Who to contact, through which channel, at what cost, is a question with a numerical answer that changes as the economics change.'
]));

children.push(H2('1.3  The question this analysis answers'));
children.push(callout(null, [
  new Paragraph({
    spacing: { after: 0, line: 288 },
    children: [R('At what level of predicted delivery risk does a pre-dispatch intervention pay for itself, and what is the right targeting depth once the cost of unintended cancellations is accounted for?', { size: 22, italics: true, bold: true })]
  })
], ACCENT, TIP));

// ---- 2. Data --------------------------------------------------------------
children.push(H1('2.  Data and method'));

children.push(H2('2.1  Why the data is simulated, and how that was handled'));
children.push(P('No public shipment-level dataset of Indian COD logistics exists. The options were to abandon the quantitative work, to use an unrelated foreign dataset as a proxy, or to simulate honestly. I chose the third and labelled it everywhere.'));
children.push(P('The simulation is not a set of random draws around a target rate. Each buyer carries a latent intent quality, each pincode a latent serviceability, each seller an operational maturity score, and each shipment an address quality. Funnel outcomes are then drawn from logistic models over those attributes, so the drivers interact: cash on delivery, a high order value and a poor address compound rather than adding. This matters because it means the risk model later has to genuinely recover signal, and the economic optimisation has a real answer rather than a planted one.'));

children.push(P([
  R('Calibration results. ', { bold: true, size: 21 }),
  R('Rates below are on PICKED-UP shipments, which is the basis used throughout this report because it separates a last-mile problem from a seller-warehouse one. The calibration script reports on all shipped, so it prints slightly lower figures for the same data: 29.0% COD and 19.9% blended against the 29.3% and 20.1% shown here. The 1.0% pickup-failure rate is the whole of the difference.', { size: 20, color: MUTED })
], { before: 120, after: 90 }));

children.push(table(
  [3900, 1700, 2380, 2000],
  [
    ['Measure', 'Simulated', 'Published benchmark', 'Status'],
    ['COD share of orders', '64.0%', '60–65%', 'In band'],
    ['COD RTO rate', '29.3%', '25–30%', 'In band'],
    ['Prepaid RTO rate', '3.8%', '1.5–5.3%', 'In band'],
    ['First-attempt success', '71.6%', '71.6%', 'On target'],
    ['NDR recovery rate', '29.3%', '30–40%', 'Just below *'],
    ['Direct cost per RTO', '₹249', '—', 'Excludes CAC'],
    ['Cost per RTO incl. CAC', '₹749', '₹300–850', 'In band'],
    ['Blended RTO rate', '20.1%', '20–25%', 'Bottom of band *']
  ],
  [AL, AR, AC, AL]
));

children.push(SP(90));
children.push(P([
  R('* The NDR recovery rate and the COD RTO rate are both 29.3%. That is a coincidence in this dataset, not a copy error; they measure unrelated things.', { size: 18, italics: true, color: MUTED })
], { after: 140 }));

children.push(callout(
  'A conflict between published sources, and how I resolved it',
  [
    new Paragraph({
      spacing: { after: 90, line: 288 },
      children: [R('The widely-circulated category benchmark table puts prepaid RTO for fashion at 8–15%. Every aggregate measurement disagrees: one dataset of 416,887 shipments reports 1.5% prepaid RTO, a payments provider reports 2–3%, a logistics platform 2–5.28%. A five-fold discrepancy is not measurement noise.', { size: 20 })]
    }),
    new Paragraph({
      spacing: { after: 90, line: 288 },
      children: [R('The likely explanation is that the category table measures total returns, including customer-initiated size and fit returns, which are very large in fashion and are a different phenomenon from a failed delivery. I used the category table for relative ordering between categories and anchored the absolute level to the aggregate sources.', { size: 20 })]
    }),
    new Paragraph({
      spacing: { after: 0, line: 288 },
      children: [R('A related point: the blended rate of 20.1% lands at the very bottom of the commonly cited 20–25% blended band, and on the all-shipped basis (19.9%) just below it. Either way it is the arithmetic consequence of a 64% COD share, a 29.3% COD rate and a 3.8% prepaid rate, all in band. The circulating blended figure implies a higher COD share or a higher COD rate than its own component benchmarks support. I report the arithmetic rather than tuning inputs to hit a headline.', { size: 20 })]
    })
  ],
  ACCENT, TIP
));

children.push(SP(150));

children.push(H2('2.2  The stack'));
children.push(table(
  [2700, 3400, 3860],
  [
    ['Layer', 'Tool', 'What it does'],
    ['Generation', 'Python, NumPy', '180,000 shipments, 850 sellers, 72,000 buyers, 420 pincodes, fixed seed'],
    ['Storage', 'PostgreSQL 16', 'Star schema, constraints encoding funnel logic, six integrity checks'],
    ['Analysis', 'SQL', 'Funnel, segmentation, concentration, confound control'],
    ['Modelling', 'scikit-learn', 'Logistic regression, three-way time split, Platt calibration'],
    ['Presentation', 'HTML and Power BI', 'Published dashboard plus a rebuild specification']
  ],
  [AL, AL, AL]
));

children.push(SP(130));
children.push(P([
  R('Reproducibility. ', { bold: true, size: 21 }),
  R('The generator uses a fixed seed and the whole pipeline runs from a single script, so two runs produce identical numbers. Every figure in this report traces to a file in the repository’s outputs directory.', { size: 21 })
]));

children.push(SP(260));

// ---- 3. Funnel ------------------------------------------------------------
children.push(H1('3.  Where value leaks'));

children.push(H2('3.1  The funnel'));
children.push(P('Pickup is close to perfect and first-attempt delivery matches the industry figure. The damage is concentrated in what happens after an attempt fails.'));

children.push(table(
  [4300, 1950, 1800, 1910],
  [
    ['Stage', 'Shipments', 'Rate', 'Base'],
    ['Orders shipped', '180,000', '100.0%', 'of shipped'],
    ['Picked up by courier', '178,174', '99.0%', 'of shipped'],
    ['Delivered on first attempt', '127,522', '71.6%', 'of picked up'],
    ['Failed attempt (NDR raised)', '50,652', '28.4%', 'of picked up'],
    ['Recovered to delivery', '14,822', '29.3%', 'of failures'],
    ['Returned to origin', '35,830', '20.1%', 'of picked up']
  ],
  [AL, AR, AR, AL],
  { highlight: 6 }
));

children.push(SP(130));
children.push(P([
  R('The structural read: ', { bold: true, size: 21 }),
  R('50,652 shipments fail a first attempt and 35,830 of those never recover. Recovery is a narrow, late, low-yield window. Preventing the first failure is worth far more than improving the retry process, and prevention has to happen before the parcel moves.', { size: 21 })
]));

children.push(H2('3.2  Cash on delivery, stage by stage'));
children.push(P('COD is not simply riskier at the doorstep. It is worse at every stage, and the gap widens as the shipment progresses.'));

children.push(table(
  [2900, 1700, 2200, 2000, 1160],
  [
    ['Stage', 'COD', 'Prepaid', 'Gap', ''],
    ['Share of volume', '64.0%', '36.0%', '—', ''],
    ['First-attempt success', '64.8%', '83.7%', '18.9 pts', ''],
    ['Failure rate', '35.2%', '16.3%', '18.9 pts', ''],
    ['Recovery of failures', '16.9%', '76.7%', '59.8 pts', '◄'],
    ['Final RTO rate', '29.3%', '3.8%', '7.7×', '']
  ],
  [AL, AR, AR, AR, AC],
  { highlight: 4 }
));

children.push(SP(130));
children.push(P([
  R('The recovery gap is the striking one and it is easy to miss. ', { bold: true, size: 21 }),
  R('A COD failure is not merely more likely, it is roughly four and a half times harder to rescue once it happens. A prepaid buyer who missed a delivery usually still wants the parcel they have already paid for. A COD buyer who dodged one attempt has often decided against the purchase, and no amount of re-attempt logic changes that.', { size: 21 })
]));

children.push(H2('3.3  Why deliveries fail, and which failures are winnable'));

children.push(table(
  [3300, 1500, 1700, 1700, 1760],
  [
    ['Failure reason', 'Share', 'Recovery', 'Became RTO', 'Direct cost'],
    ['Customer refused delivery', '28.0%', '10.1%', '12,762', '₹31.8L'],
    ['Customer unavailable', '23.6%', '37.2%', '7,503', '₹18.6L'],
    ['Asked to reschedule', '15.1%', '46.0%', '4,123', '₹10.2L'],
    ['Address incomplete', '14.1%', '32.6%', '4,820', '₹11.8L'],
    ['COD amount not ready', '11.3%', '28.6%', '4,094', '₹10.4L'],
    ['Phone unreachable', '7.9%', '36.7%', '2,528', '₹6.2L']
  ],
  [AL, AR, AR, AR, AR],
  { highlight: 1 }
));

children.push(SP(130));
children.push(callout(
  'This table sets the ceiling on the whole project',
  'The largest single reason for failure is also the least recoverable. Refusal at the door is 28.0% of failures and recovers only one time in ten. These buyers have made a decision, and courier-side process improvements cannot reverse it. Any intervention that acts after the parcel has already travelled is fighting for the smaller, more tractable half of the problem. That is the finding that pushes the solution to the pre-dispatch window.',
  CRIT, 'FBEAE6'
));

children.push(SP(150));

children.push(H2('3.4  Does responding faster help?'));
children.push(P('Published claims are emphatic that it does. The data supports a real but more modest effect than the headlines suggest.'));

children.push(table(
  [3100, 2300, 2300, 2260],
  [
    ['Seller response time', 'Failures', 'Recovery rate', 'Note'],
    ['Under 1 hour', '2,298', '37.4%', 'Best'],
    ['1 to 4 hours', '17,059', '32.6%', ''],
    ['4 to 12 hours', '26,044', '27.4%', 'Most common'],
    ['12 to 24 hours', '4,966', '24.1%', ''],
    ['24 to 48 hours', '285', '24.6%', 'Small n, unstable']
  ],
  [AL, AR, AR, AL]
));

children.push(SP(130));
children.push(P([
  R('Responding within the hour recovers 37.4% against 24.1% at twelve to twenty-four hours: a genuine thirteen-point gain, worth building for. But it applies only to the 29.3% of failures that are recoverable at all, so the total addressable gain is smaller than the percentage suggests. The final bucket, at 285 observations, is too thin to read; I have left it visible rather than quietly dropping it.', { size: 21 })
]));

children.push(SP(260));

// ---- 4. Segmentation ------------------------------------------------------
children.push(H1('4.  Where the loss concentrates'));

children.push(P('If RTO were spread evenly, only a platform-wide fix would work. It is not spread evenly, which is what makes targeted intervention viable.'));

children.push(H2('4.1  Category'));
children.push(table(
  [3200, 1700, 1700, 1700, 1760],
  [
    ['Category', 'COD RTO', 'Prepaid RTO', 'Avg value', 'Direct cost'],
    ['Fashion & Apparel', '42.0%', '5.5%', '₹1,101', '₹38.3L'],
    ['Footwear', '37.1%', '5.5%', '₹1,400', '₹12.0L'],
    ['Jewellery & Imitation', '32.0%', '4.1%', '₹848', '₹5.2L'],
    ['Home & Furnishings', '28.0%', '3.4%', '₹1,650', '₹7.1L'],
    ['Fitness & Sports', '23.9%', '3.1%', '₹1,903', '₹11.2L'],
    ['Electronics Accessories', '20.2%', '2.5%', '₹952', '₹7.1L'],
    ['Beauty & Personal Care', '16.9%', '2.6%', '₹747', '₹3.7L'],
    ['FMCG / Packaged Food', '13.2%', '1.5%', '₹523', '₹4.4L']
  ],
  [AL, AR, AR, AR, AR]
));

children.push(SP(130));
children.push(P('Fashion COD returns at 3.2 times the rate of packaged food. Any single platform-wide RTO target would be meaningless across a spread that wide, and any seller benchmark has to be category-relative.'));

children.push(H2('4.2  Buyer history is the strongest pre-dispatch signal'));

children.push(table(
  [4100, 1900, 1900, 2060],
  [
    ['Buyer segment', 'Share of COD', 'RTO rate', 'Direct cost'],
    ['First-time buyer, no history', '17.5%', '29.2%', '₹14.7L'],
    ['Has history, zero prior RTO', '37.1%', '22.9%', '₹24.3L'],
    ['One prior RTO', '25.4%', '31.3%', '₹22.7L'],
    ['Two prior RTOs', '10.6%', '36.3%', '₹11.0L'],
    ['Three or more prior RTOs', '9.4%', '41.4%', '₹11.1L']
  ],
  [AL, AR, AR, AR],
  { highlight: 5 }
));

children.push(SP(130));
children.push(P([
  R('The shape matters as much as the spread. ', { bold: true, size: 21 }),
  R('A buyer with a clean history is the safest bet at 22.9%. An unknown buyer sits near the base rate. Each prior failure raises risk, reaching 41.4% at three or more. This is the pattern that justifies buyer-level scoring: history is informative in both directions, not just as a blacklist.', { size: 21 })
]));

children.push(H2('4.3  A confound worth catching'));

children.push(P('The raw figures show RTO rising steeply with order value, from 19.4% under ₹500 to 33.1% in the ₹1,000–1,999 band. That reading is partly wrong, because cheap categories are also low-risk categories: packaged food is both the cheapest and the safest, fashion is mid-priced and the riskiest. The raw gradient is measuring category as much as it is measuring cash at the door.'));

children.push(P('Holding category fixed separates them:'));

children.push(table(
  [3000, 1400, 1400, 1400, 1400, 960],
  [
    ['Category (COD only)', '<₹500', '₹500–999', '₹1k–2k', '₹2k+', 'Swing'],
    ['Footwear', '31.4%', '34.4%', '37.7%', '39.4%', '+8.0'],
    ['Beauty & Personal Care', '14.9%', '17.2%', '18.3%', '22.4%', '+7.5'],
    ['Electronics Accessories', '18.6%', '19.5%', '21.5%', '23.9%', '+5.3'],
    ['Fashion & Apparel', '40.1%', '40.5%', '43.7%', '43.3%', '+3.2'],
    ['Jewellery & Imitation', '29.5%', '32.3%', '33.1%', '32.5%', '+3.0'],
    ['Fitness & Sports', '22.7%', '22.0%', '23.5%', '25.0%', '+2.3'],
    ['Home & Furnishings', '30.5%', '25.9%', '27.1%', '31.1%', '+0.6'],
    ['FMCG / Packaged Food', '12.9%', '13.5%', '14.2%', '12.5%', '−0.4']
  ],
  [AL, AR, AR, AR, AR, AR]
));

children.push(SP(130));
children.push(P([
  R('Within category the effect survives, but it shrinks to roughly a quarter of what the raw table implied: a mean swing of 3.7 points across the eight categories against a raw gradient of 13.7. It is clear in footwear, beauty and electronics, modest in fashion, jewellery and fitness, and effectively absent in home furnishings and packaged food, where packaged food in fact runs slightly the other way.', { size: 21 })
]));
children.push(P([
  R('Reporting the raw gradient without this check would have overstated the case for value-based targeting by close to four times, and would have implied a rule \u2014 charge more scrutiny on high-value COD \u2014 that two of eight categories do not support at all. The swing column is last band minus first throughout, so the categories are comparable; using maximum-minus-minimum instead would flatter the weaker rows.', { size: 21 })
]));

children.push(H2('4.4  Geographic concentration is moderate, not extreme'));
children.push(P('The worst decile of pincodes runs a 45.4% COD RTO rate against 15.1% in the best, and the worst three deciles carry 31.1% of COD volume but 42.4% of RTO cost. That is meaningful concentration and supports pincode-level risk weighting. It is not, however, the dramatic eighty-twenty split that would justify an outright pincode blocklist, and I would resist framing it as one. A blocklist would also cut off genuine demand in exactly the tier-2 and tier-3 markets that carry most of India’s e-commerce growth.'));

children.push(SP(260));

// ---- 5. Model -------------------------------------------------------------
children.push(H1('5.  A pre-dispatch risk score'));

children.push(H2('5.1  Construction and leakage discipline'));
children.push(P('Segmentation shows risk concentrating on several dimensions at once, and those dimensions overlap. Acting on any single cut double-counts. A model combines them into one number per shipment, which is what a targeting rule needs.'));

children.push(P([
  R('The model may only use what is knowable before dispatch. ', { bold: true, size: 21 }),
  R('Delivery attempts, failure flags, failure reasons, response times and final status are all excluded. Including any of them would produce a near-perfect model that is useless in production, and this is the most common single error in risk and churn projects.', { size: 21 })
]));

children.push(P([
  R('Validation uses a three-way time-based split, not a random one: ', { size: 21 }),
  R('train to 17 August, calibrate to 31 August, test on an untouched September. ', { bold: true, size: 21 }),
  R('A random split would let the model learn from the future.', { size: 21 })
]));

children.push(table(
  [3200, 2400, 2300, 2260],
  [
    ['Window', 'Shipments', 'AUC', 'Base RTO rate'],
    ['Train (1 Apr – 17 Aug)', '135,295', '0.8165', '19.6%'],
    ['Calibrate (18–31 Aug)', '13,558', '0.8199', '19.8%'],
    ['Test (September, unseen)', '29,321', '0.8216', '22.8%']
  ],
  [AL, AR, AR, AR],
  { highlight: 3 }
));

children.push(SP(130));
children.push(P('AUC holds at 0.82 on unseen data with no degradation from training, so the model is not overfitted.'));

children.push(H2('5.2  Decile separation'));

children.push(table(
  [1600, 2000, 2000, 1900, 2660],
  [
    ['Decile', 'Shipments', 'Actual RTO', 'Lift', 'Cumulative share of RTOs'],
    ['10', '2,884', '63.3%', '2.78×', '27.4%'],
    ['9', '3,016', '47.6%', '2.09×', '48.9%'],
    ['8', '2,929', '37.3%', '1.64×', '65.3%'],
    ['7', '2,919', '28.8%', '1.26×', '77.9%'],
    ['6', '2,932', '21.4%', '0.94×', '87.3%'],
    ['5 and below', '14,641', '13.9% down to 0.8%', '≤0.61×', '100.0%']
  ],
  [AC, AR, AR, AR, AR]
));

children.push(SP(130));
children.push(P('The riskiest decile returns at 63.3% and the safest at 0.8%, a 79-fold spread, and the ordering is strictly monotonic on data the model never saw. The top three deciles hold 65.3% of all returns.'));
children.push(P([
  R('A note on which figures these are. ', { bold: true, size: 19 }),
  R('Deciles are cut two ways in the repository: in SQL with NTILE, giving slightly uneven groups, and in Python with equal 2,932-row groups. The two differ by up to 0.4 of a point on these rates. Every decile figure in this report is the SQL version, so the comparisons are consistent with one another.', { size: 19, color: MUTED })
], { after: 130 }));

children.push(H2('5.3  Two problems found during validation'));

children.push(P([R('Calibration drifts in the festive season', { bold: true, size: 21, color: CRIT })], { before: 100, after: 60 }));
children.push(P('The model ranks correctly but understates absolute risk in September, by up to 6.7 percentage points in the middle probability bands. Platt scaling fitted on the held-out late-August window closed only part of the gap, reducing the mean absolute error from 3.99 to 3.42 points.'));
children.push(P('The reason is instructive rather than embarrassing. The festive window begins on 5 September, so the calibration data contains no festive shipments at all. A calibrator cannot learn a shift it has never seen. Calibrating on pre-season data does not fix in-season drift.'));
children.push(P([
  R('The consequence is operational: ', { bold: true, size: 21 }),
  R('a rule written as "intervene when probability exceeds X" will under-trigger during the festive peak, which is precisely when RTO is most expensive. The recommendation therefore triggers on decile rank, which is stable, rather than on absolute probability, and calls for weekly recalibration during the season.', { size: 21 })
]));

children.push(P([R('A feature that could not be fitted', { bold: true, size: 21, color: CRIT })], { before: 140, after: 60 }));
children.push(P('I initially included a festive-window indicator. It has zero variance in the training and calibration windows, because the festive period falls entirely inside the test month, so the model could carry a coefficient for it while having learned nothing. I removed it and reported the seasonal drift as a measured limitation instead. A feature that cannot be fitted should not be in the model giving a false impression of handling seasonality.'));

children.push(H2('5.4  The uncomfortable result'));

children.push(P('A model should be compared against the cheapest rule that could replace it. Here that rule is one line of SQL.'));

children.push(table(
  [3600, 2100, 2100, 2060],
  [
    ['Targeting rule', 'Volume touched', 'Returns reached', 'Precision'],
    ['Target all COD', '64.2%', '93.3%', '33.1%'],
    ['Model, top 6 deciles', '60.1%', '93.4%', '35.4%'],
    ['Model, top 4 deciles', '40.1%', '77.9%', '44.2%'],
    ['Model, top 2 deciles', '20.1%', '48.9%', '55.3%']
  ],
  [AL, AR, AR, AR],
  { highlight: 1 }
));

children.push(SP(130));

children.push(callout(
  'What this means, stated plainly',
  [
    new Paragraph({
      spacing: { after: 90, line: 288 },
      children: [R('At broad targeting depth the model is worth almost nothing. It reaches 93.4% of returns against 93.3% for a filter on payment mode, a 2.3-point precision gain for the entire cost of building, serving, monitoring and recalibrating a model.', { size: 20 })]
    }),
    new Paragraph({
      spacing: { after: 0, line: 288 },
      children: [R('The model earns its keep only where touching a shipment is expensive. At the top two deciles it reaches 48.9% of returns at 55.3% precision, which is 1.7 times the precision of the blanket rule. That is the regime where a phone call rather than a message becomes affordable. The recommendation is built around this split, and it is the opposite of the conclusion I expected when I started.', { size: 20 })]
    })
  ],
  OKC, 'E8F3EC'
));

children.push(SP(260));

// ---- 6. Economics ---------------------------------------------------------
children.push(H1('6.  The economics'));

children.push(H2('6.1  The model'));
children.push(P('A pre-dispatch confirmation costs about ₹2.49 per order at published list price and avoids a return that costs about ₹249 in direct logistics terms. A hundred-to-one ratio looks decisive until the third term is added.'));

children.push(P([R('Net benefit per intervened shipment =', { bold: true, size: 21 })], { before: 100, after: 40 }));
children.push(table(
  [3100, 1100, 6000],
  [
    ['Term', 'Sign', 'Meaning'],
    ['p × r × C', '+', 'Probability of return × effectiveness × cost of a return'],
    ['k × (1−p) × M', '−', 'Cancellation rate × orders that would have delivered × margin lost'],
    ['c', '−', 'Cost of the intervention itself']
  ],
  [AL, AC, AL]
));

children.push(SP(130));
children.push(P([
  R('The middle term is the one that matters and the one nobody publishes. ', { bold: true, size: 21 }),
  R('A confirmation message that reaches a genuine buyer hands them an easy exit. Some will take it. A cancellation before dispatch is better than a return, because no freight is spent, but it is worse than a delivery, because the sale is lost. Vendor materials advertise effectiveness and are silent on cancellation.', { size: 21 })
]));

children.push(H2('6.2  Break-even risk level'));

children.push(table(
  [2400, 2400, 2400, 2660],
  [
    ['Effectiveness', 'Cannibalisation', 'Break-even risk', 'Implied targeting'],
    ['15%', '1.0%', '12.1%', 'All COD'],
    ['15%', '5.0%', '28.6%', 'Upper COD deciles'],
    ['25%', '1.0%', '7.4%', 'All COD'],
    ['25%', '3.0%', '13.6%', 'All COD'],
    ['25%', '5.0%', '18.9%', 'Upper COD deciles'],
    ['35%', '3.0%', '10.0%', 'All COD'],
    ['45%', '5.0%', '11.3%', 'All COD']
  ],
  [AR, AR, AR, AL],
  { highlight: 4 }
));

children.push(SP(130));
children.push(P('Effectiveness moves the answer a little. Cannibalisation moves it a lot. Holding effectiveness at 25% and raising cannibalisation from 1% to 5% shifts break-even from 7.4% to 18.9%, which is the difference between intervening on every COD order and intervening on roughly the top 40%.'));

children.push(H2('6.3  Optimal depth and its sensitivity'));

children.push(table(
  [2500, 2700, 2300, 2360],
  [
    ['Cannibalisation', 'Optimal depth', 'Volume touched', 'Net benefit'],
    ['0.0%', 'Deciles 10–4', '70%', '₹3.00L'],
    ['1.0%', 'Deciles 10–5', '60%', '₹2.66L'],
    ['3.0%', 'Deciles 10–6', '50%', '₹2.10L'],
    ['5.0%', 'Deciles 10–7', '40%', '₹1.67L'],
    ['8.0%', 'Deciles 10–8', '30%', '₹1.22L']
  ],
  [AR, AL, AR, AR],
  { highlight: 3 }
));

children.push(SP(130));

children.push(callout(
  'A robust decision with a fragile dial',
  [
    new Paragraph({
      spacing: { after: 90, line: 288 },
      children: [
        R('The feature stays net positive across the entire plausible range of cannibalisation. ', { bold: true, size: 20 }),
        R('Building it is a safe decision and does not need the experiment to justify it.', { size: 20 })
      ]
    }),
    new Paragraph({
      spacing: { after: 0, line: 288 },
      children: [
        R('The optimal depth is not robust at all. ', { bold: true, size: 20 }),
        R('It moves from 70% of volume to 30% as cannibalisation rises from zero to eight per cent, and net benefit falls by 59%. Choosing a depth in advance and shipping it risks leaving most of the available value unclaimed, or spending well past the point where it pays. That is why the experiment below is sized on the cancellation guardrail rather than on the headline metric.', { size: 20 })
      ]
    })
  ],
  ACCENT, TIP
));

children.push(SP(150));

children.push(H2('6.4  Scaling, and what the scaling is worth'));

children.push(P('Two rules have to be priced separately, because they are not the same population. The decile optimum touches 50.1% of shipments and yields ₹7.16 each. Tier 1 as actually recommended fires on every COD order, 64.2% of shipments, and yields ₹6.85. Shipping the simple rule forgoes 4.3% of the available net benefit.'));

children.push(SP(110));
children.push(table(
  [3400, 1800, 2000, 1900, 1460],
  [
    ['Rule', 'Volume', 'Net benefit', 'Per shipment', 'Model?'],
    ['Tier 1 as shipped: all COD', '64.2%', '₹2.01L', '₹6.85', 'No'],
    ['Optimum: deciles 6–10', '50.1%', '₹2.10L', '₹7.16', 'Yes']
  ],
  [AL, AR, AR, AR, AC],
  { highlight: 1 }
));

children.push(SP(130));
children.push(P([
  R('I take that trade deliberately. ', { bold: true, size: 21 }),
  R('4.3% of net benefit buys the removal of a scoring service from the request path: nothing to build, serve, monitor or recalibrate, and a rule any engineer can read in one line. Had the gap been twenty per cent the decision would go the other way, and it is worth recomputing whenever the cost parameters move.', { size: 21 })
]));

children.push(SP(130));
children.push(P('Scaling the shipped rule against disclosed platform volume of 216 million transactions on a trailing twelve-month basis gives of the order of ₹148 crore of annual seller saving, and roughly ₹35 crore of annual platform fee revenue at ₹2.49 per touched order.'));

children.push(callout(
  'Treat the crore figures with suspicion, including mine',
  'That scale-up assumes the simulated category, payment and tier mix matches the platform’s actual book. It does not, and it cannot be verified from outside. The per-shipment figure of ₹6.85 is the result; the crore figures are an order-of-magnitude illustration. For context, ₹35 crore against roughly ₹2,024 crore of FY26 revenue is a low single-digit percentage: material, sitting in the emerging-business segment that grew around 70% year on year, but not transformative on its own. I would rather state that than quote a large number without its denominator.',
  CRIT, 'FBEAE6'
));

children.push(SP(260));

// ---- 7. Recommendation ----------------------------------------------------
children.push(H1('7.  Recommendation'));

children.push(P('Two tiers, because the analysis showed that the cheap intervention does not need a model and the expensive one does.'));

children.push(H2('Tier 1  ·  All COD, automated message'));
children.push(table(
  [2700, 7860],
  [
    ['Element', 'Specification'],
    ['Trigger', 'payment_mode = \'COD\'. No model in the request path.'],
    ['Action', 'One-tap WhatsApp confirmation of order and delivery address before label generation.'],
    ['Hold rule', 'No response within 12 hours ships anyway. Explicit cancel marks for RTO immediately, saving the forward leg.'],
    ['Coverage', '64.2% of volume, reaching 93.3% of returns.'],
    ['Cost', '₹2.49 per order. Break-even at 13.6% risk against a 29.3% COD base rate.'],
    ['Net benefit', '₹6.85 per shipment, against ₹7.16 at the decile optimum.'],
    ['Why no model', 'The model adds 2.3 points of precision here. The 4.3% of net benefit forgone is worth less than removing a scoring service from the request path.']
  ],
  [AL, AL]
));

children.push(SP(150));

children.push(H2('Tier 2  ·  Deciles 9–10, escalated contact'));
children.push(table(
  [2700, 7860],
  [
    ['Element', 'Specification'],
    ['Trigger', 'Risk decile 9 or 10, by rank rather than absolute probability, because rank is stable under seasonal drift.'],
    ['Action', 'Voice or IVR confirmation, or a prepaid-conversion offer carrying a small discount.'],
    ['Coverage', '20.1% of volume, reaching 48.9% of returns at 55.3% precision.'],
    ['Why a model here', 'Precision is 1.7× the blanket rule, so a contact costing several times ₹2.49 can still clear the bar here when it would not at Tier 1 depth.'],
    ['Recalibration', 'Weekly during festive periods, monthly otherwise.']
  ],
  [AL, AL]
));

children.push(SP(170));

children.push(H2('What would change this recommendation'));
children.push(...bullets([
  [R('Cannibalisation above 5%. ', { bold: true, size: 21 }), R('Narrow Tier 1 from all COD to deciles 7–10 and re-run the depth optimisation.', { size: 21 })],
  [R('Cannibalisation above 8%. ', { bold: true, size: 21 }), R('Restrict Tier 1 to deciles 8–10, and make the prepaid-conversion incentive the primary lever rather than confirmation messaging. Conversion removes the cash-at-the-door decision; confirmation prompts it.', { size: 21 })],
  [R('Effectiveness below 15%. ', { bold: true, size: 21 }), R('Break-even rises past 21% at realistic cancellation rates, which excludes the lower COD deciles entirely.', { size: 21 })],
  [R('A materially higher messaging cost. ', { bold: true, size: 21 }), R('At ₹2.49 the 4.3% that Tier 1 forgoes is cheaper than running a model. If per-message cost rose several times over, volume would carry real cost and precision would start to matter at Tier 1 depth. I have not sized that crossover, because it turns on the platform’s own serving and monitoring cost, which is not observable from outside.', { size: 21 })]
]));

children.push(SP(170));

children.push(H2('The experiment'));

children.push(table(
  [3400, 3400, 3760],
  [
    ['Parameter', 'Value', 'Reasoning'],
    ['Population', 'All COD orders', 'The Tier 1 rule as shipped, not the decile optimum'],
    ['Baseline RTO rate', '33.1%', 'Sept test month; §3.2’s 29.3% is the six-month COD figure'],
    ['Primary metric', 'RTO rate', 'Detect a 25% relative cut'],
    ['Primary sizing', '471 per arm', 'Not binding'],
    ['Guardrail metric', 'Pre-dispatch cancellation', 'The parameter that sets depth'],
    ['Guardrail sizing', '861 per arm', 'Binding requirement'],
    ['Enrolment', '1 full week', 'Whole weeks only'],
    ['Maturation wait', '17 days', '95th percentile RTO closure'],
    ['Total duration', '~4 weeks', 'Enrolment plus maturation']
  ],
  [AL, AR, AL],
  { highlight: 6 }
));

children.push(SP(150));

children.push(P([R('Four design points that are easy to get wrong', { bold: true, size: 22, color: ACCENT })], { before: 100, after: 80 }));

children.push(...bullets([
  [R('Test the population you will ship to. ', { bold: true, size: 21 }), R('The test runs on all COD orders, which is Tier 1 as recommended, not on the deciles 6–10 optimum. Both the effect size and the cancellation rate vary with risk, so a test run on a higher-risk slice would overstate both for the rule actually deployed. This is a quiet and common error.', { size: 21 })],
  [R('The guardrail governs the sample size, not the headline metric. ', { bold: true, size: 21 }), R('Sizing on the RTO effect alone needs 471 shipments per arm. That test would reach significance on the number everyone looks at while leaving the cancellation rate far too imprecise to choose a targeting depth, which is the decision the test exists to inform.', { size: 21 })],
  [R('Enrolment is not duration. ', { bold: true, size: 21 }), R('Returns take a median of 11 days and a 95th percentile of 17 days to close, computed from the data rather than assumed. Reading results at the end of enrolment counts in-flight shipments as non-returns and understates RTO in both arms, biased toward control because recovered orders close sooner. Analyse a fixed cohort after it has matured, not a rolling window.', { size: 21 })],
  [R('Randomise at the buyer level, not the shipment level. ', { bold: true, size: 21 }), R('A buyer with several orders in the window would otherwise receive confirmation messages for some and not others, contaminating both arms and confusing the buyer.', { size: 21 })]
]));

children.push(new Paragraph({ children: [new PageBreak()] }));

// ---- 8. Limitations -------------------------------------------------------
children.push(H1('8.  Limitations'));

children.push(P('Stated plainly, because a portfolio piece that hides its weaknesses is worth less than one that finds them first.'));

children.push(...bullets([
  [R('The data is simulated. ', { bold: true, size: 21 }), R('This is the binding limitation and no amount of method compensates for it. The analysis demonstrates technique and sizes an opportunity using published rates. It is not evidence about any company’s actual performance.', { size: 21 })],
  [R('Two model features are unrealistically clean. ', { bold: true, size: 21 }), R('Buyer phone reachability and pincode serviceability are exact latent values here. In production both would be modelled estimates built from historical outcomes, and therefore noisier. Real-world AUC should be expected below 0.82. The decile ordering is the robust part; the absolute AUC is not.', { size: 21 })],
  [R('Effectiveness is assumed, not measured. ', { bold: true, size: 21 }), R('The 25% central case sits below vendor claims of up to 45% and near an independently reported 32% recovery figure, but it remains an assumption carried through every rupee figure in Section 6.', { size: 21 })],
  [R('Margin is a flat 20% of order value. ', { bold: true, size: 21 }), R('Real contribution margin varies widely by category and seller. A fashion seller at 55% margin and an electronics reseller at 8% would reach materially different optimal depths.', { size: 21 })],
  [R('No competitive or behavioural response is modelled. ', { bold: true, size: 21 }), R('If confirmation messaging becomes universal, buyers habituate and both effectiveness and cancellation rates will move. The analysis is a snapshot, not a forecast.', { size: 21 })],
  [R('The response-latency tail is thin. ', { bold: true, size: 21 }), R('Only 285 failures fall beyond 24 hours, so that bucket is unstable and I have not drawn conclusions from it.', { size: 21 })]
]));

children.push(SP(170));

children.push(H2('What I would do with real data access'));
children.push(...bullets([
  'Validate the simulated rates against a real sample before trusting any rupee figure in Section 6.',
  'Measure cannibalisation directly, which is the single highest-value unknown in the entire analysis.',
  'Add courier-level and lane-level effects, which this dataset carries only crudely.',
  'Test whether buyer risk transfers across sellers. If it does, a platform-level buyer score is a far stronger asset than any single seller could build, and it is defensible in a way a per-seller model is not.',
  'Interview sellers about why they do not already act on failure notifications, since the four-to-twelve-hour response mode suggests a workflow problem rather than an awareness problem.'
]));

children.push(SP(260));

// ---- Appendix A -----------------------------------------------------------
children.push(H1('Appendix A  ·  Calibration sources'));

children.push(P('Every simulation parameter traces to a published figure. Where sources disagreed, the conflict is noted rather than smoothed over.'));

children.push(table(
  [3500, 2300, 4760],
  [
    ['Parameter', 'Value used', 'Source'],
    ['COD share of orders', '64%', 'ET Prime Research, reported 60–65%'],
    ['COD RTO rate', '25–30% band', 'Razorpay COD guide; Qikink order data (416,887 shipments, 2026)'],
    ['Prepaid RTO rate', '1.5–5.3% band', 'Qikink 1.5%; Razorpay 2–3%; ClickPost 2–5.28%'],
    ['Category ordering', 'Relative only', 'Category benchmark table, 2025–26; absolute level rejected, see 2.1'],
    ['First-attempt success', '71.6%', 'Blended industry FADSR'],
    ['NDR recovery rate', '30–40%', 'Automated NDR management, reported 32.4%'],
    ['Response-time effect', 'Steep decay', 'Contact within 15 min → 44%; beyond 4 hrs → under 14%'],
    ['One-way delivery cost', '₹85', 'GoKwik'],
    ['Packaging cost', '₹15', 'GoKwik'],
    ['COD collection cost', '₹30', 'GoKwik'],
    ['Working capital drag', '1.5% per month', 'GoKwik'],
    ['Cost per RTO, all-in', '₹300–850', 'Multiple; includes CAC'],
    ['Intervention cost', '₹2.49 per order', 'Shiprocket Engage published pricing'],
    ['Effectiveness range', '15–45%', 'Engage 360 claims up to 45%; checkout case study 20%'],
    ['Tier 2/3 shipment share', '62%', 'Redseer India logistics, January 2026'],
    ['Platform volume', '216M TTM transactions', 'Shiprocket Q1 FY27 disclosures'],
    ['Platform revenue', '₹2,024 crore FY26', 'Shiprocket FY26 annual report']
  ],
  [AL, AL, AL]
));

children.push(SP(170));

children.push(H1('Appendix B  ·  Repository'));

children.push(table(
  [3500, 7060],
  [
    ['Path', 'Contents'],
    ['run_all.sh', 'Reproduces the entire analysis end to end from a fixed seed'],
    ['python/generate_dataset.py', 'Simulation with per-cell calibration solver'],
    ['python/risk_model.py', 'Risk model, three-way split, Platt calibration, drift analysis'],
    ['python/experiment_design.py', 'Power and precision sizing, scaled business case'],
    ['sql/01_schema.sql, 02_load.sql', 'Star schema with funnel logic as constraints; load with six integrity checks'],
    ['sql/03_funnel.sql', 'Funnel, payment mode, cost layering, failure reasons'],
    ['sql/04_segmentation.sql', 'Category, tier, value, buyer history, concentration, confound control'],
    ['sql/05_risk_deciles.sql', 'Decile lift, cumulative capture, model versus baseline'],
    ['sql/06_economics.sql', 'Break-even grid, net benefit by depth, sensitivity'],
    ['dashboard/index.html', 'Published interactive dashboard'],
    ['docs/powerbi_build_spec.md', 'Power BI rebuild specification with DAX'],
    ['outputs/', 'Raw output of every query and script; source of every figure in this report']
  ],
  [AL, AL]
));

// ===========================================================================
// DOCUMENT
// ===========================================================================
const doc = new Document({
  creator: 'Rahul Jolly',
  title: 'Reducing Return-to-Origin Loss in Indian E-Commerce Logistics',
  description: 'Product analytics case study',
  numbering: {
    config: [{
      reference: 'dot',
      levels: [{
        level: 0,
        format: LevelFormat.BULLET,
        text: '•',
        alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 360, hanging: 220 } } }
      }]
    }]
  },
  styles: {
    default: {
      document: { run: { font: FONT, size: 21, color: INK }, paragraph: { spacing: { line: 288 } } },
      heading1: {
        run: { font: HEAD, size: 28, bold: true, color: INK },
        paragraph: { spacing: { before: 360, after: 150 }, keepNext: true }
      },
      heading2: {
        run: { font: HEAD, size: 23, bold: true, color: ACCENT },
        paragraph: { spacing: { before: 260, after: 100 }, keepNext: true }
      }
    }
  },
  sections: [{
    properties: {
      page: {
        size: { width: PAGE_W, height: PAGE_H, orientation: PageOrientation.PORTRAIT },
        margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN }
      }
    },
    children
  }]
});

Packer.toBuffer(doc).then(buf => {
  fs.writeFileSync(process.argv[2] || 'report.docx', buf);
  console.log('written:', process.argv[2] || 'report.docx', buf.length, 'bytes');
});
