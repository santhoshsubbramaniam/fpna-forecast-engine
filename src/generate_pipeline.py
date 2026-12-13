"""Generate a synthetic CRM sales pipeline.

Produces a realistic-looking table of deals (open and closed) that later
slices turn into a driver-based revenue forecast and variance analysis.
Everything here is synthetic and reproducible from the seed in config.py.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import config


def _assign_amounts(seg: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Draw a deal amount per row from a per-segment lognormal, rounded."""
    amount = np.empty(len(seg), dtype=float)
    for name, (median, sigma) in config.SEGMENT_ACV.items():
        mask = seg == name
        n = int(mask.sum())
        if n:
            amount[mask] = rng.lognormal(mean=np.log(median), sigma=sigma, size=n)
    # Round to the nearest 100 so the figures read like real deal amounts.
    return np.round(amount, -2)


def _assign_stages(age_days: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Assign each deal a current stage.

    Older deals are more likely to have resolved (won or lost). Resolved deals
    split into Won/Lost by the base win rate; open deals land in a funnel stage
    weighted toward the early stages.
    """
    n = len(age_days)
    # Probability a deal has resolved grows with its age.
    p_resolved = np.clip(0.15 + (age_days / (config.HISTORY_MONTHS * 30)) * 0.80, 0, 0.95)
    resolved = rng.random(n) < p_resolved

    won = resolved & (rng.random(n) < config.BASE_WIN_RATE)
    lost = resolved & ~won
    open_mask = ~resolved

    stage = np.empty(n, dtype=object)
    stage[won] = "Closed Won"
    stage[lost] = "Closed Lost"
    k = int(open_mask.sum())
    if k:
        stage[open_mask] = rng.choice(
            config.OPEN_STAGES, size=k, p=config.OPEN_STAGE_WEIGHTS
        )
    return stage


def _assign_close_dates(
    asof: np.datetime64,
    created: np.ndarray,
    stage: np.ndarray,
    age_days: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """Close date: actual (in the past) for resolved deals, expected (future)
    for open deals, sooner for later-stage deals."""
    n = len(stage)
    close = np.empty(n, dtype="datetime64[D]")

    closed_mask = np.isin(stage, ["Closed Won", "Closed Lost"])
    frac = rng.uniform(0.3, 1.0, n)
    closed_days = (age_days * frac).astype(int)
    close[closed_mask] = created[closed_mask] + closed_days[closed_mask].astype("timedelta64[D]")

    for st, (lo, hi) in config.CLOSE_WINDOWS.items():
        m = stage == st
        cnt = int(m.sum())
        if cnt:
            days = rng.integers(lo, hi, cnt)
            close[m] = asof + days.astype("timedelta64[D]")
    return close


def build() -> pd.DataFrame:
    rng = np.random.default_rng(config.RANDOM_SEED)
    n = config.N_DEALS
    asof = np.datetime64(pd.Timestamp(config.ASOF_DATE), "D")

    seg = rng.choice(
        list(config.SEGMENTS), size=n, p=list(config.SEGMENTS.values())
    )
    product = rng.choice(config.PRODUCTS, size=n)
    region = rng.choice(config.REGIONS, size=n, p=config.REGION_WEIGHTS)
    owner = rng.choice(config.REPS, size=n)
    amount = _assign_amounts(seg, rng)

    age_days = rng.integers(0, config.HISTORY_MONTHS * 30, size=n)
    created = asof - age_days.astype("timedelta64[D]")
    stage = _assign_stages(age_days, rng)
    close = _assign_close_dates(asof, created, stage, age_days, rng)

    stage_prob = np.array([config.STAGES[s] for s in stage])

    df = pd.DataFrame(
        {
            "deal_id": [f"D{100000 + i}" for i in range(n)],
            "segment": seg,
            "product": product,
            "region": region,
            "owner": owner,
            "amount": amount.astype(int),
            "stage": stage,
            "stage_probability": stage_prob,
            "created_date": pd.to_datetime(created),
            "close_date": pd.to_datetime(close),
        }
    )
    df["is_closed"] = df["stage"].isin(["Closed Won", "Closed Lost"])
    df["is_won"] = df["stage"] == "Closed Won"
    # Expected (probability-weighted) value. A closed-won deal counts fully;
    # a closed-lost deal counts zero; open deals count by stage probability.
    df["weighted_value"] = (df["amount"] * df["stage_probability"]).round().astype(int)
    df["close_month"] = df["close_date"].dt.to_period("M").astype(str)

    return df.sort_values("created_date").reset_index(drop=True)


def _summarize(df: pd.DataFrame) -> None:
    import os

    open_df = df[~df["is_closed"]]
    resolved = df[df["is_closed"]]
    won = int(df["is_won"].sum())
    lost = int((resolved.shape[0]) - won)
    win_rate = won / max(won + lost, 1)

    print("Synthetic CRM pipeline generated")
    print(f"  file:            {os.path.relpath(config.PIPELINE_CSV, config.BASE_DIR)}")
    print(f"  as of:           {config.ASOF_DATE}")
    print(f"  total deals:     {len(df):,}")
    print(f"  open deals:      {len(open_df):,}")
    print(f"  closed deals:    {len(resolved):,}  (won {won:,} / lost {lost:,}, win rate {win_rate:.0%})")
    print(f"  open pipeline:   ${open_df['amount'].sum():,.0f} total  |  ${open_df['weighted_value'].sum():,.0f} weighted")
    print()
    print("  deals by stage:")
    stage_order = list(config.STAGES)
    counts = df["stage"].value_counts().reindex(stage_order).fillna(0).astype(int)
    for st in stage_order:
        print(f"    {st:<16}{counts[st]:>5}")
    print()
    print("  deals by segment:")
    for seg, cnt in df["segment"].value_counts().items():
        avg = df.loc[df["segment"] == seg, "amount"].mean()
        print(f"    {seg:<16}{cnt:>5}   avg ${avg:,.0f}")


def main() -> None:
    import os

    df = build()
    os.makedirs(config.DATA_DIR, exist_ok=True)
    df.to_csv(config.PIPELINE_CSV, index=False)
    _summarize(df)


if __name__ == "__main__":
    main()
