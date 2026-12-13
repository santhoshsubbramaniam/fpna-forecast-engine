"""Build a single self-contained, interactive HTML dashboard.

No server and no external libraries: inline SVG, inline CSS, and vanilla JS, so
outputs/dashboard.html opens with a double-click or over GitHub Pages. It carries
its own dark "executive" look (distinct from the credit dashboard), hover
tooltips, clickable series toggles, and a live what-if simulator that re-forecasts
the horizon in the browser as you drag. See powerbi_instructions.md to point Power
BI at the same CSVs. All data is synthetic.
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

# Dark "executive" palette, deliberately its own identity.
BG = "#0e1726"
PANEL = "#16213a"
BORDER = "#24324d"
INK = "#e7edf6"        # primary text (light)
MUTED = "#93a4bd"
ACCENT = "#38bdf8"     # weighted forecast (cyan)
CALIB = "#c084fc"      # calibrated forecast (violet)
PLAN = "#fbbf24"       # plan line (amber)
GRID = "#243352"
BAR = "#45628c"        # actual bookings bars
POS = "#34d399"        # favorable
NEG = "#f87171"        # unfavorable
STEEL = "#5f7fab"      # waterfall totals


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


# ---------- static trailing waterfall (not affected by the forward sliders) ----------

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
        if (idx < len(steps) - 1 and kind != "total") or (idx == 0):
            yline = Y(running)
            nx = pad_l + slot * (idx + 1) + (slot - bw) / 2
            p.append(f'<line x1="{cx+bw/2:.1f}" y1="{yline:.1f}" x2="{nx:.1f}" y2="{yline:.1f}" '
                     f'stroke="{MUTED}" stroke-width="1" stroke-dasharray="3 3" opacity="0.6"/>')
    p.append("</svg>")
    return f'<div class="chart">{"".join(p)}</div>'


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
  color: #e7edf6; margin: 0;
  background: radial-gradient(1200px 600px at 20% -10%, #17233d 0%, #0e1726 55%, #0b1220 100%);
  min-height: 100vh; }
.wrap { max-width: 1120px; margin: 0 auto; padding: 30px 22px 70px; }
h1 { font-size: 23px; margin: 0 0 3px; letter-spacing: .2px; }
.sub { color: #93a4bd; font-size: 13px; margin-bottom: 8px; }
.srcbadge { display: inline-block; font-size: 11px; font-weight: 600; letter-spacing: .04em;
  text-transform: uppercase; color: #cbe8ff; background: rgba(56,189,248,.12);
  border: 1px solid rgba(56,189,248,.35); border-radius: 999px; padding: 3px 10px; margin-bottom: 22px; }
.tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 20px; }
.tile { background: #16213a; border: 1px solid #24324d; border-radius: 12px; padding: 16px 16px 15px;
  box-shadow: 0 1px 0 rgba(255,255,255,.03) inset; }
.tile .k { font-size: 24px; font-weight: 700; letter-spacing: .2px; }
.tile .l { font-size: 12px; color: #93a4bd; margin-top: 4px; }
.tile .d { font-size: 12px; margin-top: 7px; font-weight: 700; }
.fav { color: #34d399; } .unfav { color: #f87171; }
.card { background: #16213a; border: 1px solid #24324d; border-radius: 12px;
  padding: 18px 18px 12px; margin-bottom: 20px; }
.card h2 { font-size: 15px; margin: 0 0 14px; font-weight: 650; }
.card h2 .hint { font-size: 12px; font-weight: 400; color: #93a4bd; margin-left: 8px; }
.grid2 { display: grid; grid-template-columns: 1.15fr 1fr; gap: 20px; }
.grid2 > * { min-width: 0; }
table { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #1e2b45; vertical-align: top; }
th { font-size: 11px; text-transform: uppercase; letter-spacing: .03em; color: #93a4bd; }
tbody tr:hover { background: rgba(56,189,248,.06); }
td.num, th.num { text-align: left; }
.chart { margin-top: 4px; position: relative; }
.legend { font-size: 12px; color: #93a4bd; margin: 8px 0 10px; }
.lg { margin-right: 16px; display: inline-flex; align-items: center; }
.lg.tog { cursor: pointer; user-select: none; }
.lg.tog.off { opacity: .4; text-decoration: line-through; }
.lg i { display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 6px; }
.memo h3 { font-size: 13px; margin: 14px 0 6px; color: #cfe0f2; }
.memo p { font-size: 13px; line-height: 1.55; margin: 6px 0; color: #c6d2e4; }
.memo ul { margin: 6px 0; padding-left: 18px; } .memo li { font-size: 13px; line-height: 1.55; margin: 3px 0; color: #c6d2e4; }
.foot { color: #7f90aa; font-size: 11px; margin-top: 10px; }
/* simulator */
.sim { border-color: rgba(56,189,248,.3); background:
  linear-gradient(180deg, rgba(56,189,248,.05), rgba(56,189,248,0) 60%), #16213a; }
.controls { display: grid; grid-template-columns: 1fr 1fr auto; gap: 22px; align-items: end; }
.ctrl label { display: block; font-size: 12px; color: #93a4bd; margin-bottom: 9px; }
.ctrl label b { color: #e7edf6; font-weight: 700; }
input[type=range] { width: 100%; -webkit-appearance: none; appearance: none; height: 5px;
  border-radius: 999px; background: #27374f; outline: none; cursor: grab; }
input[type=range]:active { cursor: grabbing; }
input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; appearance: none;
  width: 18px; height: 18px; border-radius: 50%; background: #38bdf8; cursor: pointer;
  border: 3px solid #0e1726; box-shadow: 0 0 0 1px #38bdf8; }
input[type=range]::-moz-range-thumb { width: 18px; height: 18px; border-radius: 50%;
  background: #38bdf8; cursor: pointer; border: 3px solid #0e1726; }
.reset { background: #22304b; color: #cfe0f2; border: 1px solid #33496e;
  border-radius: 8px; padding: 9px 16px; font-size: 13px; cursor: pointer; font-weight: 600; }
.reset:hover { background: #2a3a59; }
.simnote { color: #7f90aa; font-size: 11px; margin-top: 12px; }
.tip { position: fixed; pointer-events: none; z-index: 20; background: #0b1220;
  border: 1px solid #33496e; border-radius: 8px; padding: 7px 10px; font-size: 12px;
  color: #e7edf6; box-shadow: 0 6px 20px rgba(0,0,0,.5); opacity: 0; transition: opacity .08s; white-space: nowrap; }
.tip b { color: #93a4bd; font-weight: 600; }
.tablewrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.tablewrap table { min-width: 460px; }
.draghint { font-size: 10px; letter-spacing: .04em; text-transform: uppercase; color: #9fb4d4;
  background: rgba(56,189,248,.10); border: 1px solid rgba(56,189,248,.3);
  border-radius: 999px; padding: 2px 8px; margin-left: 8px; vertical-align: middle; white-space: nowrap; }
@media (max-width: 860px) {
  .tiles { grid-template-columns: repeat(2,1fr); }
  .grid2 { grid-template-columns: 1fr; }
  .controls { grid-template-columns: 1fr; }
}
"""


JS = r"""
const D = __DATA__;
const $ = (id) => document.getElementById(id);

const fmtAbs = (a) => {
  a = Math.abs(a);
  if (a >= 1e6) return "$" + (a / 1e6).toFixed(2) + "M";
  if (a >= 1e3) return "$" + (a / 1e3).toFixed(0) + "K";
  return "$" + Math.round(a).toLocaleString();
};
const money = (x) => (x < 0 ? "-" : "") + fmtAbs(x);
const signed = (x) => (x >= 0 ? "+" : "-") + fmtAbs(x);
const sum = (arr) => arr.reduce((a, b) => a + b, 0);

let gVal = D.defaultGrowth;   // plan growth target (forward)
let mVal = 1.0;               // win-rate multiplier
const show = { weighted: true, calibrated: true };

function recompute(g, m) {
  const bM = D.budgetBase * (1 + g);
  const budgetTotal = bM * D.fmonths.length;
  const weightedTotal = sum(D.weighted);
  const calib = D.calibratedBase.map((v) => v * m);
  const calibTotal = sum(calib);
  const coverage = D.bestCase.map((bc) => bc / bM);
  return {
    bM, budgetTotal, weightedTotal, calib, calibTotal,
    gapW: weightedTotal - budgetTotal,
    gapC: calibTotal - budgetTotal,
    coverage,
  };
}

function setDelta(el, v) {
  el.textContent = signed(v) + " vs plan";
  el.className = "d " + (v >= 0 ? "fav" : "unfav");
}

function updateKPIs(r) {
  setDelta($("kWeightedDelta"), r.gapW);
  $("kCalib").textContent = fmtAbs(r.calibTotal);
  setDelta($("kCalibDelta"), r.gapC);
  $("kCoverage").textContent = "near-term coverage " + r.coverage[0].toFixed(1) + "x";
}

function renderTable(r) {
  let rows = "";
  for (let i = 0; i < D.fmonths.length; i++) {
    const gap = D.weighted[i] - r.bM;
    const cov = r.coverage[i];
    const gcls = gap >= 0 ? "fav" : "unfav";
    const ccls = cov < 2.0 ? "unfav" : "";
    rows +=
      "<tr><td>" + D.fmonths[i] + " " + D.fyears[i] + "</td>" +
      "<td class='num'>" + money(r.bM) + "</td>" +
      "<td class='num'>" + money(D.weighted[i]) + "</td>" +
      "<td class='num'>" + money(r.calib[i]) + "</td>" +
      "<td class='num " + gcls + "'>" + signed(gap) + "</td>" +
      "<td class='num " + ccls + "'>" + cov.toFixed(2) + "x</td></tr>";
  }
  $("fvbBody").innerHTML = rows;
}

function drawChart(r) {
  const W = 1000, H = 300, pl = 56, pr = 16, pt = 26, pb = 40, base = H - pb;
  const months = D.amonths.concat(D.fmonths);
  const yearsAll = D.ayears.concat(D.fyears);
  const n = months.length, slot = (W - pl - pr) / n;
  const na = D.amonths.length;

  let ymax = 0;
  D.actual.forEach((v) => (ymax = Math.max(ymax, v)));
  if (show.weighted) D.weighted.forEach((v) => (ymax = Math.max(ymax, v)));
  if (show.calibrated) r.calib.forEach((v) => (ymax = Math.max(ymax, v)));
  ymax = Math.max(ymax, r.bM) * 1.14;

  const X = (i) => pl + slot * (i + 0.5);
  const Y = (v) => pt + (base - pt) * (1 - v / ymax);
  const p = [];
  p.push('<svg viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Bookings history and forecast">');

  for (let g = 0; g < 5; g++) {
    const v = (ymax * g) / 4, y = Y(v);
    p.push('<line x1="' + pl + '" y1="' + y.toFixed(1) + '" x2="' + (W - pr) + '" y2="' + y.toFixed(1) + '" stroke="' + D.c.grid + '" stroke-width="1"/>');
    p.push('<text x="' + (pl - 8) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end" font-size="11" fill="' + D.c.muted + '">' + fmtAbs(v) + "</text>");
  }
  // actual bars
  const bw = slot * 0.5;
  for (let i = 0; i < na; i++) {
    const v = D.actual[i], y = Y(v);
    p.push('<rect class="pt" data-s="Actual bookings" data-m="' + D.amonths[i] + " " + D.ayears[i] + '" data-v="' + v + '" x="' + (X(i) - bw / 2).toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + (base - y).toFixed(1) + '" rx="2" fill="' + D.c.bar + '"/>');
  }
  // divider + captions
  const dx = pl + slot * na;
  p.push('<line x1="' + dx.toFixed(1) + '" y1="' + pt + '" x2="' + dx.toFixed(1) + '" y2="' + base + '" stroke="' + D.c.muted + '" stroke-width="1" stroke-dasharray="3 3" opacity="0.5"/>');
  p.push('<text x="' + (pl + slot * 0.2).toFixed(1) + '" y="' + (pt - 9) + '" font-size="11" fill="' + D.c.muted + '">Actual</text>');
  p.push('<text x="' + (dx + slot * 0.2).toFixed(1) + '" y="' + (pt - 9) + '" font-size="11" fill="' + D.c.muted + '">Forecast</text>');
  // plan line over the forecast window
  const by = Y(r.bM);
  p.push('<line x1="' + dx.toFixed(1) + '" y1="' + by.toFixed(1) + '" x2="' + (W - pr).toFixed(1) + '" y2="' + by.toFixed(1) + '" stroke="' + D.c.plan + '" stroke-width="2" stroke-dasharray="6 4"/>');
  p.push('<text x="' + (W - pr).toFixed(1) + '" y="' + (by - 7).toFixed(1) + '" text-anchor="end" font-size="10" fill="' + D.c.plan + '">Plan ' + fmtAbs(r.bM) + "/mo</text>");
  // forecast lines
  const fi = [];
  for (let i = na; i < n; i++) fi.push(i);
  const series = [];
  if (show.weighted) series.push(["Weighted forecast", D.weighted, D.c.accent]);
  if (show.calibrated) series.push(["Calibrated forecast", r.calib, D.c.calib]);
  series.forEach(([name, arr, color]) => {
    const pts = fi.map((i) => X(i).toFixed(1) + "," + Y(arr[i - na]).toFixed(1)).join(" ");
    p.push('<polyline points="' + pts + '" fill="none" stroke="' + color + '" stroke-width="2.6"/>');
    fi.forEach((i) => {
      const v = arr[i - na];
      p.push('<circle class="pt" data-s="' + name + '" data-m="' + D.fmonths[i - na] + " " + D.fyears[i - na] + '" data-v="' + Math.round(v) + '" cx="' + X(i).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="4" fill="' + color + '" stroke="' + D.c.bg + '" stroke-width="1.5"/>');
    });
  });
  // x labels
  for (let i = 0; i < n; i++) {
    p.push('<text x="' + X(i).toFixed(1) + '" y="' + (H - 15) + '" text-anchor="middle" font-size="10" fill="' + D.c.muted + '">' + months[i] + "</text>");
  }
  p.push("</svg>");
  $("chart").innerHTML = p.join("");
  wireTips();
}

// ---------- tooltip ----------
const tip = () => $("tip");
function showTip(e, label, val) {
  const t = tip();
  t.innerHTML = "<b>" + label + "</b><br>" + money(Number(val));
  t.style.opacity = "1";
  const pad = 14;
  t.style.left = Math.min(e.clientX + pad, window.innerWidth - t.offsetWidth - 8) + "px";
  t.style.top = (e.clientY + pad) + "px";
}
function hideTip() { tip().style.opacity = "0"; }
function wireTips() {
  document.querySelectorAll("#chart .pt").forEach((el) => {
    el.addEventListener("mousemove", (e) =>
      showTip(e, el.getAttribute("data-s") + " &middot; " + el.getAttribute("data-m"), el.getAttribute("data-v")));
    el.addEventListener("mouseleave", hideTip);
  });
}

function renderAll() {
  const r = recompute(gVal, mVal);
  updateKPIs(r);
  renderTable(r);
  drawChart(r);
}

function wire() {
  const win = $("winSlider"), grow = $("growSlider");
  win.addEventListener("input", () => {
    mVal = Number(win.value) / 100;
    $("winLbl").textContent = Math.round(mVal * 100) + "% of historical";
    renderAll();
  });
  grow.addEventListener("input", () => {
    gVal = Number(grow.value) / 100;
    $("growLbl").textContent = Math.round(gVal * 100) + "%";
    renderAll();
  });
  $("resetBtn").addEventListener("click", () => {
    mVal = 1.0; gVal = D.defaultGrowth;
    win.value = 100; grow.value = Math.round(D.defaultGrowth * 100);
    $("winLbl").textContent = "100% of historical";
    $("growLbl").textContent = Math.round(D.defaultGrowth * 100) + "%";
    renderAll();
  });
  document.querySelectorAll(".lg.tog").forEach((el) => {
    el.addEventListener("click", () => {
      const s = el.getAttribute("data-s");
      show[s] = !show[s];
      el.classList.toggle("off", !show[s]);
      renderAll();
    });
  });
  renderAll();
}

document.addEventListener("DOMContentLoaded", wire);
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
    budget_default = float(fvb["budget"].iloc[0])
    growth_default = float(var["plan_growth_target"])
    budget_base = budget_default / (1 + growth_default)
    var_pct = bridge["total_variance"] / bridge["budget_total"]
    near_cov = float(fvb.iloc[0]["coverage"])

    # Data object the browser recomputes from.
    data = {
        "asof": var["asof"],
        "fmonths": [_mon_label(m) for m in fvb["month"]],
        "fyears": [str(m)[:4] for m in fvb["month"]],
        "amonths": [_mon_label(m) for m in actuals["month"]],
        "ayears": [str(m)[:4] for m in actuals["month"]],
        "actual": [int(v) for v in actuals["actual_bookings"]],
        "weighted": [int(v) for v in fvb["weighted"]],
        "calibratedBase": [int(v) for v in fvb["segment_calibrated"]],
        "bestCase": [int(v) for v in fvb["best_case"]],
        "budgetBase": round(budget_base, 2),
        "defaultGrowth": round(growth_default, 4),
        "winRateOverall": round(fc["win_rate_overall"], 4),
        "c": {"bg": BG, "grid": GRID, "muted": MUTED, "accent": ACCENT,
              "calib": CALIB, "plan": PLAN, "bar": BAR},
    }

    tiles = (
        '<div class="tiles">'
        f'<div class="tile"><div class="k">{_m(bridge["actual_total"])}</div>'
        f'<div class="l">Trailing bookings &middot; last {config.BUDGET_TRAILING_MONTHS} mo</div>'
        f'<div class="d unfav">{var_pct:+.0%} vs plan</div></div>'
        f'<div class="tile"><div class="k">{_m(fwd["weighted_total"])}</div>'
        f'<div class="l">Weighted forecast &middot; next {fc["horizon_months"]} mo</div>'
        f'<div class="d {"fav" if fwd["gap_weighted_total"]>=0 else "unfav"}" id="kWeightedDelta">{_signed_m(fwd["gap_weighted_total"])} vs plan</div></div>'
        f'<div class="tile"><div class="k" id="kCalib">{_m(fwd["calibrated_total"])}</div>'
        f'<div class="l">Calibrated forecast</div>'
        f'<div class="d {"fav" if fwd["gap_calibrated_total"]>=0 else "unfav"}" id="kCalibDelta">{_signed_m(fwd["gap_calibrated_total"])} vs plan</div></div>'
        f'<div class="tile"><div class="k">{fc["win_rate_overall"]*100:.0f}%</div>'
        f'<div class="l">Historical win rate</div>'
        f'<div class="d" style="color:{MUTED}" id="kCoverage">near-term coverage {near_cov:.1f}x</div></div>'
        '</div>'
    )

    simulator = (
        '<div class="card sim"><h2>What-if simulator'
        f'<span class="hint">drag to re-forecast the next {fc["horizon_months"]} months, live</span></h2>'
        '<div class="controls">'
        '<div class="ctrl"><label>Win-rate assumption <b id="winLbl">100% of historical</b>'
        '<span class="draghint">drag &harr;</span></label>'
        '<input type="range" id="winSlider" min="50" max="150" value="100" step="5"></div>'
        '<div class="ctrl"><label>Plan growth target <b id="growLbl">'
        f'{growth_default*100:.0f}%</b><span class="draghint">drag &harr;</span></label>'
        f'<input type="range" id="growSlider" min="0" max="40" value="{growth_default*100:.0f}" step="1"></div>'
        '<button class="reset" id="resetBtn">Reset</button>'
        '</div>'
        '<p class="simnote">Win-rate scales the history-calibrated forecast; plan growth resets the '
        'forward plan. The weighted forecast is fixed by the live CRM stage probabilities. '
        'Trailing actuals and the variance bridge are history and do not move.</p></div>'
    )

    legend = (
        f'<span class="lg"><i style="background:{BAR}"></i>Actual bookings</span>'
        f'<span class="lg tog" data-s="weighted"><i style="background:{ACCENT}"></i>Weighted forecast</span>'
        f'<span class="lg tog" data-s="calibrated"><i style="background:{CALIB}"></i>Calibrated forecast</span>'
        f'<span class="lg"><i style="background:{PLAN}"></i>Plan</span>'
    )

    # forecast-vs-plan baseline rows (JS re-renders on interaction)
    base_rows = []
    for _, r in fvb.iterrows():
        gap = int(r["gap_weighted"])
        gcls = "fav" if gap >= 0 else "unfav"
        cov = float(r["coverage"])
        ccls = "unfav" if cov < 2.0 else ""
        base_rows.append(
            f"<tr><td>{_mon_label(r['month'])} {str(r['month'])[:4]}</td>"
            f"<td class='num'>{_money(r['budget'])}</td>"
            f"<td class='num'>{_money(r['weighted'])}</td>"
            f"<td class='num'>{_money(r['segment_calibrated'])}</td>"
            f"<td class='num {gcls}'>{_signed_m(gap)}</td>"
            f"<td class='num {ccls}'>{cov:.2f}x</td></tr>"
        )

    body = (
        "<div class='wrap'>"
        "<h1>AI FP&amp;A Pipeline-to-Forecast Engine</h1>"
        f"<div class='sub'>As of {var['asof']} &middot; forecast window {fc['forecast_window'][0]} to "
        f"{fc['forecast_window'][1]} &middot; plan at {growth_default*100:.0f}% growth on run-rate</div>"
        "<div class='srcbadge'>Data source: Synthetic &middot; also runs live on Salesforce</div>"
        + tiles
        + simulator
        + "<div class='card'><h2>Bookings: history and forecast"
          "<span class='hint'>hover a point for its value &middot; click a series in the legend to toggle it</span></h2>"
          "<div id='chart' class='chart'></div>"
          f"<div class='legend'>{legend}</div></div>"
        + "<div class='grid2'>"
        + f"<div class='card'><h2>Variance bridge &middot; last {config.BUDGET_TRAILING_MONTHS} months</h2>"
          f"{_waterfall(bridge)}"
          "<p class='foot'>Actual minus budget, decomposed into price, volume and mix. "
          "The three effects reconcile to the total variance.</p></div>"
        + f"<div class='card'><h2>Variance by segment</h2><div class='tablewrap'>{_segment_table(pvm)}</div></div>"
        + "</div>"
        + "<div class='card'><h2>Forecast vs plan by month</h2><div class='tablewrap'>"
          "<table><thead><tr><th>Month</th><th class='num'>Plan</th><th class='num'>Weighted</th>"
          "<th class='num'>Calibrated</th><th class='num'>Gap</th><th class='num'>Coverage</th></tr></thead>"
          f"<tbody id='fvbBody'>{''.join(base_rows)}</tbody></table></div>"
          "<p class='foot'>Coverage is the full open pipeline for the month divided by plan; "
          "below 2.0x is flagged as thin. Weighted uses CRM stage probabilities; calibrated "
          "re-weights by historical segment win rates.</p></div>"
        + f"<div class='card memo'><h2>Automated variance commentary</h2>{_memo_html(memo_md)}"
          "<p class='foot'>Generated from the computed figures only (template path; set "
          "ANTHROPIC_API_KEY for the Claude-written version). Synthetic data.</p></div>"
        + "<div id='tip' class='tip'></div>"
        + "</div>"
    )

    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>FP&amp;A Pipeline-to-Forecast Dashboard</title>"
        f"<style>{CSS}</style></head><body>"
        + body
        + "<script>" + JS.replace("__DATA__", json.dumps(data)) + "</script>"
        "</body></html>"
    )

    os.makedirs(config.OUTPUTS_DIR, exist_ok=True)
    out = os.path.join(config.OUTPUTS_DIR, "dashboard.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"Dashboard -> {os.path.relpath(out, config.BASE_DIR)}")
    return out


if __name__ == "__main__":
    run()
