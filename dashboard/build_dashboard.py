"""Build a single self-contained HTML dashboard from the pipeline outputs.

No server and no external libraries: the charts are inline SVG and the styling
is inline CSS, so outputs/dashboard.html opens with a double-click. See
powerbi_instructions.md to point Power BI at the same CSVs for an interactive
version. All data is synthetic.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

PROCESSED_DIR = os.path.join(config.DATA_DIR, "processed")

# Palette, matching the credit early-warning dashboard.
INK = "#1f2733"
MUTED = "#6b7785"
ACCENT = "#2f6fb0"
CALIB = "#8e44ad"
GRID = "#e6e9ee"
BAR = "#b7c4d4"
POS = "#2e7d52"   # favorable
NEG = "#c0392b"   # unfavorable
STEEL = "#51627a"


def _m(x) -> str:
    x = float(x)
    if abs(x) >= 1e6:
        return f"${x/1e6:.2f}M"
    if abs(x) >= 1e3:
        return f"${x/1e3:.0f}K"
    return f"${x:,.0f}"


def _money(x) -> str:
    return f"${float(x):,.0f}"


def _signed_m(x) -> str:
    return ("+" if x >= 0 else "-") + _m(abs(x))


def _mon_label(period_str: str) -> str:
    return datetime.strptime(period_str, "%Y-%m").strftime("%b")


# ---------- charts ----------

def _bookings_chart(actuals: pd.DataFrame, fvb: pd.DataFrame, budget_monthly: float) -> str:
    w, h = 1000, 300
    pad_l, pad_r, pad_t, pad_b = 56, 16, 24, 40
    base_y = h - pad_b
    a_months = actuals["month"].tolist()
    f_months = fvb["month"].tolist()
    months = a_months + f_months
    n = len(months)
    slot = (w - pad_l - pad_r) / n

    ymax = max(actuals["actual_bookings"].max(), fvb["weighted"].max(), budget_monthly) * 1.12

    def X(i):
        return pad_l + slot * (i + 0.5)

    def Y(v):
        return pad_t + (base_y - pad_t) * (1 - v / ymax)

    p = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Bookings history and forecast">']
    # gridlines + y labels
    for g in range(5):
        v = ymax * g / 4
        y = Y(v)
        p.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-pad_r}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        p.append(f'<text x="{pad_l-8}" y="{y+3:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">{_m(v)}</text>')
    # actual bars
    bw = slot * 0.5
    for i in range(len(a_months)):
        v = float(actuals["actual_bookings"].iloc[i])
        y = Y(v)
        p.append(f'<rect x="{X(i)-bw/2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{base_y-y:.1f}" '
                 f'rx="2" fill="{BAR}"/>')
    # divider between actual and forecast
    dx = pad_l + slot * len(a_months)
    p.append(f'<line x1="{dx:.1f}" y1="{pad_t}" x2="{dx:.1f}" y2="{base_y}" stroke="{MUTED}" '
             f'stroke-width="1" stroke-dasharray="3 3" opacity="0.5"/>')
    p.append(f'<text x="{pad_l+slot*0.2:.1f}" y="{pad_t-8}" font-size="11" fill="{MUTED}">Actual</text>')
    p.append(f'<text x="{dx+slot*0.2:.1f}" y="{pad_t-8}" font-size="11" fill="{MUTED}">Forecast</text>')
    # budget reference over forecast window
    by = Y(budget_monthly)
    p.append(f'<line x1="{dx:.1f}" y1="{by:.1f}" x2="{w-pad_r:.1f}" y2="{by:.1f}" stroke="{STEEL}" '
             f'stroke-width="1.5" stroke-dasharray="5 4"/>')
    p.append(f'<text x="{w-pad_r:.1f}" y="{by-6:.1f}" text-anchor="end" font-size="10" fill="{STEEL}">Plan {_m(budget_monthly)}/mo</text>')
    # forecast lines (weighted + calibrated)
    fi = list(range(len(a_months), n))
    for col, color in [("weighted", ACCENT), ("segment_calibrated", CALIB)]:
        pts = " ".join(f"{X(i):.1f},{Y(float(fvb[col].iloc[i-len(a_months)])):.1f}" for i in fi)
        p.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.6"/>')
        for i in fi:
            cx, cy = X(i), Y(float(fvb[col].iloc[i-len(a_months)]))
            p.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3" fill="{color}"/>')
    # x labels
    for i, m in enumerate(months):
        p.append(f'<text x="{X(i):.1f}" y="{h-16}" text-anchor="middle" font-size="10" fill="{MUTED}">{_mon_label(m)}</text>')
    p.append("</svg>")
    legend = (
        f'<span class="lg"><i style="background:{BAR}"></i>Actual bookings</span>'
        f'<span class="lg"><i style="background:{ACCENT}"></i>Weighted forecast</span>'
        f'<span class="lg"><i style="background:{CALIB}"></i>Calibrated forecast</span>'
        f'<span class="lg"><i style="background:{STEEL}"></i>Plan</span>'
    )
    return f'<div class="chart">{"".join(p)}</div><div class="legend">{legend}</div>'


def _waterfall(bridge: dict) -> str:
    w, h = 620, 280
    pad_l, pad_r, pad_t, pad_b = 52, 16, 26, 42
    base_y = h - pad_b
    budget = bridge["budget_total"]
    actual = bridge["actual_total"]
    steps = [
        ("Budget", budget, "total"),
        ("Price", bridge["price"], "delta"),
        ("Volume", bridge["volume"], "delta"),
        ("Mix", bridge["mix"], "delta"),
        ("Actual", actual, "total"),
    ]
    ymax = max(budget, actual) * 1.14
    slot = (w - pad_l - pad_r) / len(steps)
    bw = slot * 0.5

    def Y(v):
        return pad_t + (base_y - pad_t) * (1 - v / ymax)

    p = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Variance bridge">']
    for g in range(5):
        v = ymax * g / 4
        y = Y(v)
        p.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-pad_r}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        p.append(f'<text x="{pad_l-8}" y="{y+3:.1f}" text-anchor="end" font-size="10" fill="{MUTED}">{_m(v)}</text>')

    running = 0.0
    for idx, (name, val, kind) in enumerate(steps):
        cx = pad_l + slot * (idx + 0.5)
        x = cx - bw / 2
        if kind == "total":
            top, bottom = Y(val), base_y
            color = STEEL
            label_val = _m(val)
            running = val
        else:
            start = running
            end = running + val
            top, bottom = Y(max(start, end)), Y(min(start, end))
            color = POS if val >= 0 else NEG
            label_val = _signed_m(val)
            running = end
        height = max(1.5, bottom - top)
        p.append(f'<rect x="{x:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{height:.1f}" rx="2" fill="{color}"/>')
        p.append(f'<text x="{cx:.1f}" y="{top-6:.1f}" text-anchor="middle" font-size="10" fill="{INK}">{label_val}</text>')
        p.append(f'<text x="{cx:.1f}" y="{h-16}" text-anchor="middle" font-size="11" fill="{MUTED}">{name}</text>')
        # connector to next bar
        if idx < len(steps) - 1 and kind != "total" or (idx == 0):
            yline = Y(running)
            nx = pad_l + slot * (idx + 1) + (slot - bw) / 2
            p.append(f'<line x1="{cx+bw/2:.1f}" y1="{yline:.1f}" x2="{nx:.1f}" y2="{yline:.1f}" '
                     f'stroke="{MUTED}" stroke-width="1" stroke-dasharray="3 3" opacity="0.6"/>')
    p.append("</svg>")
    return f'<div class="chart">{"".join(p)}</div>'


# ---------- tables ----------

def _segment_table(pvm: pd.DataFrame) -> str:
    rows = []
    for _, r in pvm.iterrows():
        v = int(r["variance"])
        cls = "fav" if v >= 0 else "unfav"
        rows.append(
            f"<tr><td>{r['segment']}</td>"
            f"<td class='num'>{_money(r['budget_bookings'])}</td>"
            f"<td class='num'>{_money(r['actual_bookings'])}</td>"
            f"<td class='num {cls}'>{_signed_m(v)}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Segment</th><th class='num'>Budget</th>"
        "<th class='num'>Actual</th><th class='num'>Variance</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>"
    )


def _forecast_table(fvb: pd.DataFrame) -> str:
    rows = []
    for _, r in fvb.iterrows():
        gap = int(r["gap_weighted"])
        gcls = "fav" if gap >= 0 else "unfav"
        cov = float(r["coverage"])
        ccls = "unfav" if cov < 2.0 else ""
        rows.append(
            f"<tr><td>{_mon_label(r['month'])} {r['month'][:4]}</td>"
            f"<td class='num'>{_money(r['budget'])}</td>"
            f"<td class='num'>{_money(r['weighted'])}</td>"
            f"<td class='num'>{_money(r['segment_calibrated'])}</td>"
            f"<td class='num {gcls}'>{_signed_m(gap)}</td>"
            f"<td class='num {ccls}'>{cov:.2f}x</td></tr>"
        )
    return (
        "<table><thead><tr><th>Month</th><th class='num'>Plan</th><th class='num'>Weighted</th>"
        "<th class='num'>Calibrated</th><th class='num'>Gap</th><th class='num'>Coverage</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _memo_html(md: str) -> str:
    out, in_list = [], False
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            if in_list:
                out.append("</ul>"); in_list = False
            out.append(f"<h3>{s[3:]}</h3>")
        elif s.startswith("# ") or s.startswith("---") or (s.startswith("_") and s.endswith("_")):
            continue
        elif s.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{s[2:]}</li>")
        elif s == "":
            if in_list:
                out.append("</ul>"); in_list = False
        else:
            if in_list:
                out.append("</ul>"); in_list = False
            out.append(f"<p>{s}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


CSS = """
* { box-sizing: border-box; }
body { font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
  color: #1f2733; margin: 0; background: #f4f6f9; }
.wrap { max-width: 1080px; margin: 0 auto; padding: 28px 22px 60px; }
h1 { font-size: 22px; margin: 0 0 2px; }
.sub { color: #6b7785; font-size: 13px; margin-bottom: 22px; }
.tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 26px; }
.tile { background: #fff; border: 1px solid #e6e9ee; border-radius: 10px; padding: 16px; }
.tile .k { font-size: 23px; font-weight: 700; }
.tile .l { font-size: 12px; color: #6b7785; margin-top: 4px; }
.tile .d { font-size: 12px; margin-top: 6px; font-weight: 600; }
.fav { color: #2e7d52; } .unfav { color: #c0392b; }
.card { background: #fff; border: 1px solid #e6e9ee; border-radius: 10px; padding: 18px 18px 10px; margin-bottom: 22px; }
.card h2 { font-size: 15px; margin: 0 0 14px; }
.grid2 { display: grid; grid-template-columns: 1.15fr 1fr; gap: 22px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #eef1f4; vertical-align: top; }
th { font-size: 11px; text-transform: uppercase; letter-spacing: .03em; color: #6b7785; }
td.num, th.num { text-align: left; }
small { color: #6b7785; }
.chart { margin-top: 4px; }
.legend { font-size: 12px; color: #6b7785; margin: 8px 0 10px; }
.lg { margin-right: 16px; } .lg i { display: inline-block; width: 11px; height: 11px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
.memo h3 { font-size: 13px; margin: 14px 0 6px; color: #1f2733; }
.memo p { font-size: 13px; line-height: 1.5; margin: 6px 0; }
.memo ul { margin: 6px 0; padding-left: 18px; } .memo li { font-size: 13px; line-height: 1.5; margin: 3px 0; }
.foot { color: #6b7785; font-size: 11px; margin-top: 10px; }
@media (max-width: 820px) { .tiles { grid-template-columns: repeat(2,1fr);} .grid2 { grid-template-columns: 1fr; } }
"""


def run() -> str:
    var = json.loads(open(os.path.join(config.OUTPUTS_DIR, "variance_summary.json")).read())
    fc = json.loads(open(os.path.join(config.OUTPUTS_DIR, "forecast_summary.json")).read())
    actuals = pd.read_csv(os.path.join(PROCESSED_DIR, "bookings_actuals.csv"))
    fvb = pd.read_csv(os.path.join(PROCESSED_DIR, "forecast_vs_budget.csv"))
    pvm = pd.read_csv(os.path.join(PROCESSED_DIR, "variance_pvm.csv"))
    memo_md = open(os.path.join(config.OUTPUTS_DIR, "variance_memo.md"), encoding="utf-8").read()

    bridge = var["pvm_bridge"]
    fwd = var["forecast_horizon_vs_budget"]
    budget_monthly = var["budget_monthly_total"]
    var_pct = bridge["total_variance"] / bridge["budget_total"]
    near_cov = float(fvb.iloc[0]["coverage"])

    def delta(v, positive_good=True):
        good = (v >= 0) == positive_good
        cls = "fav" if good else "unfav"
        return f'<div class="d {cls}">{_signed_m(v)} vs plan</div>'

    tiles = f"""
    <div class="tiles">
      <div class="tile"><div class="k">{_m(bridge['actual_total'])}</div>
        <div class="l">Trailing bookings &middot; last {config.BUDGET_TRAILING_MONTHS} mo</div>
        <div class="d unfav">{var_pct:+.0%} vs plan</div></div>
      <div class="tile"><div class="k">{_m(fwd['weighted_total'])}</div>
        <div class="l">Weighted forecast &middot; next {fc['horizon_months']} mo</div>{delta(fwd['gap_weighted_total'])}</div>
      <div class="tile"><div class="k">{_m(fwd['calibrated_total'])}</div>
        <div class="l">Calibrated forecast</div>{delta(fwd['gap_calibrated_total'])}</div>
      <div class="tile"><div class="k">{fc['win_rate_overall']*100:.0f}%</div>
        <div class="l">Historical win rate</div>
        <div class="d" style="color:{MUTED}">near-term coverage {near_cov:.1f}x</div></div>
    </div>"""

    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>FP&amp;A Pipeline-to-Forecast Dashboard</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<h1>AI FP&amp;A Pipeline-to-Forecast Engine</h1>"
        f"<div class='sub'>As of {var['asof']} &middot; forecast window {fc['forecast_window'][0]} to "
        f"{fc['forecast_window'][1]} &middot; plan at {var['plan_growth_target']*100:.0f}% growth on run-rate "
        f"&middot; synthetic data</div>"
        + tiles
        + f"<div class='card'><h2>Bookings: history and forecast</h2>"
          f"{_bookings_chart(actuals, fvb, budget_monthly)}</div>"
        + "<div class='grid2'>"
        + f"<div class='card'><h2>Variance bridge &middot; last {config.BUDGET_TRAILING_MONTHS} months</h2>"
          f"{_waterfall(bridge)}"
          f"<p class='foot'>Actual minus budget, decomposed into price, volume and mix. "
          f"The three effects reconcile to the total variance.</p></div>"
        + f"<div class='card'><h2>Variance by segment</h2>{_segment_table(pvm)}</div>"
        + "</div>"
        + f"<div class='card'><h2>Forecast vs plan by month</h2>{_forecast_table(fvb)}"
          f"<p class='foot'>Coverage is the full open pipeline for the month divided by plan; "
          f"below 2.0x is flagged as thin. Weighted uses CRM stage probabilities; calibrated "
          f"re-weights by historical segment win rates.</p></div>"
        + f"<div class='card memo'><h2>Automated variance commentary</h2>{_memo_html(memo_md)}"
          f"<p class='foot'>Generated from the computed figures only (template path; set "
          f"ANTHROPIC_API_KEY for the Claude-written version). Synthetic data.</p></div>"
        + "</div></body></html>"
    )

    os.makedirs(config.OUTPUTS_DIR, exist_ok=True)
    out = os.path.join(config.OUTPUTS_DIR, "dashboard.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"Dashboard -> {os.path.relpath(out, config.BASE_DIR)}")
    return out


if __name__ == "__main__":
    run()
