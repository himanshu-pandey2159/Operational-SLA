"""Builds an interactive HTML5/SVG Operational SLA & Anomaly Monitor dashboard."""

from __future__ import annotations

from pathlib import Path

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>SwiftCart — Operational SLA, Bottleneck & Anomaly Monitor</title>
<style>
  :root {
    --bg: #090e1a; --panel: #11182c; --panel-2: #17213b; --border: #25335c;
    --text: #e7ecf8; --muted: #9aa8ce; --accent: #6366f1; --cyan: #22d3ee;
    --green: #10b981; --amber: #f59e0b; --red: #ef4444;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif; background: var(--bg); color: var(--text); line-height: 1.45; }
  .wrap { max-width: 1420px; margin: 0 auto; padding: 20px 24px 48px; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 18px; }
  h1 { margin: 0; font-size: 1.45rem; }
  .sub { margin: 4px 0 0; color: var(--muted); font-size: 0.86rem; }
  .slicers { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; background: var(--panel); border: 1px solid var(--border); padding: 12px 16px; border-radius: 12px; margin-bottom: 18px; }
  .slicer { display: flex; flex-direction: column; gap: 4px; min-width: 180px; }
  .slicer label { font-size: 0.72rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 600; }
  select, button { background: var(--panel-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; font-size: 0.85rem; cursor: pointer; }
  button.reset { margin-top: 16px; background: rgba(99,102,241,0.2); border-color: rgba(99,102,241,0.5); font-weight: 600; }
  .kpis { display: grid; grid-template-columns: repeat(5, minmax(175px, 1fr)); gap: 14px; margin-bottom: 18px; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-bottom: 18px; }
  @media (max-width: 1020px) { .kpis, .grid-2 { grid-template-columns: 1fr; } }
  .card, .panel { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 15px 16px; }
  .panel { margin-bottom: 18px; }
  .grid-2 .panel { margin-bottom: 0; }
  .k-lbl { font-size: 0.73rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
  .k-val { font-size: 1.55rem; font-weight: 700; margin: 5px 0 3px; }
  .k-sub { font-size: 0.78rem; color: var(--muted); }
  h3 { margin: 0 0 12px; font-size: 0.98rem; }
  table { width: 100%; border-collapse: collapse; font-size: 0.81rem; }
  th, td { text-align: left; padding: 7px 9px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-size: 0.73rem; text-transform: uppercase; letter-spacing: 0.04em; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.71rem; font-weight: 700; }
  .p-red { background: rgba(239,68,68,0.18); color: #fca5a5; }
  .p-amber { background: rgba(245,158,11,0.18); color: #fcd34d; }
  .p-green { background: rgba(16,185,129,0.18); color: #6ee7b7; }
  .p-cyan { background: rgba(34,211,238,0.18); color: #67e8f9; }
  svg { width: 100%; height: auto; display: block; }
  .legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 0.77rem; color: var(--muted); margin-top: 8px; }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 5px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>SwiftCart — Operational SLA, Bottleneck &amp; Anomaly Monitor</h1>
      <p class="sub">Star-Schema Warehouse (118,586 Clean Orders from 494,397 Raw Messy Events &bull; 60 Days)</p>
    </div>
    <span class="pill p-cyan">Zero-SciPy SQL + Robust MAD Engine</span>
  </header>

  <div class="slicers">
    <div class="slicer">
      <label for="fRegion">Region Filter (SLA &amp; Timeline)</label>
      <select id="fRegion"><option value="ALL">All Regions</option></select>
    </div>
    <div class="slicer">
      <label for="fCat">Category Filter (SLA Table)</label>
      <select id="fCat"><option value="ALL">All Categories</option></select>
    </div>
    <button class="reset" id="resetBtn">Reset Filters</button>
  </div>

  <div class="kpis" id="kpiRow"></div>

  <div class="panel">
    <h3>SLA Tail Performance: Mean vs p50 vs p90 vs p99 (Why Averages Hide Breaches)</h3>
    <div id="slaTableWrap" style="overflow-x:auto;"></div>
  </div>

  <div class="grid-2">
    <div class="panel">
      <h3>Daily Regional p90 Turnaround &amp; Robust MAD Anomaly Spikes</h3>
      <div id="anomChartWrap"></div>
      <div class="legend" id="anomLegend"></div>
    </div>
    <div class="panel">
      <h3>Hourly Packing Congestion Profile (p90 Packing Time: 00:00–23:00)</h3>
      <div id="hourlyChartWrap"></div>
      <div class="legend">
        <span><span class="dot" style="background:#ef4444"></span>Congested Hubs (HUB_NAE_02 &amp; HUB_EU_01)</span>
        <span><span class="dot" style="background:#10b981"></span>Other 4 Hubs</span>
      </div>
    </div>
  </div>

  <div class="grid-2">
    <div class="panel">
      <h3>Stage Bottleneck Decomposition (Hub &times; Peak-Hour Bucket)</h3>
      <div id="stageTableWrap" style="overflow-x:auto;"></div>
    </div>
    <div class="panel">
      <h3>Anomaly Root-Cause Traces &amp; Data Quality Audit</h3>
      <div id="rcaWrap"></div>
      <h3 style="margin-top:16px;">ETL Data Cleaning Audit</h3>
      <div id="dqWrap"></div>
    </div>
  </div>
</div>

<script>
const OPS = __OPS_JSON__;
const fmtInt = (n) => Number(n).toLocaleString("en-US");
const fmtUsd = (n) => "$" + Number(n).toLocaleString("en-US", { maximumFractionDigits: 0 });

const regions = [...new Set(OPS.sla_by_category_region.map(r => r.region_name))].sort();
const cats = [...new Set(OPS.sla_by_category_region.map(r => r.category_name))].sort();
const rSel = document.getElementById("fRegion");
const cSel = document.getElementById("fCat");
regions.forEach(r => { const o = document.createElement("option"); o.value = r; o.textContent = r; rSel.appendChild(o); });
cats.forEach(c => { const o = document.createElement("option"); o.value = c; cSel.appendChild(o); });

function render() {
  const reg = rSel.value;
  const cat = cSel.value;

  const filteredRows = OPS.sla_by_category_region.filter(r =>
    (reg === "ALL" || r.region_name === reg) && (cat === "ALL" || r.category_name === cat)
  );
  const totOrders = filteredRows.reduce((s, r) => s + r.orders, 0);
  const totPen = filteredRows.reduce((s, r) => s + r.total_penalty_usd, 0);
  const wBreach = totOrders ? filteredRows.reduce((s, r) => s + r.orders * r.breach_rate_pct, 0) / totOrders : 0;
  const worstP99 = filteredRows.length ? Math.max(...filteredRows.map(r => r.p99_min)) : 0;
  const anomDays = OPS.daily_regional_anomalies.filter(r => r.is_anomaly && (reg === "ALL" || r.region_name === reg)).length;

  document.getElementById("kpiRow").innerHTML = `
    <div class="card"><div class="k-lbl">Clean Orders (Filtered)</div><div class="k-val">${fmtInt(totOrders)}</div><div class="k-sub">From 494,397 raw messy events</div></div>
    <div class="card"><div class="k-lbl">SLA Breach Rate</div><div class="k-val"><span class="pill ${wBreach > 10 ? 'p-red' : 'p-amber'}">${wBreach.toFixed(2)}%</span></div><div class="k-sub">Weighted across filtered slices</div></div>
    <div class="card"><div class="k-lbl">60-Day SLA Penalties</div><div class="k-val">${fmtUsd(totPen)}</div><div class="k-sub">${fmtUsd(totPen * (365/60))} annualized run-rate</div></div>
    <div class="card"><div class="k-lbl">Worst Slice p99</div><div class="k-val">${worstP99.toFixed(1)} min</div><div class="k-sub">Weekend Electronics &amp; Peak Hubs</div></div>
    <div class="card"><div class="k-lbl">MAD Anomaly Days</div><div class="k-val"><span class="pill p-red">${anomDays}</span></div><div class="k-sub">Robust Z &ge; 3.5 on daily p90</div></div>
  `;

  document.getElementById("slaTableWrap").innerHTML = `
    <table>
      <thead><tr><th>Category</th><th>Region</th><th class="num">Orders</th><th class="num">SLA</th><th class="num">Mean</th><th class="num">p50</th><th class="num">p90</th><th class="num">p99</th><th class="num">Breach %</th><th class="num">Penalty</th></tr></thead>
      <tbody>${filteredRows.map(r => `
        <tr>
          <td><strong>${r.category_name}</strong></td><td>${r.region_name}</td>
          <td class="num">${fmtInt(r.orders)}</td><td class="num">${r.sla_threshold_min}m</td>
          <td class="num">${r.mean_min}m</td><td class="num">${r.p50_min}m</td>
          <td class="num"><span class="pill ${r.p90_min > r.sla_threshold_min ? 'p-red' : 'p-green'}">${r.p90_min}m</span></td>
          <td class="num"><span class="pill ${r.p99_min > r.sla_threshold_min ? 'p-amber' : 'p-green'}">${r.p99_min}m</span></td>
          <td class="num">${r.breach_rate_pct.toFixed(2)}%</td>
          <td class="num"><strong>${fmtUsd(r.total_penalty_usd)}</strong></td>
        </tr>`).join("")}
      </tbody>
    </table>
  `;

  // Daily Regional p90 Chart
  const regColors = { NA_East: "#22d3ee", NA_West: "#ef4444", EU_Central: "#f59e0b", APAC_South: "#10b981" };
  const activeRegs = reg === "ALL" ? regions : [reg];
  const dates = [...new Set(OPS.daily_regional_anomalies.map(r => r.full_date))].sort();
  const W = 590, H = 240, pL = 46, pR = 16, pT = 16, pB = 32;
  const pw = W - pL - pR, ph = H - pT - pB;
  const maxP90 = Math.ceil(Math.max(...OPS.daily_regional_anomalies.map(r => r.p90_min)) / 50) * 50;
  const minP90 = 150;
  const xD = (i) => pL + (i / (dates.length - 1)) * pw;
  const yD = (v) => pT + ((maxP90 - Math.max(minP90, v)) / (maxP90 - minP90)) * ph;

  let aSvg = `<svg viewBox="0 0 ${W} ${H}">`;
  [150, 200, 250, 300, 350].filter(v => v <= maxP90).forEach(t => {
    const yy = yD(t);
    aSvg += `<line x1="${pL}" y1="${yy}" x2="${W-pR}" y2="${yy}" stroke="#25335c" stroke-dasharray="3,3"/>`;
    aSvg += `<text x="${pL-6}" y="${yy+4}" fill="#9aa8ce" font-size="10" text-anchor="end">${t}m</text>`;
  });
  activeRegs.forEach(rg => {
    const sub = OPS.daily_regional_anomalies.filter(r => r.region_name === rg).sort((a,b) => a.full_date.localeCompare(b.full_date));
    const pts = sub.map((r, i) => `${xD(i).toFixed(1)},${yD(r.p90_min).toFixed(1)}`).join(" ");
    aSvg += `<polyline fill="none" stroke="${regColors[rg]}" stroke-width="2.1" points="${pts}"/>`;
    sub.forEach((r, i) => {
      if (r.is_anomaly) {
        aSvg += `<circle cx="${xD(i)}" cy="${yD(r.p90_min)}" r="4.8" fill="#ef4444" stroke="#fff" stroke-width="1.2"><title>ANOMALY ${r.region_name} ${r.full_date}: p90=${r.p90_min}m, Breach=${r.breach_rate_pct}%, RobustZ=${r.robust_z_p90}</title></circle>`;
      }
    });
  });
  dates.forEach((dt, i) => { if (i % 10 === 0) aSvg += `<text x="${xD(i)}" y="${H-10}" fill="#9aa8ce" font-size="10" text-anchor="middle">${dt.slice(5)}</text>`; });
  aSvg += `</svg>`;
  document.getElementById("anomChartWrap").innerHTML = aSvg;
  document.getElementById("anomLegend").innerHTML = activeRegs.map(rg => `<span><span class="dot" style="background:${regColors[rg]}"></span>${rg}</span>`).join("") + `<span><span class="dot" style="background:#ef4444;border:1px solid #fff"></span>MAD Anomaly Spike</span>`;
}

function renderStatic() {
  // Hourly Congestion Profile SVG
  const hp = OPS.hourly_profile;
  const W = 590, H = 240, pL = 46, pR = 16, pT = 16, pB = 32;
  const pw = W - pL - pR, ph = H - pT - pB;
  const maxH = Math.ceil(Math.max(...hp.map(r => r.congested_hubs_p90_pack_min)) / 20) * 20;
  const xH = (i) => pL + (i / (hp.length - 1)) * pw;
  const yH = (v) => pT + ((maxH - v) / maxH) * ph;
  let hSvg = `<svg viewBox="0 0 ${W} ${H}">`;
  // Highlight Peak 17-20h band
  hSvg += `<rect x="${xH(17)}" y="${pT}" width="${xH(20) - xH(17)}" height="${ph}" fill="rgba(239,68,68,0.12)"/>`;
  [0, 40, 80, 120, 160].filter(v => v <= maxH).forEach(t => {
    const yy = yH(t);
    hSvg += `<line x1="${pL}" y1="${yy}" x2="${W-pR}" y2="${yy}" stroke="#25335c" stroke-dasharray="3,3"/>`;
    hSvg += `<text x="${pL-6}" y="${yy+4}" fill="#9aa8ce" font-size="10" text-anchor="end">${t}m</text>`;
  });
  const cPts = hp.map((r,i) => `${xH(i).toFixed(1)},${yH(r.congested_hubs_p90_pack_min).toFixed(1)}`).join(" ");
  const oPts = hp.map((r,i) => `${xH(i).toFixed(1)},${yH(r.other_hubs_p90_pack_min).toFixed(1)}`).join(" ");
  hSvg += `<polyline fill="none" stroke="#ef4444" stroke-width="2.5" points="${cPts}"/>`;
  hSvg += `<polyline fill="none" stroke="#10b981" stroke-width="2.3" points="${oPts}"/>`;
  hp.forEach((r,i) => { if (i % 3 === 0) hSvg += `<text x="${xH(i)}" y="${H-10}" fill="#9aa8ce" font-size="10" text-anchor="middle">${r.hour_key}h</text>`; });
  hSvg += `</svg>`;
  document.getElementById("hourlyChartWrap").innerHTML = hSvg;

  // Stage Bottlenecks Table
  document.getElementById("stageTableWrap").innerHTML = `
    <table>
      <thead><tr><th>Hub</th><th>Peak Bucket</th><th class="num">Orders</th><th class="num">Pack p90</th><th class="num">Disp p90</th><th class="num">Breach %</th><th class="num">Penalty</th></tr></thead>
      <tbody>${OPS.stage_bottlenecks.slice(0, 8).map(r => `
        <tr>
          <td><strong>${r.hub_id}</strong> (${r.region_name})</td>
          <td><span class="pill ${r.peak_bucket.startsWith('Peak') ? 'p-red' : 'p-cyan'}">${r.peak_bucket}</span></td>
          <td class="num">${fmtInt(r.orders)}</td>
          <td class="num"><strong>${r.p90_pack_min}m</strong></td>
          <td class="num">${r.p90_dispatch_min}m</td>
          <td class="num">${r.breach_rate_pct.toFixed(2)}%</td>
          <td class="num"><strong>${fmtUsd(r.total_penalty_usd)}</strong></td>
        </tr>`).join("")}
      </tbody>
    </table>
  `;

  // RCA & DQ Audit
  const naw = OPS.anomaly_root_causes.find(a => a.region === "NA_West");
  const topC = naw ? naw.top_culprits.slice(0, 3).map(c =>
    `<li><strong>${c.hub_id} &times; ${c.carrier_id}</strong>: Dispatch jumped <strong>+${c.dispatch_delta_min} min</strong> (${c.avg_dispatch_min_base}m &rarr; ${c.avg_dispatch_min_anom}m), breach +${c.breach_delta_pp} pp (${fmtUsd(c.penalty_usd_anom)})</li>`
  ).join("") : "";
  const ew = OPS.electronics_weekend_qa_check;
  document.getElementById("rcaWrap").innerHTML = `
    <div style="font-size:0.83rem;">
      <p style="margin:0 0 8px;"><strong>1. NA_West Oct 19–23 Dispatch Anomaly (${naw ? fmtUsd(naw.total_anomaly_penalty_usd) : ''}):</strong></p>
      <ul style="margin:0 0 10px 18px;padding:0;">${topC}</ul>
      <p style="margin:0;"><strong>2. Weekend Electronics QA Hold:</strong> Weekday p99 = ${ew.weekday_p99_min}m (${ew.weekday_breach_pct}% breach) &rarr; Weekend p99 = <strong>${ew.weekend_p99_min}m</strong> (<strong>${ew.weekend_breach_pct}%</strong> breach).</p>
    </div>
  `;

  document.getElementById("dqWrap").innerHTML = `
    <table>
      <tbody>${OPS.dq_audit.map(d => `<tr><td>${d.metric}</td><td class="num"><strong>${fmtInt(d.count)}</strong></td></tr>`).join("")}</tbody>
    </table>
  `;
}

rSel.addEventListener("change", render);
cSel.addEventListener("change", render);
document.getElementById("resetBtn").addEventListener("click", () => { rSel.value = "ALL"; cSel.value = "ALL"; render(); });
render();
renderStatic();
</script>
</body>
</html>
"""


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    summary_json = (root / "outputs" / "ops_monitor_summary.json").read_text(encoding="utf-8")
    out_path = root / "outputs" / "dashboard" / "ops_sla_monitor.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(HTML_TEMPLATE.replace("__OPS_JSON__", summary_json), encoding="utf-8")
    print(f"Operations SLA Monitor dashboard generated at {out_path}")


if __name__ == "__main__":
    main()
