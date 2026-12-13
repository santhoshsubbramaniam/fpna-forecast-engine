"""Budget and variance analysis.

Builds a synthetic plan from the historical run-rate, then produces two views:

1. Backward: Actuals vs Budget for the trailing months, decomposed into a
   price / volume / mix bridge that reconciles exactly to the total variance.
2. Forward: Forecast vs Budget over the horizon, with pipeline coverage.

Reads data/pipeline_deals.csv and data/processed/forecast_monthly.csv (so run
src.forecast first). All data is synthetic. Run:  python -m src.variance
"""

from __future__ import annotations

import json
import os

import pandas as pd

import config

PROCESSED_DIR = os.path.join(config.DATA_DIR, "processed")


def _load_pipeline() -> pd.DataFrame:
    return pd.read_csv(config.PIPELINE_CSV, parse_dates=["created_date", "close_date"])


def build_budget(df: pd.DataFrame) -> pd.DataFrame:
    """Plan by segment.

    The plan's *magnitude* is set from the recent run-rate (the trailing
    window), grown by the stretch target, so it is realistic rather than
    dragged down by the slow early months. The planned deal *mix* across
    segments and the planned *average deal size* come from the full-year
    baseline. Keeping mix and size on the full year while magnitude tracks
    the recent run-rate is what keeps all three variance effects (volume,
    price, mix) meaningful instead of collapsing to a single driver.

    Columns: budget_monthly_count, budget_avg_size, budget_monthly_bookings.
    """
    won = df[df["is_won"]].copy()
    segs = list(config.SEGMENTS)

    # Full-year baselines -> planned mix and planned average deal size.
    fy_counts = won.groupby("segment").size().reindex(segs, fill_value=0)
    fy_total = int(fy_counts.sum())
    fy_share = (fy_counts / fy_total) if fy_total else fy_counts.astype(float)
    fy_avg_size = won.groupby("segment")["amount"].mean().reindex(segs).fillna(0.0)

    # Recent run-rate -> planned magnitude (monthly deal count), grown.
    asof = pd.Timestamp(config.ASOF_DATE)
    start = asof.to_period("M")
    win_months = pd.period_range(end=start - 1, periods=config.BUDGET_TRAILING_MONTHS, freq="M")
    won["close_period"] = won["close_date"].dt.to_period("M")
    trail_count = int(won[won["close_period"].isin(win_months)].shape[0])
    plan_monthly_count = (trail_count / config.BUDGET_TRAILING_MONTHS) * (1 + config.PLAN_GROWTH_TARGET)

    rows = {}
    for seg in segs:
        plan_count = plan_monthly_count * float(fy_share[seg])
        avg_size = float(fy_avg_size[seg])
        rows[seg] = {
            "budget_monthly_count": plan_count,
            "budget_avg_size": avg_size,
            # Rounded at the source so every reported plan total is consistent.
            "budget_monthly_bookings": round(plan_count * avg_size),
        }
    budget = pd.DataFrame(rows).T
    budget.index.name = "segment"
    return budget


def actuals_trailing(df: pd.DataFrame, months_back: int):
    """Closed-won totals per segment over the trailing window."""
    asof = pd.Timestamp(config.ASOF_DATE)
    start = asof.to_period("M")
    win_months = pd.period_range(end=start - 1, periods=months_back, freq="M")
    won = df[df["is_won"]].copy()
    won["close_period"] = won["close_date"].dt.to_period("M")
    w = won[won["close_period"].isin(win_months)]
    agg = w.groupby("segment")["amount"].agg(count="count", bookings="sum")
    agg = agg.reindex(list(config.SEGMENTS), fill_value=0)
    agg["avg_size"] = (agg["bookings"] / agg["count"]).fillna(0.0)
    return agg, win_months


def pvm_bridge(budget: pd.DataFrame, actuals: pd.DataFrame, months_back: int):
    """Three-way price/volume/mix decomposition of Actual vs Budget bookings.

    At the total level:
      price  = sum_s (Pa_s - Pb_s) * Qa_s
      volume = (Qa_tot - Qb_tot) * Pb_blended
      mix    = sum_s (Qa_s - Qb_s) * Pb_s  -  volume
    and price + volume + mix reconciles to the total variance.
    """
    segs = list(config.SEGMENTS)
    Qb = {s: float(budget.loc[s, "budget_monthly_count"]) * months_back for s in segs}
    # Budget dollars come from the rounded monthly plan so every reported total
    # agrees to the dollar; Pb is back-solved so Qb*Pb == Bb exactly and the
    # price/volume/mix decomposition still reconciles.
    Bb = {s: float(budget.loc[s, "budget_monthly_bookings"]) * months_back for s in segs}
    Pb = {s: (Bb[s] / Qb[s] if Qb[s] else 0.0) for s in segs}
    Qa = {s: float(actuals.loc[s, "count"]) for s in segs}
    Pa = {s: float(actuals.loc[s, "avg_size"]) for s in segs}
    Ba = {s: float(actuals.loc[s, "bookings"]) for s in segs}

    Qb_tot, Qa_tot = sum(Qb.values()), sum(Qa.values())
    Bb_tot, Ba_tot = sum(Bb.values()), sum(Ba.values())
    Pb_blended = Bb_tot / Qb_tot if Qb_tot else 0.0

    price = sum((Pa[s] - Pb[s]) * Qa[s] for s in segs)
    volume = (Qa_tot - Qb_tot) * Pb_blended
    mix = sum((Qa[s] - Qb[s]) * Pb[s] for s in segs) - volume
    total = Ba_tot - Bb_tot

    detail = []
    for s in segs:
        seg_var = Ba[s] - Bb[s]
        detail.append(
            {
                "segment": s,
                "budget_count": round(Qb[s], 1),
                "actual_count": int(round(Qa[s])),
                "budget_avg_size": int(round(Pb[s])),
                "actual_avg_size": int(round(Pa[s])),
                "budget_bookings": int(round(Bb[s])),
                "actual_bookings": int(round(Ba[s])),
                "variance": int(round(seg_var)),
                "price_effect": int(round((Pa[s] - Pb[s]) * Qa[s])),
                "volume_effect_incl_mix": int(round((Qa[s] - Qb[s]) * Pb[s])),
            }
        )
    bridge = {
        "budget_total": Bb_tot,
        "actual_total": Ba_tot,
        "price": price,
        "volume": volume,
        "mix": mix,
        "total_variance": total,
    }
    return bridge, pd.DataFrame(detail)


def forecast_vs_budget(budget: pd.DataFrame):
    path = os.path.join(PROCESSED_DIR, "forecast_monthly.csv")
    if not os.path.exists(path):
        raise FileNotFoundError(
            "forecast_monthly.csv not found. Run `python -m src.forecast` first."
        )
    fm = pd.read_csv(path)
    budget_monthly = float(budget["budget_monthly_bookings"].sum())
    fm["budget"] = round(budget_monthly)
    fm["gap_weighted"] = (fm["weighted"] - fm["budget"]).round().astype(int)
    fm["gap_calibrated"] = (fm["segment_calibrated"] - fm["budget"]).round().astype(int)
    fm["coverage"] = (fm["best_case"] / budget_monthly).round(2)
    return fm, budget_monthly


def _signed(x) -> str:
    return f"+${x:,.0f}" if x >= 0 else f"-${abs(x):,.0f}"


def _fmt(x) -> str:
    return f"${x:,.0f}"


def main() -> None:
    os.makedirs(PROCESSED_DIR, exist_ok=True)
    os.makedirs(config.OUTPUTS_DIR, exist_ok=True)

    df = _load_pipeline()
    budget = build_budget(df)
    n = config.BUDGET_TRAILING_MONTHS
    actuals, win_months = actuals_trailing(df, n)
    bridge, detail = pvm_bridge(budget, actuals, n)
    fvb, budget_monthly = forecast_vs_budget(budget)

    # Write the plan.
    budget_out = budget.copy()
    budget_out["budget_monthly_count"] = budget_out["budget_monthly_count"].round(2)
    budget_out["budget_avg_size"] = budget_out["budget_avg_size"].round().astype(int)
    budget_out["budget_monthly_bookings"] = budget_out["budget_monthly_bookings"].round().astype(int)
    budget_out.reset_index().to_csv(os.path.join(config.DATA_DIR, "budget_by_segment.csv"), index=False)

    detail.to_csv(os.path.join(PROCESSED_DIR, "variance_pvm.csv"), index=False)

    fvb_out = fvb[["month", "budget", "weighted", "segment_calibrated",
                   "best_case", "gap_weighted", "gap_calibrated", "coverage"]]
    fvb_out.to_csv(os.path.join(PROCESSED_DIR, "forecast_vs_budget.csv"), index=False)

    summary = {
        "asof": config.ASOF_DATE,
        "plan_growth_target": config.PLAN_GROWTH_TARGET,
        "trailing_window": [str(win_months[0]), str(win_months[-1])],
        "budget_monthly_total": int(round(budget_monthly)),
        "pvm_bridge": {k: int(round(v)) for k, v in bridge.items()},
        "forecast_horizon_vs_budget": {
            "budget_total": int(fvb["budget"].sum()),
            "weighted_total": int(fvb["weighted"].sum()),
            "calibrated_total": int(fvb["segment_calibrated"].sum()),
            "gap_weighted_total": int(fvb["gap_weighted"].sum()),
            "gap_calibrated_total": int(fvb["gap_calibrated"].sum()),
        },
    }
    with open(os.path.join(config.OUTPUTS_DIR, "variance_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=2)

    # Console.
    print("Budget and variance analysis")
    print(f"  plan growth target:  {config.PLAN_GROWTH_TARGET:.0%} on volume over run-rate")
    print(f"  budget / month:      {_fmt(budget_monthly)} bookings")
    print()
    print("  plan by segment (monthly):")
    for seg in config.SEGMENTS:
        r = budget.loc[seg]
        print(f"    {seg:<15}{r['budget_monthly_count']:>6.1f} deals  x {_fmt(r['budget_avg_size']):>10}"
              f"  = {_fmt(r['budget_monthly_bookings']):>12}")
    print()
    print(f"  Actuals vs Budget bridge  (trailing {n} months, {win_months[0]} to {win_months[-1]}):")
    print(f"    Budget bookings    {_fmt(bridge['budget_total']):>14}")
    print(f"      price effect     {_signed(bridge['price']):>14}")
    print(f"      volume effect    {_signed(bridge['volume']):>14}")
    print(f"      mix effect       {_signed(bridge['mix']):>14}")
    print(f"    Actual bookings    {_fmt(bridge['actual_total']):>14}   (variance {_signed(bridge['total_variance'])})")
    check = bridge["price"] + bridge["volume"] + bridge["mix"]
    print(f"    check price+volume+mix = {_signed(check)}  vs total variance {_signed(bridge['total_variance'])}"
          f"   -> {'OK' if abs(check - bridge['total_variance']) < 1 else 'MISMATCH'}")
    print()
    print("  per-segment detail:")
    print(f"    {'segment':<13}{'budget':>12}{'actual':>12}{'variance':>12}")
    for _, r in detail.iterrows():
        print(f"    {r['segment']:<13}{_fmt(r['budget_bookings']):>12}{_fmt(r['actual_bookings']):>12}{_signed(r['variance']):>12}")
    print()
    print("  Forecast vs Budget (horizon, weighted forecast):")
    print(f"    {'month':<9}{'budget':>12}{'weighted':>12}{'calibrated':>12}{'gap(wtd)':>12}{'coverage':>10}")
    for _, r in fvb.iterrows():
        print(f"    {r['month']:<9}{_fmt(r['budget']):>12}{_fmt(r['weighted']):>12}{_fmt(r['segment_calibrated']):>12}"
              f"{_signed(r['gap_weighted']):>12}{r['coverage']:>9.2f}x")
    tot_b = int(fvb["budget"].sum()); tot_w = int(fvb["weighted"].sum()); tot_c = int(fvb["segment_calibrated"].sum())
    print(f"    {'TOTAL':<9}{_fmt(tot_b):>12}{_fmt(tot_w):>12}{_fmt(tot_c):>12}{_signed(tot_w-tot_b):>12}")


if __name__ == "__main__":
    main()
