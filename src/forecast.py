"""Driver-based revenue forecast from the CRM pipeline.

Reads the synthetic pipeline, learns historical win rates from closed deals,
and rolls open deals up by expected close month into a forward bookings
forecast with a confidence range (commit / weighted / best case) plus a
history-calibrated line. Writes monthly and per-segment forecasts, a trailing
actuals line, and a JSON summary.

All data is synthetic. Run:  python -m src.forecast
"""

from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

import config

PROCESSED_DIR = os.path.join(config.DATA_DIR, "processed")


def _load() -> pd.DataFrame:
    df = pd.read_csv(config.PIPELINE_CSV, parse_dates=["created_date", "close_date"])
    return df


def learn_win_rates(closed: pd.DataFrame) -> tuple[float, dict]:
    """Historical win rate = won / (won + lost), overall and by segment.

    `closed` contains only resolved deals, so its row count per group is
    exactly won + lost, and the mean of is_won is the win rate.
    """
    overall = float(closed["is_won"].mean())
    by_segment = {seg: float(rate) for seg, rate in closed.groupby("segment")["is_won"].mean().items()}
    return overall, by_segment


def build_forecast(df: pd.DataFrame, by_segment_win: dict):
    """Monthly forecast over the horizon, in scenarios + a calibrated line."""
    asof = pd.Timestamp(config.ASOF_DATE)
    start = asof.to_period("M")
    months = pd.period_range(start=start, periods=config.HORIZON_MONTHS, freq="M")

    openf = df[~df["is_closed"]].copy()
    openf["close_period"] = openf["close_date"].dt.to_period("M")
    win = openf[openf["close_period"].isin(months)].copy()

    # Per-deal scenario contributions.
    win["weighted"] = win["amount"] * win["stage_probability"]
    # Commit = only the latest-stage deals, at their probability (the floor).
    win["commit"] = np.where(
        win["stage"] == "Negotiation", win["amount"] * win["stage_probability"], 0.0
    )
    # Best case = every open deal lands at full value (the ceiling).
    win["best_case"] = win["amount"].astype(float)
    # Calibrated = weight by the historical win rate for the deal's segment.
    win["segment_calibrated"] = win["amount"] * win["segment"].map(by_segment_win)

    g = win.groupby("close_period")
    monthly = pd.DataFrame(
        {
            "commit": g["commit"].sum(),
            "weighted": g["weighted"].sum(),
            "best_case": g["best_case"].sum(),
            "segment_calibrated": g["segment_calibrated"].sum(),
            "deal_count": g.size(),
        }
    ).reindex(months, fill_value=0)
    monthly.index.name = "month"

    g2 = win.groupby(["close_period", "segment"])
    by_seg = pd.DataFrame(
        {
            "weighted": g2["weighted"].sum(),
            "segment_calibrated": g2["segment_calibrated"].sum(),
            "deal_count": g2.size(),
        }
    ).reset_index()
    by_seg = by_seg.rename(columns={"close_period": "month"})

    return monthly, by_seg, win, months


def historical_bookings(df: pd.DataFrame, months_back: int = 6) -> pd.DataFrame:
    """Trailing actual bookings = closed-won amount by close month, for the
    months immediately before the forecast window."""
    asof = pd.Timestamp(config.ASOF_DATE)
    start = asof.to_period("M")
    won = df[df["is_won"]].copy()
    won["close_period"] = won["close_date"].dt.to_period("M")
    hist_months = pd.period_range(end=start - 1, periods=months_back, freq="M")
    g = won.groupby("close_period")
    actuals = pd.DataFrame(
        {"actual_bookings": g["amount"].sum(), "deal_count": g.size()}
    ).reindex(hist_months, fill_value=0)
    actuals.index.name = "month"
    return actuals


def _round_money(frame: pd.DataFrame, cols) -> pd.DataFrame:
    for c in cols:
        frame[c] = frame[c].round().astype(int)
    return frame


def _fmt(x) -> str:
    return f"${x:,.0f}"


def main() -> None:
    os.makedirs(PROCESSED_DIR, exist_ok=True)
    os.makedirs(config.OUTPUTS_DIR, exist_ok=True)

    df = _load()
    closed = df[df["is_closed"]].copy()
    overall_win, seg_win = learn_win_rates(closed)

    monthly, by_seg, win, months = build_forecast(df, seg_win)
    actuals = historical_bookings(df)

    # Round money for output.
    money_cols = ["commit", "weighted", "best_case", "segment_calibrated"]
    monthly = _round_money(monthly.copy(), money_cols)
    by_seg = _round_money(by_seg.copy(), ["weighted", "segment_calibrated"])
    actuals = _round_money(actuals.copy(), ["actual_bookings"])

    # Write CSVs (month as YYYY-MM string).
    monthly_out = monthly.reset_index()
    monthly_out["month"] = monthly_out["month"].astype(str)
    monthly_out.to_csv(os.path.join(PROCESSED_DIR, "forecast_monthly.csv"), index=False)

    by_seg_out = by_seg.copy()
    by_seg_out["month"] = by_seg_out["month"].astype(str)
    by_seg_out.to_csv(os.path.join(PROCESSED_DIR, "forecast_by_segment.csv"), index=False)

    actuals_out = actuals.reset_index()
    actuals_out["month"] = actuals_out["month"].astype(str)
    actuals_out.to_csv(os.path.join(PROCESSED_DIR, "bookings_actuals.csv"), index=False)

    totals = {c: int(monthly[c].sum()) for c in money_cols}
    summary = {
        "asof": config.ASOF_DATE,
        "horizon_months": config.HORIZON_MONTHS,
        "forecast_window": [str(months[0]), str(months[-1])],
        "open_deals_in_window": int(len(win)),
        "win_rate_overall": round(overall_win, 4),
        "win_rate_by_segment": {k: round(v, 4) for k, v in seg_win.items()},
        "horizon_totals": totals,
    }
    with open(os.path.join(config.OUTPUTS_DIR, "forecast_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=2)

    # Console summary.
    print("Revenue forecast built")
    print(f"  as of:            {config.ASOF_DATE}")
    print(f"  forecast window:  {months[0]} to {months[-1]}  ({config.HORIZON_MONTHS} months)")
    print(f"  open deals in it: {len(win):,}")
    print()
    print("  historical win rate (from closed deals):")
    print(f"    overall         {overall_win:.0%}")
    for seg, rate in seg_win.items():
        print(f"    {seg:<15} {rate:.0%}")
    print()
    print("  monthly forecast (expected new bookings):")
    print(f"    {'month':<9}{'commit':>14}{'weighted':>14}{'best case':>14}{'calibrated':>14}{'deals':>7}")
    for m, row in monthly.iterrows():
        print(
            f"    {str(m):<9}{_fmt(row['commit']):>14}{_fmt(row['weighted']):>14}"
            f"{_fmt(row['best_case']):>14}{_fmt(row['segment_calibrated']):>14}{int(row['deal_count']):>7}"
        )
    print(f"    {'TOTAL':<9}{_fmt(totals['commit']):>14}{_fmt(totals['weighted']):>14}"
          f"{_fmt(totals['best_case']):>14}{_fmt(totals['segment_calibrated']):>14}{int(monthly['deal_count'].sum()):>7}")
    print()
    print("  trailing actual bookings (closed won):")
    for m, row in actuals.iterrows():
        print(f"    {str(m):<9}{_fmt(row['actual_bookings']):>14}{int(row['deal_count']):>7} deals")


if __name__ == "__main__":
    main()
