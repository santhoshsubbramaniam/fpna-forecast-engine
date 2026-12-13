# AI FP&A Pipeline-to-Forecast Engine

Turns a CRM sales pipeline into a driver-based revenue forecast, compares it
against budget and actuals, decomposes the gap into price / volume / mix, and
explains it with automated variance commentary, all surfaced in a
self-contained dashboard.

This is how FP&A teams actually work: the sales pipeline (bookings) drives the
revenue forecast, the forecast is measured against plan, and the variance is
decomposed and narrated so leadership knows *why* a number moved, not just that
it did.

> All data in this project is **synthetic** and generated locally. No real
> company, customer, deal, or financial data is used anywhere.

## What it does

1. **CRM pipeline** — a realistic deals table (open and closed), with segments,
   products, regions, owners, stages, deal sizes, and close dates. Synthetic by
   default, or pulled live from a Salesforce org (the source is pluggable).
2. **Revenue forecast engine** — a stage-weighted, driver-based monthly forecast
   with commit / weighted / best-case scenarios plus a history-calibrated line.
3. **Variance bridge** — budget built from the recent run-rate, then actuals vs
   budget decomposed into price / volume / mix that reconciles exactly to the
   total variance, plus a forward forecast-vs-plan view with pipeline coverage.
4. **AI variance commentary** — a grounded narrative explaining each gap. A
   deterministic template is the default and the ground truth; an optional
   Claude path rephrases the *same* computed figures and can never add a number
   of its own.
5. **Dashboard** — a single self-contained HTML file (inline SVG charts, inline
   CSS, no server, no external libraries) that opens with a double-click.

## Quick start

```bash
pip install -r requirements.txt
python -m src.pipeline
```

That one command runs every stage in order and writes all outputs. Then open
`outputs/dashboard.html`.

### Run a single stage

Each stage is also runnable on its own (in this order, since each reads the
previous one's files):

```bash
python -m src.generate_pipeline   # 1. synthetic CRM pipeline  -> data/
python -m src.forecast            # 2. revenue forecast        -> data/processed/, outputs/
python -m src.variance            # 3. budget + variance bridge-> data/, data/processed/, outputs/
python -m src.memo                # 4. variance commentary     -> outputs/variance_memo.md
python dashboard/build_dashboard.py  # 5. HTML dashboard        -> outputs/dashboard.html
```

### Optional: the Claude-written memo

By default the memo is built from a deterministic template, offline, with no API
key. To have Claude rephrase the same figures into fluent prose:

```bash
pip install anthropic
export ANTHROPIC_API_KEY=...        # your key
export FPNA_MODEL=claude-sonnet-5-5 # optional, this is the default
python -m src.memo
```

If the key or package is missing, or the call fails, it falls back to the
template automatically. The LLM only ever restates facts it was handed.

### Optional: Salesforce CRM integration

By default the deals are synthetic. The data source is pluggable, so the engine
can instead pull deals straight from a real Salesforce org over its API:

```bash
pip install simple-salesforce
cp .env.example .env                 # then fill in your Salesforce OAuth credentials
python -m src.sources.salesforce --seed 800   # create synthetic Opportunities in your org
python -m src.pipeline --source salesforce    # pull them and run the whole chain
```

How it works: `src/sources/salesforce.py` authenticates with **OAuth 2.0
(Client Credentials Flow)**, queries Opportunities (Salesforce's term for deals)
with SOQL, and normalizes them into the same schema the synthetic generator
writes, mapping Salesforce stages to the forecast's win-probability funnel.
Everything from the forecast onward is identical to the synthetic run.

Setup: use a free Salesforce **Developer Edition** org
(developer.salesforce.com/signup). Create an **External Client App** (or
Connected App) with OAuth enabled and the Client Credentials Flow turned on,
then copy its Consumer Key and Secret into `.env` along with your org's My Domain
URL. Credentials live in `.env` (gitignored) and are never committed. A legacy
username / password / security-token login is supported as a fallback, but many
newer orgs block it, so OAuth is preferred. Every deal the seeder creates is
synthetic; nothing real is sent to the org.

### Optional: Power BI

The engine writes plain CSVs, so the whole dashboard can be rebuilt as an
interactive Power BI report without touching the code. See
[`dashboard/powerbi_instructions.md`](dashboard/powerbi_instructions.md).

## Project layout

```
config.py                    Central configuration (segments, stages, plan, paths)
src/generate_pipeline.py     Synthetic CRM pipeline generator (default source)
src/sources/salesforce.py    Salesforce CRM data source (optional, pull + seed)
src/forecast.py              Driver-based revenue forecast
src/variance.py              Budget + price/volume/mix variance bridge
src/memo.py                  Automated variance commentary (template or Claude)
src/pipeline.py              One-command runner for all stages
dashboard/build_dashboard.py Self-contained HTML dashboard builder
dashboard/powerbi_instructions.md  Optional interactive Power BI path
data/                        Generated pipeline + budget CSVs
data/processed/              Generated forecast + variance CSVs
outputs/                     dashboard.html, variance_memo.md, JSON summaries
```

## Outputs

| File | Contents |
|------|----------|
| `outputs/dashboard.html` | the full self-contained dashboard |
| `outputs/variance_memo.md` | the automated variance commentary |
| `outputs/forecast_summary.json` | win rates and horizon forecast totals |
| `outputs/variance_summary.json` | plan total, the pvm bridge, forecast vs budget |
| `data/pipeline_deals.csv` | the synthetic CRM deals (fact table) |
| `data/budget_by_segment.csv` | the plan by segment |
| `data/processed/*.csv` | forecast, actuals, and variance detail tables |

## Columns in `data/pipeline_deals.csv`

| Column | Meaning |
|--------|---------|
| `deal_id` | Synthetic deal identifier |
| `segment` | Customer segment (Enterprise / Mid-Market / SMB) |
| `product` | Product line |
| `region` | Sales region |
| `owner` | Deal owner (synthetic rep) |
| `amount` | Deal value (annual contract value) |
| `stage` | Current CRM stage |
| `stage_probability` | Win probability for that stage (forecast driver) |
| `created_date` | When the deal entered the pipeline |
| `close_date` | Actual close (resolved deals) or expected close (open deals) |
| `is_closed` / `is_won` | Resolution flags |
| `weighted_value` | `amount` x `stage_probability` (expected value) |
| `close_month` | Close month, for monthly roll-ups |
