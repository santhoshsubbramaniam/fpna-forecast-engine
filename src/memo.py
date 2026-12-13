"""Automated FP&A variance commentary.

Reads the computed forecast + variance outputs, assembles a structured facts
object, and writes a plain-English variance memo. Two paths:

  - template (default): a deterministic narrative built only from the computed
    numbers. Runs offline, needs no API key, and cannot invent figures.
  - LLM (optional): if ANTHROPIC_API_KEY is set and the `anthropic` package is
    installed, Claude rephrases the SAME facts into fluent prose, instructed to
    use only the provided numbers. Any failure falls back to the template.

The template is the ground truth and the safety net; the LLM only ever
restates facts it was handed, never sources its own. Run:  python -m src.memo
"""

from __future__ import annotations

import json
import os

import pandas as pd

import config

PROCESSED_DIR = os.path.join(config.DATA_DIR, "processed")
MODEL_ENV = "FPNA_MODEL"
DEFAULT_MODEL = "claude-sonnet-5-5"


# ---------- formatting helpers ----------

def _money(x) -> str:
    return f"${x:,.0f}"


def _signed(x) -> str:
    return f"+${x:,.0f}" if x >= 0 else f"-${abs(x):,.0f}"


def _pct(x) -> str:
    return f"{x:.0%}"


# ---------- facts ----------

def _load_json(name: str) -> dict:
    path = os.path.join(config.OUTPUTS_DIR, name)
    if not os.path.exists(path):
        raise FileNotFoundError(f"{name} not found. Run src.forecast and src.variance first.")
    with open(path) as fh:
        return json.load(fh)


def build_facts() -> dict:
    var = _load_json("variance_summary.json")
    fc = _load_json("forecast_summary.json")
    pvm = pd.read_csv(os.path.join(PROCESSED_DIR, "variance_pvm.csv"))
    fvb = pd.read_csv(os.path.join(PROCESSED_DIR, "forecast_vs_budget.csv"))

    bridge = var["pvm_bridge"]
    total_var = bridge["total_variance"]
    denom = abs(total_var) if total_var else 1

    # Drivers of the trailing variance, largest first.
    driver_defs = [
        ("volume", "deal volume", bridge["volume"]),
        ("mix", "segment mix", bridge["mix"]),
        ("price", "average deal size", bridge["price"]),
    ]
    drivers = sorted(driver_defs, key=lambda d: abs(d[2]), reverse=True)
    drivers = [
        {"key": k, "label": lbl, "amount": amt, "share": round(amt / denom, 3)}
        for k, lbl, amt in drivers
    ]

    worst = pvm.loc[pvm["variance"].idxmin()]
    best = pvm.loc[pvm["variance"].idxmax()]

    # Forward coverage signals.
    cov_near = float(fvb.iloc[0]["coverage"])
    cov_min_row = fvb.loc[fvb["coverage"].idxmin()]
    neg = fvb[fvb["gap_weighted"] < 0]
    first_neg_month = str(neg.iloc[0]["month"]) if len(neg) else None

    fwd = var["forecast_horizon_vs_budget"]

    return {
        "asof": var["asof"],
        "plan_growth_target": var["plan_growth_target"],
        "trailing_window": f"{var['trailing_window'][0]} to {var['trailing_window'][1]}",
        "horizon_window": f"{fc['forecast_window'][0]} to {fc['forecast_window'][1]}",
        "trailing": {
            "budget": bridge["budget_total"],
            "actual": bridge["actual_total"],
            "variance": total_var,
            "variance_pct": total_var / bridge["budget_total"] if bridge["budget_total"] else 0,
            "drivers": drivers,
            "worst_segment": {"segment": worst["segment"], "variance": int(worst["variance"])},
            "best_segment": {"segment": best["segment"], "variance": int(best["variance"])},
        },
        "forward": {
            "budget": fwd["budget_total"],
            "weighted": fwd["weighted_total"],
            "calibrated": fwd["calibrated_total"],
            "gap_weighted": fwd["gap_weighted_total"],
            "gap_calibrated": fwd["gap_calibrated_total"],
            "coverage_near": cov_near,
            "coverage_min": float(cov_min_row["coverage"]),
            "coverage_min_month": str(cov_min_row["month"]),
            "first_negative_month": first_neg_month,
        },
        "win_rate_overall": fc["win_rate_overall"],
        "win_rate_by_segment": fc["win_rate_by_segment"],
    }


# ---------- template memo ----------

def template_memo(f: dict) -> str:
    t = f["trailing"]
    fw = f["forward"]
    below = t["variance"] < 0
    dir_word = "below" if below else "above"

    d = t["drivers"]
    driver_bits = ", ".join(
        f"{x['label']} ({_signed(x['amount'])}, {_pct(abs(x['share']))} of the gap)" for x in d
    )

    worst = t["worst_segment"]
    seg = worst["segment"]
    seg_win = f["win_rate_by_segment"].get(seg)
    seg_win_txt = f" (historical win rate {_pct(seg_win)})" if seg_win is not None else ""

    cal_short = fw["gap_calibrated"] < 0
    cal_word = "short of" if cal_short else "ahead of"

    neg = fw["first_negative_month"]
    neg_bit = (
        f" The weighted forecast first falls below plan in {neg}."
        if neg else " The weighted forecast stays at or above plan across the horizon."
    )

    lines = []
    lines.append("# Revenue Variance Commentary")
    lines.append("")
    lines.append(f"_As of {f['asof']}. All figures synthetic._")
    lines.append("")
    lines.append(f"## Trailing performance ({f['trailing_window']})")
    lines.append(
        f"Bookings of {_money(t['actual'])} came in {_money(abs(t['variance']))} "
        f"({_pct(abs(t['variance_pct']))}) {dir_word} the {_money(t['budget'])} plan, "
        f"which assumed {_pct(f['plan_growth_target'])} growth on the recent run-rate. "
        f"The variance was driven mainly by {driver_bits}. "
        f"{seg} saw the largest segment {'shortfall' if worst['variance'] < 0 else 'upside'} "
        f"at {_signed(worst['variance'])}{seg_win_txt}."
    )
    lines.append("")
    lines.append(f"## Forward outlook ({f['horizon_window']})")
    lines.append(
        f"The weighted pipeline forecast is {_money(fw['weighted'])} against a "
        f"{_money(fw['budget'])} plan, a gap of {_signed(fw['gap_weighted'])}. "
        f"On a history-calibrated basis the forecast is {_money(fw['calibrated'])}, "
        f"{_money(abs(fw['gap_calibrated']))} {cal_word} plan. "
        f"Near-term pipeline coverage is {fw['coverage_near']:.2f}x, thinning to "
        f"{fw['coverage_min']:.2f}x by {fw['coverage_min_month']}.{neg_bit}"
    )
    lines.append("")
    lines.append("## Watch items")
    lines.append(
        f"- Out-month coverage drops to {fw['coverage_min']:.2f}x by "
        f"{fw['coverage_min_month']}, flagging a thin late-horizon pipeline."
    )
    lines.append(
        f"- {seg} is the largest trailing shortfall ({_signed(worst['variance'])}){seg_win_txt}; "
        f"probe deal flow and conversion there first."
    )
    cal_gap = fw["weighted"] - fw["calibrated"]
    hot_word = "hot" if cal_gap > 0 else "conservative"
    lines.append(
        f"- Weighted and calibrated forecasts differ by {_money(abs(cal_gap))}; the CRM stage "
        f"probabilities are running {hot_word} versus the {_pct(f['win_rate_overall'])} "
        f"historical win rate."
    )
    return "\n".join(lines)


# ---------- optional LLM memo ----------

def _prompt(facts: dict) -> str:
    return (
        "You are an FP&A analyst writing a brief revenue variance commentary for "
        "leadership. Use ONLY the figures in the FACTS JSON below. Do not invent, "
        "estimate, round differently, or add any number that is not present. Write "
        "clean markdown with three short sections: '## Trailing performance', "
        "'## Forward outlook', and '## Watch items' (2-3 bullets). Be concise and "
        "neutral. Do not use em dashes.\n\n"
        f"FACTS:\n{json.dumps(facts, indent=2)}"
    )


def llm_memo(facts: dict):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic
    except ImportError:
        return None
    try:
        client = anthropic.Anthropic(api_key=key)
        model = os.environ.get(MODEL_ENV, DEFAULT_MODEL)
        resp = client.messages.create(
            model=model,
            max_tokens=900,
            messages=[{"role": "user", "content": _prompt(facts)}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text").strip()
        return text or None
    except Exception:
        return None


# ---------- main ----------

def main() -> None:
    os.makedirs(config.OUTPUTS_DIR, exist_ok=True)
    facts = build_facts()

    body = llm_memo(facts)
    source = "Claude" if body else "template"
    if not body:
        body = template_memo(facts)

    out_path = os.path.join(config.OUTPUTS_DIR, "variance_memo.md")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(body)
        fh.write(f"\n\n---\n_Generated by the {source} path from computed figures only._\n")

    print(f"Variance memo written ({source} path): "
          f"{os.path.relpath(out_path, config.BASE_DIR)}\n")
    print(body)


if __name__ == "__main__":
    main()
