# Vietnam-localised Online Retail II benchmark

Version: `1.0.0` · Dataset id: `retail_vn_online_retail_ii`

AI agent and harness design docs that consume this dataset are in
[`docs/agent/README.md`](agent/README.md).

## 1. Purpose

This dataset is a **database-ready, Vietnam-localised benchmark derived from
UCI Online Retail II**. It exists so analysis methods can be compared on a
known statistical structure while working with Vietnamese currency, calendar,
geography, and product-category metadata.

It is a **synthetic benchmark**, not real purchasing data from Vietnam. Do not
use it to make claims about actual Vietnamese consumers or markets. It keeps
the source retailer's purchasing structure on purpose.

Use it for: product co-purchase analysis, seasonality analysis, RFM-style
customer segmentation, spending trends, anomaly rules, and market-basket
association rules.

## 2. At a glance

| Item | Value |
| --- | --- |
| Source file | `data/online_retail_II.xlsx` |
| Source rows | 1,067,371 |
| Source sheets | `Year 2009-2010` (525,461), `Year 2010-2011` (541,910) |
| Canonical fact rows | **1,044,848** |
| Cross-sheet duplicate copies removed | 22,523 |
| Distinct invoices | 53,628 |
| Distinct identified customers | 5,942 |
| Guest lines (`customer_id IS NULL`) | 235,287 |
| Products / stock codes | 5,131 |
| Date range | 2020-12-01 07:45:00 to 2022-12-09 12:50:00 |
| Currency | VND (`BIGINT`, no decimals) |
| Fixed FX rate | 1 GBP = 30,000 VND |
| Calendar days | 739 |
| Processed outputs | `data/processed/` |
| Manifest | `data/processed/dataset_manifest.json` |

Processed files:

| File | Rows | Contents |
| --- | ---: | --- |
| `data/processed/fact_invoice_lines.csv.gz` | 1,044,848 | Invoice-line fact table |
| `data/processed/dim_products.csv.gz` | 5,131 | Product, category, service/seasonal flags |
| `data/processed/dim_customers.csv.gz` | 5,942 | Synthetic province and region per customer |
| `data/processed/dim_calendar.csv.gz` | 739 | Date attributes, Vietnamese holiday flags |
| `data/processed/dataset_manifest.json` | — | Counts, hashes, transforms, invariant checks |

## 3. Design: hybrid approach

The chosen design is **Approach C: structure-preserving remap plus Vietnam
metadata**. All changes are deterministic. Statistical invariants are checked
by `scripts/dataset/validate_dataset.py`; 20 checks pass.

### 3.1 What is preserved

- Row-level transform multiset (0 mismatches in both directions).
- Invoice count, invoice line-count distribution, and quantity distribution.
- Weekday and hour distributions; month shares (max drift **0.0 percentage
  points**).
- Price distribution up to the fixed FX scale, including zero and negative
  price lines.
- Customer identity, guest/null pattern, and per-customer revenue ordering.
- Top 20 market-basket product pairs by invoice count (exact match).
- Cancellation, return, zero-price, negative-price, adjustment, and
  non-product flags.

### 3.2 What changes

**Cross-sheet deduplication.** The two source sheets overlap around
2010-12-01 to 2010-12-09. A row that occurs in both sheets is kept
`max(count_sheet1, count_sheet2)` times. This removes 22,523 duplicate copies
and keeps 1,044,848 rows. Repeated identical rows **within one sheet** (11,812
rows relative to a fully distinct set) are kept because they can represent
separate physical line entries; use your own dedupe rule if an analysis
requires it. `source_sheet` shows the sheet a canonical row was taken from
(sheet 1 wins when both contain the same row).

**Stock-code normalisation.** `stock_code` is trimmed and upper-cased. This
merges 173 case/whitespace variants: 5,304 raw codes become 5,131 canonical
codes. Product-level associations therefore use canonical codes. Product
descriptions collapse internal whitespace; the dimension uses the most
frequent description per code, falling back to `Unknown`.

**Currency.** Prices are multiplied by a single fixed rate of 30,000 VND per
GBP and rounded to the nearest integer VND. There is no period-specific FX.
`line_amount_vnd = quantity * unit_price_vnd`, with no extra rounding. Values
are not VAT-adjusted. Observed positive unit prices range from 30 VND
(source `0.001` GBP) to 1,169,100,000 VND; negative adjustments reach
-1,607,830,800 VND.

**Calendar.** Every timestamp is shifted by 4,018 days (574 weeks, or 11
calendar years). This range has an identical leap-day pattern after the shift,
so each date lands on the same month, day, weekday, and time of day 11 years
later. Timestamps are naive local Vietnam time (`Asia/Ho_Chi_Minh`); no UTC
conversion is stored.

**Geography.** The source `Country` column is dropped. `dim_customers` and the
fact's customer join provide a synthetic province/region for each identified
customer. Assignment is a deterministic MD5 hash of the customer id mapped to
weighted buckets; it is independent of spending and is not an estimate of real
regional demand. Guest lines (`customer_id IS NULL`) have no province.

| Province | Region | Weight per 1,000 |
| --- | --- | ---: |
| Ho Chi Minh City | Mien Nam | 288 |
| Ha Noi | Mien Bac | 230 |
| Hai Phong | Mien Bac | 52 |
| Da Nang | Mien Trung | 46 |
| Can Tho | Mien Nam | 35 |
| Dong Nai | Mien Nam | 46 |
| Binh Duong | Mien Nam | 46 |
| Ba Ria - Vung Tau | Mien Nam | 23 |
| Khanh Hoa | Mien Trung | 23 |
| Lam Dong | Mien Trung | 21 |
| Quang Ninh | Mien Bac | 21 |
| Thanh Hoa | Mien Bac | 25 |
| Nghe An | Mien Bac | 25 |
| Bac Ninh | Mien Bac | 25 |
| Thua Thien Hue | Mien Trung | 17 |
| Quang Nam | Mien Trung | 17 |
| Binh Dinh | Mien Trung | 17 |
| Ha Tinh | Mien Bac | 14 |
| Quang Ngai | Mien Trung | 14 |
| Thai Nguyen | Mien Bac | 15 |

**Product categories.** `product_category` and `product_category_vi` come from
ordered keyword rules on the cleaned English description. This is a heuristic
catalogue layer, not an official taxonomy. `is_seasonal` marks holiday-themed
keywords (Christmas, Easter, Halloween, Valentine, etc.).

| `product_category` | Vietnamese label | SKUs |
| --- | --- | ---: |
| `other_giftware` | Quà tặng khác | 1,312 |
| `kitchen_dining` | Nhà bếp & bàn ăn | 912 |
| `home_decor_storage` | Trang trí nhà & lưu trữ | 684 |
| `stationery_party` | Văn phòng phẩm & tiệc | 587 |
| `bags_accessories` | Túi xách & phụ kiện | 535 |
| `lighting_candles` | Đèn & nến | 483 |
| `garden_outdoor` | Sân vườn & ngoài trời | 198 |
| `textiles` | Hàng dệt & nội thất mềm | 179 |
| `toys_kids` | Đồ chơi & trẻ em | 109 |
| `bath_beauty` | Tắm & làm đẹp | 85 |
| `pet_supplies` | Đồ dùng thú cưng | 24 |
| `non_product` | Dịch vụ & phi sản phẩm | 23 |

`other_giftware` is the fallback bucket (about 25.6% of codes). Categories are
useful for grouping but should not be treated as ground truth.

**Non-product codes.** These stock codes are flagged `is_non_product = true`:
`ADJUST`, `ADJUST2`, `AMAZONFEE`, `B`, `BANK CHARGES`, `C2`, `CRUK`, `D`, `DOT`,
`M`, `PAD`, `PADS`, `POST`, `S`, `TEST001`, and `GIFT_0001_*` gift vouchers.
There are 5,828 fact lines with a non-product code. Physical-product analyses
should use `v_sales_lines` or join `dim_products` and filter
`is_non_product = false`.

**Quality flags.** Flags are computed without dropping rows:

| Flag | True rows | Meaning |
| --- | ---: | --- |
| `is_cancellation` | 19,165 | `invoice_id` starts with `C` |
| `is_return` | 22,557 | `quantity < 0` |
| `is_zero_price` | 6,024 | `unit_price_vnd = 0` |
| `is_negative_price` | 5 | bad-debt adjustments, etc. |
| `is_adjustment` | 6 | `invoice_id` starts with `A` |
| `is_non_product` (dimension) | 5,828 | fees, postage, vouchers, test rows |

### 3.3 What is intentionally not adapted

- **Seasonality peaks stay where the source put them.** November–December is
  still the high season. There is no synthetic Tet sales uplift. Tet windows
  and Vietnamese public holidays are flagged in `dim_calendar` so you can test
  whether behaviour differs around them.
- **The date window is 2020-12-01 to 2022-12-09.** This is the only recent
  range that keeps month, weekday, and leap alignment with the source. It
  overlaps the COVID-19 period, but no pandemic effect is modelled.
- **Product descriptions remain English.** Categories and Vietnamese labels
  were added; individual SKU names were not translated.
- **The buying pattern remains a UK giftware wholesaler.** Wholesale order
  sizes, returns, anomalies, and customer concentration are inherited.
- **No new business columns.** There is no payment method, promotion, cost,
  margin, stock level, channel, tax, or delivery data.

## 4. Tables and columns

The PostgreSQL schema is in `scripts/dataset/schema_postgres.sql`. All objects
live in the `retail_vn` schema. The same CSV files can be loaded into another
database; column types below are the intended logical types.

### `retail_vn.fact_invoice_lines`

Grain: one invoice line.

| Column | Type | Notes |
| --- | --- | --- |
| `line_id` | `BIGINT` | Surrogate primary key |
| `invoice_id` | `VARCHAR(16)` | Original invoice number; `C...` cancellations, `A...` adjustments |
| `line_no` | `SMALLINT` | Synthetic line order within invoice; unique with `invoice_id` |
| `invoice_ts` | `TIMESTAMP` | Naive Vietnam local time |
| `invoice_date` | `DATE` | Derived from `invoice_ts`; FK to `dim_calendar` |
| `stock_code` | `VARCHAR(40)` | Canonical code; FK to `dim_products` |
| `quantity` | `INTEGER` | Signed; negative for returns |
| `unit_price_vnd` | `BIGINT` | Signed; zero and negative lines kept |
| `line_amount_vnd` | `BIGINT` | `quantity * unit_price_vnd` |
| `customer_id` | `INTEGER` | Nullable for guest orders; FK to `dim_customers` |
| `is_cancellation` | `BOOLEAN` | Invoice starts with `C` |
| `is_return` | `BOOLEAN` | `quantity < 0` |
| `is_zero_price` | `BOOLEAN` | `unit_price_vnd = 0` |
| `is_negative_price` | `BOOLEAN` | `unit_price_vnd < 0` |
| `is_adjustment` | `BOOLEAN` | Invoice starts with `A` |
| `source_sheet` | `VARCHAR(16)` | `2009-2010` or `2010-2011` (provenance label only) |

Indexes: `invoice_id`, `customer_id`, `stock_code`, `invoice_date`,
`invoice_ts`. Constraints: unique `(invoice_id, line_no)`, amount equation,
and `invoice_date = invoice_ts::date`.

### `retail_vn.dim_products`

| Column | Type | Notes |
| --- | --- | --- |
| `stock_code` | `VARCHAR(40)` | Primary key; trimmed and upper-cased |
| `description` | `TEXT` | Modal cleaned description |
| `product_category` | `VARCHAR(32)` | English slug |
| `product_category_vi` | `VARCHAR(64)` | Vietnamese label |
| `is_non_product` | `BOOLEAN` | Fee/postage/voucher/test code |
| `is_seasonal` | `BOOLEAN` | Holiday-keyword flag |

### `retail_vn.dim_customers`

| Column | Type | Notes |
| --- | --- | --- |
| `customer_id` | `INTEGER` | Primary key; source ids retained |
| `province` | `VARCHAR(64)` | Synthetic, weight-hashed |
| `region` | `VARCHAR(16)` | `Mien Bac`, `Mien Trung`, or `Mien Nam` |

### `retail_vn.dim_calendar`

| Column | Type | Notes |
| --- | --- | --- |
| `calendar_date` | `DATE` | Primary key |
| `year`, `quarter`, `month`, `iso_week`, `day_of_month` | `SMALLINT` | Calendar parts |
| `day_of_week` | `SMALLINT` | ISO: 1 = Monday, 7 = Sunday |
| `day_name` | `VARCHAR(12)` | English day name |
| `is_weekend` | `BOOLEAN` | Saturday/Sunday |
| `is_vn_public_holiday` | `BOOLEAN` | Core statutory dates |
| `vn_holiday_name` | `VARCHAR(64)` | Null when not a holiday |
| `is_tet_period` | `BOOLEAN` | 7 days before through 7 days after Tet day |

Calendar notes: public holidays cover 18 days across 2021–2022 (New Year,
core Tet days, Hung Kings, Reunification Day, Labour Day, National Day).
Compensatory/observed days off are not modelled. Tet windows cover 30 days
(15 days around Tet in 2021 and 2022). Dates use fixed Gregorian and known
lunar dates; validate again if the date range changes.

### Views

- `retail_vn.v_sales_lines` — clean physical-product sale lines: joins product,
  customer, calendar; excludes non-products, cancellations, negative
  quantities, and non-positive prices. Expected row count after load:
  **1,015,072**. Guest lines are included with `customer_id`, `province`, and
  `region` null.
- `retail_vn.v_invoice_sales_summary` — one row per invoice in
  `v_sales_lines` with line count, total quantity, and total VND. Expected row
  count: **39,517**.

The views exclude zero-price promotional lines from "sales". Use
`fact_invoice_lines` directly if an analysis needs those lines.

## 5. Load into PostgreSQL

Requirements: PostgreSQL 16 and `psycopg` 3 (already installed in
`backend/.venv`). The loader recreates only objects inside the `retail_vn`
schema; other schemas such as `public` are untouched. Re-running replaces the
`retail_vn` tables.

### Option A: Python loader (recommended)

From the repository root:

```bash
DATABASE_URL=postgresql://app_user:change-me@localhost:5432/app_db \
  backend/.venv/bin/python scripts/dataset/load_postgres.py
```

Or pass the URL explicitly:

```bash
backend/.venv/bin/python scripts/dataset/load_postgres.py \
  --dsn postgresql://app_user:change-me@localhost:5432/app_db
```

The loader accepts a SQLAlchemy URL (`postgresql+psycopg://...`) and strips
the `+psycopg` driver suffix. Expected final counts:

```text
dim_calendar: 739
dim_customers: 5942
dim_products: 5131
fact_invoice_lines: 1044848
v_sales_lines: 1015072
```

### Option B: `psql` client

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
  -f scripts/dataset/schema_postgres.sql

psql "$DATABASE_URL" -v ON_ERROR_STOP=1 <<'SQL'
\copy retail_vn.dim_products  FROM PROGRAM 'gzip -dc data/processed/dim_products.csv.gz'  WITH (FORMAT csv, HEADER true)
\copy retail_vn.dim_customers FROM PROGRAM 'gzip -dc data/processed/dim_customers.csv.gz' WITH (FORMAT csv, HEADER true)
\copy retail_vn.dim_calendar  FROM PROGRAM 'gzip -dc data/processed/dim_calendar.csv.gz'  WITH (FORMAT csv, HEADER true)
\copy retail_vn.fact_invoice_lines FROM PROGRAM 'gzip -dc data/processed/fact_invoice_lines.csv.gz' WITH (FORMAT csv, HEADER true)
ANALYZE retail_vn.fact_invoice_lines;
SQL
```

`\copy ... FROM PROGRAM` runs on the client, so the relative file paths must
resolve from the directory where you run `psql` (or use absolute paths).

## 6. Rebuild and validate

The build and validation scripts require Python 3.12 and DuckDB. The first
run downloads the DuckDB `excel` extension if it is not cached.

```bash
# Rebuild all four CSV files and run the validator automatically
uv run --python 3.12 --with duckdb python scripts/dataset/build_dataset.py

# Re-run validation only (rewrites data/processed/dataset_manifest.json)
uv run --python 3.12 --with duckdb python scripts/dataset/validate_dataset.py
```

Optional arguments: `--xlsx PATH`, `--processed PATH` for the validator, and
`--out-dir PATH` for the builder. The builder uses `data/online_retail_II.xlsx`
and `data/processed/` by default. Ignore the Excel owner/lock file
`data/~$online_retail_II.xlsx`.

The validator checks 20 invariants, including the row-level transformed
multiset, invoice count, invoice-size distribution, quantity distribution,
month-share tolerance (0.5 pp), weekday/hour distribution, date shift,
customer counts and revenue ordering, flags, dimension keys, top-20 basket
pairs, calendar coverage, and province metadata. The manifest records source
SHA-256, output SHA-256/size/rows, transform constants, metrics, and the pass
state of every check. The current build passes all 20 checks.

## 7. Example queries

Monthly activity and seasonality:

```sql
SELECT year, month,
       count(DISTINCT invoice_id) AS invoices,
       sum(line_amount_vnd) AS revenue_vnd
FROM retail_vn.v_sales_lines
GROUP BY year, month
ORDER BY year, month;
```

RFM inputs for identified customers (choose your own scoring cut-offs or
`NTILE` bands):

```sql
WITH snapshot AS (
    SELECT max(invoice_date) + 1 AS as_of FROM retail_vn.v_sales_lines
),
rfm AS (
    SELECT customer_id,
           max(invoice_date) AS last_order_date,
           count(DISTINCT invoice_id) AS frequency,
           sum(line_amount_vnd) AS monetary_vnd
    FROM retail_vn.v_sales_lines
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
)
SELECT r.*, (snapshot.as_of - r.last_order_date) AS recency_days
FROM rfm r CROSS JOIN snapshot;
```

Market-basket product pairs on clean invoice baskets:

```sql
WITH baskets AS (
    SELECT DISTINCT invoice_id, stock_code
    FROM retail_vn.v_sales_lines
)
SELECT a.stock_code AS product_a,
       b.stock_code AS product_b,
       count(*) AS invoice_count
FROM baskets a
JOIN baskets b
  ON a.invoice_id = b.invoice_id
 AND a.stock_code < b.stock_code
GROUP BY a.stock_code, b.stock_code
ORDER BY invoice_count DESC
LIMIT 20;
```

Anomaly screening (rule-based examples, not labels):

```sql
SELECT invoice_id, customer_id, invoice_date,
       sum(line_amount_vnd) AS invoice_value_vnd,
       sum(quantity) AS total_quantity
FROM retail_vn.v_sales_lines
GROUP BY invoice_id, customer_id, invoice_date
ORDER BY invoice_value_vnd DESC
LIMIT 50;
```

For anomaly analysis also inspect raw `fact_invoice_lines` flags: cancellations,
returns, zero/negative prices, adjustment invoices, and extreme quantities
were preserved rather than removed.

## 8. Limitations and appropriate use

- Use this dataset to compare methods under a fixed, moderately realistic
  structure. Do not present it as a sample of Vietnamese consumer behaviour.
- Province, categories, and Vietnamese labels are metadata layers; they do not
  change buying behaviour in the source structure.
- Seasonality is the source's calendar, not Vietnam's. Tet-period flags exist
  for testing, but there is no Tet peak.
- Product names remain English and wholesale; localised catalogue names would
  require a separate curated SKU translation table.
- No payment, cost, margin, promotion, or demographic variables exist, so
  profitability, price elasticity, and true churn prediction are out of scope.
- For real work, replace this benchmark with a real Vietnamese transaction
  dataset that includes line-level invoice ids, customer ids, timestamps,
  returns, product hierarchy, and cost data.

## 9. Repository map

| Path | Role |
| --- | --- |
| `scripts/dataset/catalog.py` | FX rate, date shift, categories, province weights, holidays |
| `scripts/dataset/build_dataset.py` | Read workbook, canonicalise, transform, write gzip CSVs |
| `scripts/dataset/validate_dataset.py` | Invariant checks and manifest writer |
| `scripts/dataset/schema_postgres.sql` | `retail_vn` tables, constraints, indexes, views |
| `scripts/dataset/load_postgres.py` | PostgreSQL COPY loader |
| `data/processed/*.csv.gz` | Generated database-ready files |
| `data/processed/dataset_manifest.json` | Proof of transforms and invariant results |
