# 04 — Analytics Methods and Metric Definitions (v2)

This document is the semantic source of truth for the six curated tools and
the report/eval contract in v2. It is intentionally carried forward unchanged
from v1: the v2 multi-agent refactor does not change metric definitions,
filters, denominators, or baseline values.

In v2, only the **Data Analyst Agent** invokes these tools. Insight Generator,
Report Generator, and Quality Checker consume the stored evidence and may not
recompute numbers or query the database. Their outputs are checked against the
same definitions and evidence paths by the guardrails in
[06-guardrails.md](06-guardrails.md).

Implementation SQL must match these definitions. All baseline numbers below
were computed from the loaded `retail_vn` schema on 2026-12-25 and are frozen
as reference values unless the dataset version changes.

## 1. Common scope and definitions

### 1.1 Source and clean-sales scope

- Dataset version: `retail_vn_online_retail_ii@1.0.0`.
- Fact table: `retail_vn.fact_invoice_lines` (1,044,848 rows, all source rows
  after cross-sheet dedupe, including cancellations, returns, zero/negative
  prices and non-product codes).
- **Clean-sales view:** `retail_vn.v_sales_lines`. It filters:
  - `is_non_product = false` (no postage, fees, vouchers, adjustments);
  - `is_cancellation = false`;
  - `is_return = false` (`quantity >= 0`; the view excludes negative lines);
  - `unit_price_vnd > 0`.
- The view includes all clean product lines, including guest lines
  (`customer_id IS NULL`).
- Currency: nominal VND, integer amounts. No inflation, VAT, discount, cost,
  or margin adjustments exist in the data.

Baseline for v1:

| Metric | Value |
| --- | ---: |
| Clean sale lines | 1,015,072 |
| Distinct invoices (baskets) | 39,517 |
| Identified customers (with at least one clean line) | 5,852 |
| Guest clean lines (`customer_id IS NULL`) | 226,882 |
| Clean units | 11,221,941 |
| Clean revenue | 591,028,663,200 VND |
| Clean product count | 4,725 |
| Date range | 2020-12-01 07:45 to 2022-12-09 12:50 (naive VN local time) |
| Fixed evaluation as-of date | 2022-12-10 (`max(invoice_date) + 1 day`) |

### 1.2 Time conventions

- `invoice_date` is the non-timezone local date; `invoice_ts` is naive local
  timestamp. Do not convert to UTC for calendar grouping.
- **Complete month:** any month from 2020-12 through 2022-11. There are 24
  complete months (2020-12, all of 2021, Jan–Nov 2022). December 2022
  (2022-12-01..2022-12-09) is **partial** and excluded from month rankings,
  month-over-month, and trend baselines unless explicitly requested.
- Day-of-week and hour profiles use all clean lines, including December 2022.
- `day_of_week`: ISO numbering, 1 = Monday ... 7 = Sunday.
- `quarter`: calendar quarter (1–4).
- `is_tet_period`: true within 7 days before through 7 days after Tet
  (2021-02-05..2021-02-19 and 2022-01-25..2022-02-08; 30 calendar days).
- `is_vn_public_holiday`: the 18 core public holiday dates in 2021–2022.
  Compensatory weekends/observed days are not modelled.
- Denominators for holiday comparisons use **calendar days**, not just days
  that have transactions.

### 1.3 Rounding and presentation

- Monetary values remain integer VND in tool payloads and claims.
- Percentages: compute with full precision; store/return `round(numeric, 2)`
  except support where 3 decimals are allowed. Keep at least the rounded value
  as the claim target; narrative rounding must be consistent with the
  validator tolerance (for example 63.61% may be shown as 63.6%).
- Do not compare nominal VND across years as if inflation-adjusted.

### 1.4 Benchmark caveat

The data is synthetic and derived from UK giftware wholesale. Seasonality,
holiday behavior, categories, and provinces are **not** evidence of real
Vietnamese consumer behavior. Tools and reports must include this caveat when
interpreting timing/holiday/Tet/province patterns.

## 2. Goal 1 — Product preferences

### Question served

Which products and categories drive revenue, units, and order presence? Do
results depend on a single invoice or one metric?

### Definitions

- Product = canonical `stock_code` joined to `dim_products`.
- `revenue_vnd = sum(line_amount_vnd)`.
- `units = sum(quantity)`.
- `invoice_count = count(DISTINCT invoice_id)` (invoices containing the
  product, not total line occurrences).
- Category shares use `dim_products.product_category` / `product_category_vi`.
- Rankings:
  - top by revenue: `revenue_vnd DESC, units DESC, stock_code ASC`;
  - top by units: `units DESC, revenue_vnd DESC, stock_code ASC`;
  - top by invoice count: `invoice_count DESC, revenue_vnd DESC, stock_code ASC`.
- `limit` default 10, range 1–20.
- Optional `category` filter restricts rankings to that `product_category`;
  category share table still covers all categories for context.
- Concentration: top 10 SKUs' revenue share, share of products with one
  invoice, and a warning if a top product's revenue is heavily concentrated in
  one invoice (e.g., product 23843 in v1).

### Tool result shape: `product_preferences`

```text
data:
  scope: {dataset_version, as_of_date, date_from, date_to, filters}
  totals: {revenue_vnd, units, invoice_count, product_count}
  top_by_revenue: [{stock_code, description, product_category,
                    product_category_vi, revenue_vnd, units, invoice_count,
                    invoice_share_pct, avg_unit_price_vnd}]
  top_by_units: [...]
  top_by_invoice_count: [...]
  categories: [{product_category, product_category_vi, revenue_vnd,
                revenue_share_pct, units, invoice_count}]
  concentration: {top10_revenue_share_pct, single_invoice_product_revenue_share_pct}
  caveats: [...]
```

### v1 reference values

Top products by revenue (all categories, clean sales, full range):

| Rank | Stock code | Description | Category | Revenue (VND) | Units | Invoices |
| ---: | --- | --- | --- | ---: | ---: | ---: |
| 1 | 22423 | REGENCY CAKESTAND 3 TIER | other_giftware | 9,932,528,100 | 26,519 | 3,918 |
| 2 | 85123A | WHITE HANGING HEART T-LIGHT HOLDER | lighting_candles | 7,845,297,900 | 94,839 | 5,464 |
| 3 | 85099B | JUMBO BAG RED RETROSPOT | bags_accessories | 5,489,990,100 | 97,350 | 4,013 |
| 4 | 23843 | PAPER CRAFT , LITTLE BIRDIE | stationery_party | 5,054,088,000 | 80,995 | **1** |
| 5 | 47566 | PARTY BUNTING | stationery_party | 4,451,879,400 | 28,216 | 2,674 |

Category revenue shares (sum to 100%):

| Category | Revenue (VND) | Share |
| --- | ---: | ---: |
| kitchen_dining | 138,113,222,400 | 23.37% |
| other_giftware | 94,946,959,800 | 16.06% |
| home_decor_storage | 91,083,865,200 | 15.41% |
| stationery_party | 74,617,689,600 | 12.63% |
| bags_accessories | 70,966,292,700 | 12.01% |
| lighting_candles | 53,574,375,000 | 9.06% |
| textiles | 29,961,142,800 | 5.07% |
| garden_outdoor | 16,553,274,300 | 2.80% |
| toys_kids | 13,640,913,300 | 2.31% |
| bath_beauty | 5,104,826,700 | 0.86% |
| pet_supplies | 2,466,101,400 | 0.42% |

Required caveat: SKU 23843 ranks fourth on revenue from a single invoice of
80,995 units; revenue rankings alone can be driven by wholesale outliers.
Compare revenue, units, and invoice presence before making preference claims.

### Validation rules

- Sum of category revenue equals total clean revenue (within 1 VND).
- Category share sums to 100.00% ±0.01 pp.
- Top lists ordered by the definition above and limited to `limit`.
- No non-product code appears.
- Tool output includes the single-invoice outlier caveat when present.

## 3. Goal 2 — Seasonal behavior

### Question served

Which months, quarters, weekdays, and hours have the highest activity? How do
flagged Vietnamese holiday/Tet windows compare with non-window days?

### Definitions

- Monthly profile: `date_trunc('month', invoice_date)` with revenue, distinct
  invoice count, and active identified customers. Mark each month complete or
  partial. Rankings use complete months only by default.
- Weekday profile: by ISO day 1–7, all clean lines; revenue, invoices, share.
  Include a warning about near-zero-closed days if present (Saturday in v1).
- Hour profile: `extract(hour from invoice_ts)` 0–23, all clean lines; revenue,
  invoices, share.
- Quarter profile: calendar quarter across the full range (include partial
  flag for 2020 Q4 and 2022 Q4? 2020 Q4 starts Dec 1; mark partial-quarter
  context explicitly; primary seasonal ranking uses months).
- Holiday comparison (when enabled):
  - **Tet window vs outside (years 2021–2022):** partition clean lines with
    `year IN (2021, 2022)` by `is_tet_period`. Divide revenue and invoice count
    by calendar days in each partition within the dataset range
    (2021-01-01..2022-12-09 = 708 days): Tet window = 30 days; outside = 678
    days.
  - **Public holiday days vs non-holiday days (2021–2022):** similarly divide
    by calendar days (18 public holiday dates vs 690 other days in range).
  - Calendar-day denominators come from `dim_calendar`; a day with no
    transactions still counts in its partition.
- `include_partial_months` default false. The profile output still provides
  all months with `is_complete_month` flags so the model can see current partial
  month data when requested.

### Tool result shape: `seasonal_profile`

```text
data:
  scope: {...}
  months: [{month_start, year, month, is_complete_month, revenue_vnd,
            invoice_count, active_customers, avg_order_value_vnd}]
  ranked_complete_months: [{month_start, revenue_vnd, invoice_count,
                             is_peak}]
  peak_month: {...}
  trough_complete_month: {...}
  quarters: [{year, quarter, revenue_vnd, invoice_count, partial_period}]
  weekdays: [{day_of_week, day_name, revenue_vnd, invoice_count, revenue_share_pct}]
  hours: [{hour, revenue_vnd, invoice_count, revenue_share_pct}]
  tet_comparison: {window_days, outside_days, window: {...}, outside: {...},
                   per_day: {revenue_ratio, invoice_ratio}}
  public_holiday_comparison: {...}
  caveats: [...]
```

### v1 reference values

Complete-month totals: 24 months, 572,563,865,100 VND across 38,701 invoices.
Top complete months by revenue:

| Month | Revenue (VND) | Invoices |
| --- | ---: | ---: |
| 2022-11 | 43,732,365,900 | 2,751 |
| 2021-11 | 43,070,403,600 | 2,719 |
| 2022-10 | 33,200,094,600 | 2,005 |
| 2021-10 | 32,940,530,100 | 2,244 |
| 2022-09 | 30,914,260,800 | 1,818 |

Weekday extremes (all clean lines):

| Day | Revenue (VND) | Invoices |
| --- | ---: | ---: |
| Thursday (4) — highest | 120,601,607,100 | 8,167 |
| Tuesday (2) | 116,648,340,300 | 7,147 |
| Monday (1) | 102,736,338,300 | 6,245 |
| Saturday (6) — lowest | 294,091,500 | 30 |
| Sunday (7) | 54,037,865,100 | 4,824 |

Hour peak: 12:00 — 83,882,180,400 VND, 6,369 invoices; next are 10:00
(75,363,027,300) and 13:00 (74,724,979,200).

Tet window (2021–2022, calendar-day denominators):

| Partition | Days | Invoices | Revenue (VND) | Invoices/day | Revenue/day (VND) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tet period | 30 | 1,239 | 16,479,123,300 | 41.3 | 549,304,110 |
| Outside Tet period | 678 | 36,611 | 550,516,420,800 | 54.0 | 811,971,122.12 |

Required interpretation: Tet-window activity is **lower** per day than outside
in this benchmark because seasonality is inherited from the source. This is a
benchmark pattern, not evidence about real Vietnamese Tet shopping.

### Validation rules

- Peak month comes from complete months only unless partial months requested.
- Weekday/hour shares sum to 100% ±0.01 pp; all observed buckets accounted for.
- Holiday comparison uses calendar-day denominators; day counts match
  `dim_calendar` within the 2021-01-01..2022-12-09 range (30/678 for Tet and
  18/690 for public holidays).
- Any report presenting Tet results includes the benchmark caveat and does not
  call the result real Vietnamese behavior.

## 4. Goal 3 — Customer segmentation

### Question served

How can identified customers be grouped into high-value, regular, occasional,
and inactive groups? How many customers and how much revenue does each group
represent?

### Definitions

- Scope: clean sales lines with `customer_id IS NOT NULL` (5,852 customers).
  Guest lines are excluded and must be reported as excluded (226,882 clean
  lines; guest revenue is not attributable to a customer segment).
- As-of date: **2022-12-10** (fixed dataset as-of; `max(invoice_date)+1`).
- Per identified customer:
  - `last_order_date = max(invoice_date)` (last clean sale line date);
  - `recency_days = as_of_date - last_order_date`;
  - `frequency = count(DISTINCT invoice_id)` (clean invoices);
  - `monetary_vnd = sum(line_amount_vnd)`.
- Parameters and defaults:
  - `inactive_days = 180` (range 1–730);
  - `high_value_percentile = 80` (range 50–99);
  - `regular_min_invoices = 3` (range 2–10).
- Monetary threshold: `p = percentile_cont(high_value_percentile/100) WITHIN
  GROUP (ORDER BY monetary_vnd)` over **active** customers only
  (`recency_days <= inactive_days`). This makes high-value a top-percentile
  active-spender definition, not a raw global threshold.
- Segment rules, applied in priority order:
  1. `inactive` if `recency_days > inactive_days` (regardless of past spend).
  2. `high_value` if active and `monetary_vnd >= p`.
  3. `regular` if active, not high-value, and `frequency >= regular_min_invoices`.
  4. `occasional` otherwise (active, not high-value, below regular frequency).
- Output segment summary: customer count, customer share, revenue sum,
  revenue share within identified-customer revenue, average recency, average
  frequency, average monetary, min/max maybe; plus computed threshold and
  parameter values.

### Tool result shape: `customer_segments`

```text
data:
  scope: {...}
  parameters: {as_of_date, inactive_days, high_value_percentile,
               regular_min_invoices, high_value_monetary_threshold_vnd}
  totals: {identified_customers, identified_revenue_vnd,
           total_clean_revenue_vnd, guest_clean_lines,
           guest_revenue_share_note}
  segments: [{segment, customers, customer_share_pct, revenue_vnd,
              revenue_share_pct, avg_recency_days, avg_frequency,
              avg_monetary_vnd, definition}]
  caveats: [...]
```

### v1 reference values (default parameters)

| Segment | Customers | Avg recency (days) | Avg frequency | Revenue (VND) | Revenue share |
| --- | ---: | ---: | ---: | ---: | ---: |
| high_value | 695 | 29.8 | 24.3 | 328,660,898,400 | 63.97% |
| regular | 1,863 | 50.4 | 6.5 | 101,962,887,000 | 19.85% |
| inactive | 2,381 | 421.4 | 2.6 | 69,170,824,500 | 13.46% |
| occasional | 913 | 62.0 | 1.5 | 13,953,649,500 | 2.72% |

Total: 5,852 identified customers; identified revenue 513,748,259,400 VND
(86.92% of total clean revenue). Guest clean lines 226,882 are excluded from
segmentation.

### Validation rules

- Segment customer counts sum to 5,852; revenue shares sum to 100% ±0.01 pp
  within identified revenue.
- All active customers have recency ≤ 180; inactive have > 180; high_value is a
  subset of active and meets the computed threshold; regular/occasional meet
  frequency rules.
- Report states guest exclusion and that segmentation is heuristic (no churn
  label, no predictive claim).

## 5. Goal 4 — Purchase trends

### Question served

Are revenue and order activity increasing or decreasing over time? How do
2021 and 2022 compare on a like-for-like basis?

### Definitions

- Monthly series uses complete months by default: 2020-12 through 2022-11
  (24 months). December 2022 is partial and excluded.
- Per month: revenue, distinct invoices, identified active customers,
  average order value `revenue_vnd / invoice_count` (AOV, numeric).
- MoM: percentage change vs previous month (first month = null).
- YoY: only months present in both adjacent years:
  - Jan–Nov 2021 vs Jan–Nov 2022 (11 like-for-like months);
  - Dec 2020 vs Dec 2021 (complete-month comparison).
- Baseline trend signal: **like-for-like Jan–Nov revenue change** and
  like-for-like invoice count change. Direction label:
  - `revenue_increasing` if Jan–Nov revenue change > +1.0%;
  - `revenue_decreasing` if < -1.0%;
  - `flat` otherwise.
  Also report invoice change and AOV change so "more revenue from fewer
  orders" is not hidden.
- Secondary diagnostic: last 3 complete months vs prior 3 complete months.
  This is **seasonal**, not a trend estimate; always labeled as such.
- All comparisons nominal; no inflation adjustment and no forecasts.

### Tool result shape: `purchase_trends`

```text
data:
  scope: {...}
  complete_month_count: 24
  monthly: [{month_start, year, month, revenue_vnd, invoice_count,
             active_customers, avg_order_value_vnd, mom_revenue_pct,
             is_complete_month}]
  like_for_like:
    {period: "Jan-Nov", revenue_2021_vnd, revenue_2022_vnd,
     revenue_change_pct, invoices_2021, invoices_2022,
     invoice_change_pct, avg_order_value_2021_vnd,
     avg_order_value_2022_vnd, avg_order_value_change_pct,
     direction}
  yoy_months: [{month, revenue_2021_vnd, revenue_2022_vnd, ...}]
  dec_comparison: {dec_2020_vnd, dec_2021_vnd, revenue_change_pct}
  last3_vs_prior3: {last3_months, prior3_months, revenue_change_pct,
                    label: "seasonal_diagnostic"}
  caveats: [...]
```

### v1 reference values (default complete months)

- Complete months: 2020-12..2022-11, revenue **572,563,865,100 VND**,
  invoices **38,701**.
- Like-for-like Jan–Nov 2021 → Jan–Nov 2022:
  - revenue: 258,852,552,300 → 266,340,240,600 VND, **+2.89%**;
  - invoices: 18,077 → 17,407, **-3.71%**;
  - AOV rises approximately +6.85% (computed from revenue/invoices).
  - Direction label: `revenue_increasing` (revenue > +1%).
- December comparison: Dec 2020 24,033,119,100 → Dec 2021 23,337,953,100 VND,
  **-2.89%**.
- Last 3 complete months (Sep–Nov 2022) 107,846,721,300 vs prior 3 (Jun–Aug
  2022) 64,608,893,400 → +66.92% (seasonal diagnostic; do not call it a trend).
- Peak months are Nov 2022 / Nov 2021; monthly series includes strong Q4
  seasonality.

### Validation rules

- Complete months count = 24; Dec 2022 excluded unless requested.
- Like-for-like comparisons use identical month sets and exclude partial Dec
  2022.
- Report distinguishes revenue change from invoice volume and AOV; caveat
  states nominal VND, seasonality, and no forecast/causal claim.

## 6. Goal 5 — Anomaly detection

### Question served

Which unusually large orders, unusual quantities/prices, or abnormal
purchasing-frequency patterns should an analyst review? Which operational
flags exist outside clean sales?

### Definitions

Anomalies are **review candidates**, not proven fraud or errors. Two layers:

#### 6.5.1 Operational flags (from `fact_invoice_lines`, not view)

Count and amount summaries for rows with:

- `is_cancellation` (19,165 rows);
- `is_return` (22,557);
- `is_zero_price` (6,024);
- `is_negative_price` (5);
- `is_adjustment` (6);
- non-product stock codes joined from `dim_products.is_non_product` (5,828).

These are excluded from clean sales by design; report them separately as
operational anomalies, not as product demand.

#### 6.5.2 Statistical candidates on clean sales

1. **Order-value outliers** — per invoice total `amount_vnd = sum(line_amount_vnd)`
   for clean sales. Compute `y = ln(amount_vnd)`. Flag invoices with
   `y > Q3(y) + 3 * (Q3(y) - Q1(y))`. No separate normal fit; robust IQR on
   log scale. Return count and top `top_n` by amount descending.
   - v1 reference: `Q1 ≈ 15.3282`, median log ≈ 16.0187, `Q3 ≈ 16.4964`,
     `IQR ≈ 1.1682`, log fence ≈ 20.0010; **35 invoices** flagged.
   - Top v1 orders: `581483` = 5,054,088,000 VND (1 line, 80,995 qty);
     `541431` = 2,315,508,000 VND (1 line, 74,215 qty); `574941` =
     1,588,228,200 VND (101 lines, 14,149 qty); `576365` = 1,519,617,300 VND;
     `533027` = 1,495,349,700 VND.
2. **SKU-quantity outliers** — for each `stock_code` with at least 20 clean
   lines and positive quantities, compute line-quantity `Q1`/`Q3` for that SKU;
   flag lines where `quantity > Q3_sku + 3 * (Q3_sku - Q1_sku)`. SKUs with
   fewer than 20 lines are not scored. Return per-SKU flagged count and top
   `top_n` lines by quantity descending (include stock_code, description,
   invoice_id, quantity, SKU fence).
3. **SKU price-deviation candidates** — for each SKU with at least 20 clean
   lines and positive median unit price, compute `median_price_sku`; flag lines
   where `abs(unit_price_vnd - median_price_sku) / median_price_sku >= 0.5`
   (at least 50% away from the SKU median). Return count and top `top_n` lines
   by percentage deviation descending. These may be legitimate discounts or
   data issues; label as candidates.
4. **Customer frequency bursts** — for each identified customer, build distinct
   `(invoice_id, invoice_date)` from clean sales. Define `max_7d_invoices` as
   the maximum number of distinct invoices in any rolling 7-calendar-day window
   starting on one of their invoice dates: invoices with date in
   `[start_date, start_date + 6 days]`. Compute the 99th percentile of
   `max_7d_invoices` across identified customers; threshold = `max(3,
   ceil(percentile_99))`. Flag customers with `max_7d_invoices >= threshold`;
   return count and top `top_n` by `max_7d_invoices` descending then total
   invoices descending. This is a frequency review list, not a churn/fraud
   label.

`top_n` default 10, range 1–20. Counts are over the full clean dataset; only
candidate lists are truncated to `top_n`.

#### Tool result shape: `detect_anomalies`

```text
data:
  scope: {...}
  operational_flags: {cancellation: {line_count, amount_vnd}, return: {...},
                      zero_price: {...}, negative_price: {...},
                      adjustment: {...}, non_product: {...}}
  thresholds: {order_log: {q1, median, q3, iqr, fence}, sku_min_lines: 20,
               price_deviation_min_pct: 50, frequency_burst_p99: ..., ...}
  order_value_outliers: {count, candidates: [...]}
  sku_quantity_outliers: {flagged_line_count, flagged_sku_count, candidates: [...]}
  price_deviation_candidates: {count, candidates: [...]}
  frequency_bursts: {customer_count, threshold_max_7d_invoices, candidates: [...]}
  caveats: [...]
```

### Validation rules

- Flag counts for operational flags match `fact_invoice_lines` for this
  dataset version.
- Statistical counts and candidate ordering recompute from the stated method.
- Report never calls candidates fraud; includes caveat that wholesale/outlier
  orders are legitimate and thresholds are conventional.
- Order outlier top list includes at least invoice 581483 in v1.

## 7. Goal 6 — Market basket analysis

### Question served

Which product combinations appear together in invoices more often than
expected? What are support, confidence, and lift?

### Definitions

- Basket = distinct `(invoice_id, stock_code)` from `v_sales_lines` for the
  full range. `N = 39,517` baskets, 4,725 items.
- Pair support:
  `support({A,B}) = invoice_count(A and B) / N`.
- Directional rule confidence:
  `confidence(A -> B) = invoice_count(A and B) / invoice_count(A)`.
- Lift:
  `lift(A -> B) = confidence(A -> B) / support({B})
   = (invoice_count(A and B) * N) / (invoice_count(A) * invoice_count(B))`.
- Directional rules are generated for both orders of each pair above support
  threshold.
- Defaults and ranges:
  - `min_support`: 0.005 (range 0.001–0.1);
  - `min_confidence`: 0.2 (range 0.05–1.0);
  - `min_lift`: 1.5 (range 1.0–20.0);
  - `top_n`: 20 (range 1–50).
- `top_pairs`: pairs with `support >= min_support`, sorted by
  `invoice_count DESC, stock_code_a ASC, stock_code_b ASC`, limited `top_n`.
- `top_rules`: directed rules with support >= min_support, confidence >=
  min_confidence, lift >= min_lift, sorted by `lift DESC, confidence DESC,
  support DESC, antecedent ASC, consequent ASC`, limited `top_n`.
- Items with zero/one invoice naturally fail support thresholds.
- v1 computes 2-item pairs/directed rules only. Three-item itemsets via
  FP-Growth/Apriori are an extension; the pair layer is the benchmark baseline
  and is sufficient for "frequently purchased together" combinations.

### Performance note and required precomputed stats

A live self-join of 1,015,072 clean lines to count all pairs takes about 35 s
in PostgreSQL and violates the 5 s SQL timeout. Therefore `market_basket` must
read precomputed, versioned statistics (refreshed when the dataset is loaded):

- `retail_vn.basket_item_stats(stock_code PK, invoice_count INTEGER NOT NULL)`
  — number of clean baskets containing each SKU.
- `retail_vn.basket_pair_stats(stock_code_a, stock_code_b, invoice_count,
  PRIMARY KEY (stock_code_a, stock_code_b), CHECK stock_code_a <
  stock_code_b)` — precomputed for pairs with `invoice_count >= 10` (covers
  min_support down to 0.001 at N=39,517; threshold count 40). Index on
  `invoice_count DESC`.
- Both tables are derived only from `v_sales_lines`; grants SELECT to
  `retail_agent_ro`. Tool query filters pairs by `ceil(min_support * N)`, joins
  item stats for denominator counts, and returns results quickly. If the
  tables are missing, the tool fails with `MARKET_BASKET_STATS_MISSING` and a
  rebuild hint; it must not fall back to the 35 s join.
- Rebuild method (set-based SQL wrapped in a refresh script or a materialized
  view): build distinct basket items, item counts from them, pair counts via
  self-join grouped with `HAVING count(*) >= 10`. Run with app/owner role
  outside agent runs. Validate pair count at default threshold: **4,293 pairs**
  have support ≥ 0.005. The v1 implementation already provides
  `scripts/dataset/setup_analytics_prereqs.py`; v2 reuses these precomputed
  relations and never falls back to a live pair join.

### Tool result shape: `market_basket`

```text
data:
  scope: {...}
  baskets: 39517
  items: 4725
  parameters: {min_support, min_confidence, min_lift, top_n}
  top_pairs: [{stock_code_a, stock_code_b, invoice_count, support,
               support_pct, confidence_a_to_b, confidence_b_to_a,
               lift_a_to_b, lift_b_to_a}]
  top_rules: [{antecedent, consequent, invoice_count, support,
               confidence, lift}]
  pair_count_at_support: 4293
  rules_returned: ...
  caveats: [...]
```

### v1 reference values (top 5 pairs by invoice count)

| A | B | Invoices | Support | Conf A→B | Conf B→A | Lift A→B |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 22386 | 85099B | 1,428 | 3.614% | 63.61% | 35.58% | 6.264 |
| 21931 | 85099B | 1,328 | 3.361% | 57.02% | 33.09% | 5.615 |
| 21733 | 85123A | 1,242 | 3.143% | 70.57% | 22.73% | 5.104 |
| 20725 | 20727 | 1,202 | 3.042% | 39.33% | 51.13% | 6.611 |
| 21212 | 84991 | 1,197 | 3.029% | 38.39% | 56.28% | 7.132 |

Required caveats: association is co-occurrence, not causation; low-support
rules are noisier; SKU-level pairs reflect this giftware catalogue's
assortment; items with outliers still count as one basket regardless of
quantity.

### Validation rules

- Denominators: `N = 39,517`, item counts from clean distinct baskets; pair
  counts match `basket_pair_stats` and recomputation from `v_sales_lines`.
- Support/confidence/lift recomputed from returned counts; support in [0,1];
  confidence in [0,1]; lift > 0.
- Top pairs/rules ordering matches definitions; thresholds respected.
- If `basket_pair_stats` is absent, tool errors with the explicit missing-stats
  code (eval checks this error path separately).

## 8. Cross-goal consistency rules

- Use the same clean-sales view for all six goals; do not mix `fact` totals
  into clean product insights without labeling them.
- Product/category sums equal clean revenue; segment revenue equals
  identified-customer share of clean revenue (guest excluded); monthly series
  reconciles to clean revenue when all months (including Dec 2022 partial) are
  included; complete-month totals sum to 572,563,865,100 VND.
- Each tool output includes `scope.dataset_version`; a report mixing evidence
  with different dataset versions is invalid.
- Currency labels: `VND` always; avoid `$` for dataset amounts (model price
  estimates in docs are USD only for operational cost).
- Report must never imply real Vietnamese consumer behavior, causal effects,
  profit, or forecasts.

## 9. Baseline reference JSON generation

Run the existing baseline generator against the frozen DB to write or refresh
`evals/agent/expected_v1.json` from tool outputs and cross-check the reference
values in this document. Any difference between a tool output and the tables
above is a bug or a definition change requiring review and a new
dataset/tools version. See [09-evaluation-harness.md](09-evaluation-harness.md).
