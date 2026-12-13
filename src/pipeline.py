"""One-command runner for the whole FP&A pipeline.

Runs every stage in order and writes all outputs:

  1. get the CRM deals (synthetic by default, or from Salesforce)
  2. build the driver-based revenue forecast
  3. build the budget and the price/volume/mix variance bridge
  4. write the variance commentary memo
  5. build the self-contained HTML dashboard

Each stage reads the files the previous one wrote, so the order matters and a
single run reproduces the entire project from the seed in config.py.

Run from the project root:
    python -m src.pipeline                   # synthetic data (default)
    python -m src.pipeline --source salesforce   # pull deals from a Salesforce org

The data source is pluggable: both paths write the same data/pipeline_deals.csv,
so everything from the forecast onward is identical. All synthetic data stays
synthetic; the Salesforce path pulls deals you seeded into your own dev org.
"""

from __future__ import annotations

import importlib.util
import os
import time

import config

from . import forecast, generate_pipeline, memo, variance


def _banner(n: int, total: int, title: str) -> None:
    print("\n" + "=" * 64)
    print(f"[{n}/{total}] {title}")
    print("=" * 64)


def _load_dashboard_builder():
    """The dashboard builder lives outside the src package; load it by path."""
    path = os.path.join(config.BASE_DIR, "dashboard", "build_dashboard.py")
    spec = importlib.util.spec_from_file_location("build_dashboard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _source_step(source: str):
    """The first stage: produce data/pipeline_deals.csv from the chosen source."""
    if source == "salesforce":
        from .sources import salesforce
        return ("Pull deals from Salesforce org", salesforce.pull_to_csv)
    return ("Generate synthetic CRM pipeline", generate_pipeline.main)


def main(source: str = "synthetic") -> None:
    steps = [
        _source_step(source),
        ("Build revenue forecast", forecast.main),
        ("Build budget and variance bridge", variance.main),
        ("Write variance commentary memo", memo.main),
        ("Build HTML dashboard", lambda: _load_dashboard_builder().run()),
    ]
    total = len(steps)
    t0 = time.time()
    for i, (title, fn) in enumerate(steps, 1):
        _banner(i, total, title)
        fn()

    dt = time.time() - t0
    dash = os.path.join(config.OUTPUTS_DIR, "dashboard.html")
    print("\n" + "=" * 64)
    print(f"Pipeline complete in {dt:.1f}s. All outputs under outputs/.")
    print(f"Open the dashboard:  {os.path.relpath(dash, config.BASE_DIR)}")
    print("=" * 64)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Run the full FP&A pipeline.")
    ap.add_argument(
        "--source",
        choices=["synthetic", "salesforce"],
        default="synthetic",
        help="where deals come from (default: synthetic)",
    )
    args = ap.parse_args()
    main(args.source)
