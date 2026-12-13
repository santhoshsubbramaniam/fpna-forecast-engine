# Power BI companion

The engine writes plain CSVs, so you can rebuild the whole dashboard as an
interactive Power BI report without changing any code. The bundled
`outputs/dashboard.html` is the self-contained, zero-dependency view; this is
the optional interactive path on top of the same numbers.

> All data is synthetic. Nothing here connects to a real CRM, warehouse, or
> finance system.

## 1. Get the data in

Run the pipeline once so the CSVs exist:

```bash
python -m src.pipeline
```

In Power BI Desktop: **Home → Get data → Text/CSV**, and load these files.

| File | Grain | Use it for |
|------|-------|------------|
| `data/pipeline_deals.csv` | one row per deal | the raw fact table (slice by segment, product, region, owner, stage) |
| `data/budget_by_segment.csv` | one row per segment | the plan (monthly count, average size, bookings) |
| `data/processed/bookings_actuals.csv` | one row per trailing month | actual closed-won bookings history |
| `data/processed/forecast_monthly.csv` | one row per forecast month | commit / weighted / best-case / calibrated forecast |
| `data/processed/forecast_by_segment.csv` | month by segment | forecast split by segment |
| `data/processed/variance_pvm.csv` | one row per segment | the price / volume / mix variance detail |
| `data/processed/forecast_vs_budget.csv` | one row per forecast month | forecast vs plan, gap, and pipeline coverage |

The two JSON roll-ups in `outputs/` (`forecast_summary.json`,
`variance_summary.json`) hold the same headline totals the HTML dashboard shows,
handy for card visuals if you prefer not to re-aggregate.

## 2. Rebuild the visuals

Each panel in `outputs/dashboard.html` maps to a standard Power BI visual:

- **KPI cards** (trailing bookings, weighted forecast, calibrated forecast, win
  rate) → **Card** visuals from `variance_summary.json` /
  `forecast_summary.json`, or a measure over the CSVs.
- **Bookings history and forecast** → a **line and clustered column** chart:
  columns from `bookings_actuals.csv`, lines from `forecast_vs_budget.csv`
  (`weighted`, `segment_calibrated`), with a constant line at the monthly plan.
- **Variance bridge** → the built-in **Waterfall** visual. Category =
  Price / Volume / Mix from `variance_summary.json`'s `pvm_bridge`, anchored by
  budget and actual totals.
- **Variance by segment** → a **table** or bar chart from `variance_pvm.csv`
  (`budget_bookings`, `actual_bookings`, `variance`).
- **Forecast vs plan by month** → a **table** or matrix from
  `forecast_vs_budget.csv`; conditional-format `gap_weighted` (red below zero)
  and flag `coverage` below 2.0x.

## 3. Keep it refreshed

Re-run `python -m src.pipeline` to regenerate every CSV, then **Refresh** in
Power BI. Because the data is seeded, the numbers are identical on every run
unless you change `config.py`.

## A few modeling notes

- `month` columns are `YYYY-MM` text. Set their data type to **Date** (or build
  a small date table) if you want proper time-axis sorting.
- Define measures over the CSVs rather than relying on the pre-summed JSON when
  you want to slice; the JSON is a convenience snapshot of the totals only.
- Coverage is the full open pipeline for a month divided by plan; below 2.0x is
  the thin-pipeline threshold the HTML view flags.
