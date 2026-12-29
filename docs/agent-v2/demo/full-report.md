# Purchasing Behavior Analysis

- Dataset: `retail_vn_online_retail_ii@1.0.0`
- As-of date: `2022-12-10`
- Mode: `full` · Language: `en`
- Scope: synthetic benchmark derived from Online Retail II; not real Vietnamese consumer behavior.

## Executive summary

- Across the retail_vn benchmark, revenue is concentrated in kitchen & dining and giftware, with some high-revenue SKUs driven by single-invoice outliers; category and SKU review should compare revenue, units and invoice presence. _`ev_0001`, `ev_0001`, `ev_0001`_
- Like-for-like Jan-Nov revenue increased modestly while invoice count fell and average order value rose; seasonal diagnostics show a strong late-year pattern. _`ev_0004`, `ev_0004`, `ev_0004`_
- A small high-value heuristic segment accounts for most identified-customer revenue, while a larger inactive segment accounts for less; this is not a churn prediction. _`ev_0003`, `ev_0003`_
- Anomaly candidates are review prompts only; cost, margin, promotion and fraud fields are absent, so statistical outliers cannot be confirmed as errors or abuse. _`ev_0005`_

## Product Preferences — OK

Revenue is concentrated in kitchen & dining and giftware, with frequent purchase across candles, bags and home décor; some high-revenue SKUs are single-invoice outliers.

- Kitchen & dining leads category revenue at 23.37% share, while top revenue SKU 22423 records VND 9,932,528,100 and top invoice-frequency SKU 85123A appears on 5,464 invoices. Caveats flag single-invoice concentration. _`ev_0001`, `ev_0001`, `ev_0001`, `ev_0001`_

**Limitations:** Revenue rankings can be dominated by wholesale or single-invoice outliers; compare revenue, units and invoice presence. Top revenue product 23843 comes from a single invoice and should not be treated as a broad preference.


## Seasonal Behavior — OK

Activity peaks in November and around midday/Thursday; holiday and Tet windows are below non-window per-day levels, but these patterns are synthetic benchmark artifacts.

- November 2022 was peak complete month with VND 43,732,365,900 revenue and 2,751 invoices; Thursday led weekdays at 20.41% revenue share and hour 12 at 14.19%. Public holidays and Tet windows show lower per-day ratios. _`ev_0002`, `ev_0002`, `ev_0002`, `ev_0002`, `ev_0002`, `ev_0002`_

**Limitations:** Tet/holiday patterns are benchmark artifacts inherited from the source, not evidence about real Vietnamese consumer behavior. Complete-month rankings exclude partial month 2022-12; day-of-week and hour profiles use all clean lines.


## Customer Segmentation — OK

A small high-value segment accounts for most identified-customer revenue, while a large inactive group accounts for less; segments are heuristic RFM-style, not churn labels.

- Heuristic segments place 11.88% of identified customers in high_value, accounting for 63.97% of identified revenue; inactive is 40.69% of customers and 13.46% of revenue. _`ev_0003`, `ev_0003`, `ev_0003`, `ev_0003`_

**Limitations:** Segmentation is a heuristic RFM-style rule set, not a churn label or predictive model. Guest clean lines are excluded because customer_id is null; segment shares use identified-customer revenue.


## Purchase Trends — OK

Modest like-for-like revenue growth appears alongside lower invoice volume and higher average order value; late-year seasonality is strong but diagnostic only.

- Jan-Nov like-for-like revenue rose 2.89% while invoices fell 3.71% and average order value rose 6.85%; the last-3-vs-prior-3-month seasonal diagnostic shows 66.92% revenue change. _`ev_0004`, `ev_0004`, `ev_0004`, `ev_0004`_

**Limitations:** Values are nominal VND; no inflation adjustment or forecast is included. Last-3-vs-prior-3 months is strongly affected by Q4 seasonality and is a seasonal diagnostic, not a trend estimate.


## Anomaly Detection — Partial

Statistical outliers and burst patterns are review prompts; without cost, margin, promotion or fraud fields they cannot be confirmed as errors or abuse.

- 35 order-value outliers and 109 frequency-burst customers are flagged for review; invoice 581483 totals VND 5,054,088,000 with 80,995 units and one line. Candidates require review, not error or fraud confirmation. _`ev_0005`, `ev_0005`, `ev_0005`, `ev_0005`, `ev_0005`_

**Limitations:** Candidates are statistical review prompts, not fraud or error labels; wholesale orders and legitimate price changes can trigger thresholds. No cost, margin, profit, promotion, payment, demographics or forecast fields exist in the dataset, so outliers cannot be confirmed as errors or abuse.


## Market Basket Analysis — OK

Co-occurrence is strongest among related bags and home items; rules indicate basket associations, not causation or campaign lift.

- Pair 22386–85099B appears in 1,428 invoices with 63.61% confidence from A to B and lift 6.264; rule 22921→22918 reaches 92.73% confidence at 0.516% support. _`ev_0006`, `ev_0006`, `ev_0006`, `ev_0006`, `ev_0006`_

**Limitations:** Association rules describe co-occurrence in invoices, not causation or recommendation lift in a live campaign. Low-support rules are noisier; v1 computes pair rules only and items with a single outlier quantity still count as one basket.


## Limitations

- Synthetic benchmark limitation: retail_vn uses synthetic/legacy retail data; Tet and holiday patterns are benchmark artifacts inherited from the source and are not evidence about real Vietnamese consumer behavior.
- Dataset lacks cost, margin, profit, promotion, payment, demographics and forecast fields by design; related goals cannot be supported beyond the supplied evidence.
