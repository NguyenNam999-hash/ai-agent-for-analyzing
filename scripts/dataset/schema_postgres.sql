-- PostgreSQL 16 schema for the Vietnam-localised Online Retail II benchmark.
-- All objects live in the dedicated retail_vn schema so they do not collide
-- with existing application tables.
--
-- WARNING: re-running this file drops and recreates the retail_vn tables.

BEGIN;

CREATE SCHEMA IF NOT EXISTS retail_vn;
SET search_path TO retail_vn, public;

DROP VIEW IF EXISTS v_invoice_sales_summary;
DROP VIEW IF EXISTS v_sales_lines;
DROP TABLE IF EXISTS fact_invoice_lines;
DROP TABLE IF EXISTS dim_calendar;
DROP TABLE IF EXISTS dim_customers;
DROP TABLE IF EXISTS dim_products;

CREATE TABLE dim_products (
    stock_code          VARCHAR(40) PRIMARY KEY,
    description         TEXT NOT NULL,
    product_category    VARCHAR(32) NOT NULL,
    product_category_vi VARCHAR(64) NOT NULL,
    is_non_product      BOOLEAN NOT NULL,
    is_seasonal         BOOLEAN NOT NULL
);

CREATE TABLE dim_customers (
    customer_id INTEGER PRIMARY KEY,
    province    VARCHAR(64) NOT NULL,
    region      VARCHAR(16) NOT NULL,
    CONSTRAINT dim_customers_region_chk
        CHECK (region IN ('Mien Bac', 'Mien Trung', 'Mien Nam'))
);

CREATE TABLE dim_calendar (
    calendar_date        DATE PRIMARY KEY,
    year                 SMALLINT NOT NULL,
    quarter              SMALLINT NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    month                SMALLINT NOT NULL CHECK (month BETWEEN 1 AND 12),
    iso_week             SMALLINT NOT NULL CHECK (iso_week BETWEEN 1 AND 53),
    day_of_month         SMALLINT NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),
    day_of_week          SMALLINT NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
    day_name             VARCHAR(12) NOT NULL,
    is_weekend           BOOLEAN NOT NULL,
    is_vn_public_holiday BOOLEAN NOT NULL,
    vn_holiday_name      VARCHAR(64),
    is_tet_period        BOOLEAN NOT NULL
);

CREATE TABLE fact_invoice_lines (
    line_id          BIGINT PRIMARY KEY,
    invoice_id       VARCHAR(16) NOT NULL,
    line_no          SMALLINT NOT NULL CHECK (line_no > 0),
    invoice_ts       TIMESTAMP NOT NULL,
    invoice_date     DATE NOT NULL REFERENCES dim_calendar (calendar_date),
    stock_code       VARCHAR(40) NOT NULL REFERENCES dim_products (stock_code),
    quantity         INTEGER NOT NULL,
    unit_price_vnd   BIGINT NOT NULL,
    line_amount_vnd  BIGINT NOT NULL,
    customer_id      INTEGER REFERENCES dim_customers (customer_id),
    is_cancellation  BOOLEAN NOT NULL,
    is_return        BOOLEAN NOT NULL,
    is_zero_price    BOOLEAN NOT NULL,
    is_negative_price BOOLEAN NOT NULL,
    is_adjustment    BOOLEAN NOT NULL,
    source_sheet     VARCHAR(16) NOT NULL
                     CHECK (source_sheet IN ('2009-2010', '2010-2011')),
    CONSTRAINT fact_invoice_line_uniq UNIQUE (invoice_id, line_no),
    CONSTRAINT fact_line_amount_chk
        CHECK (line_amount_vnd = quantity::BIGINT * unit_price_vnd),
    CONSTRAINT fact_invoice_date_chk
        CHECK (invoice_date = CAST(invoice_ts AS DATE))
);

CREATE INDEX fact_invoice_lines_invoice_idx
    ON fact_invoice_lines (invoice_id);
CREATE INDEX fact_invoice_lines_customer_idx
    ON fact_invoice_lines (customer_id);
CREATE INDEX fact_invoice_lines_stock_idx
    ON fact_invoice_lines (stock_code);
CREATE INDEX fact_invoice_lines_date_idx
    ON fact_invoice_lines (invoice_date);
CREATE INDEX fact_invoice_lines_ts_idx
    ON fact_invoice_lines (invoice_ts);

-- Clean-sale line view: physical products only, no cancellations/returns,
-- and no zero-price or negative-price adjustment lines.
CREATE VIEW v_sales_lines AS
SELECT
    f.line_id,
    f.invoice_id,
    f.line_no,
    f.invoice_ts,
    f.invoice_date,
    c.year,
    c.quarter,
    c.month,
    c.iso_week,
    c.day_of_week,
    c.is_weekend,
    c.is_vn_public_holiday,
    c.vn_holiday_name,
    c.is_tet_period,
    f.stock_code,
    p.description,
    p.product_category,
    p.product_category_vi,
    p.is_seasonal,
    f.quantity,
    f.unit_price_vnd,
    f.line_amount_vnd,
    f.customer_id,
    cu.province,
    cu.region
FROM fact_invoice_lines f
JOIN dim_products p ON p.stock_code = f.stock_code
JOIN dim_calendar c ON c.calendar_date = f.invoice_date
LEFT JOIN dim_customers cu ON cu.customer_id = f.customer_id
WHERE NOT p.is_non_product
  AND NOT f.is_cancellation
  AND NOT f.is_return
  AND f.unit_price_vnd > 0;

CREATE VIEW v_invoice_sales_summary AS
SELECT
    invoice_id,
    min(invoice_ts) AS invoice_ts,
    min(invoice_date) AS invoice_date,
    customer_id,
    max(province) AS province,
    max(region) AS region,
    count(*) AS line_count,
    sum(quantity) AS total_quantity,
    sum(line_amount_vnd) AS total_amount_vnd
FROM v_sales_lines
GROUP BY invoice_id, customer_id;

COMMIT;
