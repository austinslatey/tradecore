const fmtPct = (x) => (x === null || x === undefined || Number.isNaN(x) ? "—" : `${(x * 100).toFixed(2)}%`);
const fmtNum = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x) ? "—" : Number(x).toFixed(d));

function drawLine(canvas, series, colors) {
  const ctx = canvas.getContext("2d");
  const cssW = canvas.clientWidth || 600;
  const cssH = canvas.clientHeight || 240;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.floor(cssW * dpr));
  canvas.height = Math.max(1, Math.floor(cssH * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);
  const usable = series.filter((s) => s.values && s.values.length);
  if (!usable.length) {
    ctx.fillStyle = "#93a4b7";
    ctx.font = "14px sans-serif";
    ctx.fillText("No equity curve for this run", 16, 28);
    return;
  }
  const all = usable.flatMap((s) => s.values);
  const min = Math.min(...all);
  const max = Math.max(...all);
  const pad = 16;
  const span = max - min || 1;
  usable.forEach((s, idx) => {
    ctx.beginPath();
    ctx.strokeStyle = colors[idx] || "#3dd6c6";
    ctx.lineWidth = 2;
    s.values.forEach((v, i) => {
      const x = pad + (i / Math.max(s.values.length - 1, 1)) * (cssW - pad * 2);
      const y = cssH - pad - ((v - min) / span) * (cssH - pad * 2);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  });
}

function table(rows, cols) {
  if (!rows.length) return "<p class='sub'>No rows</p>";
  const head = cols.map((c) => `<th>${c.label}</th>`).join("");
  const body = rows.map((r) => `<tr>${cols.map((c) => `<td>${c.fmt ? c.fmt(r[c.key], r) : (r[c.key] ?? "")}</td>`).join("")}</tr>`).join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

async function loadRuns() {
  const res = await fetch("/api/runs");
  const data = await res.json();
  const sel = document.getElementById("run-select");
  sel.innerHTML = (data.runs || []).map((n) => `<option value="${n}">${n}</option>`).join("");
  if ([...sel.options].some((o) => o.value === "latest")) sel.value = "latest";
}

async function loadRun() {
  const name = document.getElementById("run-select").value || "latest";
  const res = await fetch(`/api/run?name=${encodeURIComponent(name)}`);
  if (!res.ok) {
    document.getElementById("metrics").innerHTML = "<div class='metric'><div class='label'>Status</div><div class='value'>No run yet</div></div>";
    return;
  }
  const data = await res.json();
  const stress = data.stress || {};
  const m = (data.metrics && data.metrics.cagr !== undefined) ? data.metrics : (stress.baseline || data.metrics || {});
  const cards = [
    ["CAGR", fmtPct(m.cagr)],
    ["Sharpe", fmtNum(m.sharpe)],
    ["Max DD", fmtPct(m.max_drawdown)],
    ["Win rate", fmtPct(m.win_rate)],
    ["SPY CAGR", fmtPct(m.benchmark_cagr)],
    ["Excess CAGR", fmtPct(m.excess_cagr)],
    ["Trades", m.n_trades ?? "—"],
    ["Slippage drag", m.slippage_drag === undefined ? "—" : fmtNum(m.slippage_drag, 0)],
  ];
  if (m.kind === "paper" || (m.equity !== undefined && m.cagr === undefined)) {
    cards.splice(0, cards.length,
      ["Equity", fmtNum(m.equity, 0)],
      ["Cash", fmtNum(m.cash, 0)],
      ["Kind", "paper"],
    );
  }
  if (stress.walk_forward && stress.walk_forward.metrics) {
    const wf = stress.walk_forward.metrics;
    cards.push(["OOS CAGR", fmtPct(wf.cagr)], ["OOS Sharpe", fmtNum(wf.sharpe)], ["OOS Max DD", fmtPct(wf.max_drawdown)]);
  }
  document.getElementById("metrics").innerHTML = cards.map(([l, v]) => `<div class="metric"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");

  const eq = data.equity || [];
  drawLine(
    document.getElementById("equity-chart"),
    [
      { values: eq.map((p) => p.equity) },
      { values: eq.map((p) => p.benchmark).filter((v) => v !== null) },
    ],
    ["#3dd6c6", "#93a4b7"]
  );
  drawLine(
    document.getElementById("dd-chart"),
    [{ values: eq.map((p) => p.drawdown || 0) }],
    ["#ef6b6b"]
  );

  const regimes = data.regimes || [];
  const lastReg = regimes.length ? regimes[regimes.length - 1] : (data.extras && data.extras.regime);
  if (lastReg) {
    const state = lastReg.state || "unknown";
    document.getElementById("regime").innerHTML = `
      <div class="pill ${state}">${state}</div>
      <p>Exposure scale: ${fmtNum(lastReg.exposure_scale)}</p>
      <p>SPY realized vol: ${fmtPct(lastReg.realized_vol)}</p>
      <p>SPY close: ${fmtNum(lastReg.spy_close)}</p>`;
  } else {
    document.getElementById("regime").innerHTML = "<p class='sub'>No regime snapshot</p>";
  }

  const positions = data.positions || [];
  document.getElementById("positions").innerHTML = positions.length
    ? table(positions, [
        { key: "symbol", label: "Symbol" },
        { key: "qty", label: "Qty", fmt: (v) => fmtNum(v, 3) },
      ])
    : "<p class='sub'>No open positions. A finished backtest flattens the book on the last bar.</p>";

  const signals = (data.signals || []).slice(-40).reverse();
  document.getElementById("signals").innerHTML = table(signals, [
    { key: "timestamp", label: "Time" },
    { key: "symbol", label: "Symbol" },
    { key: "module", label: "Module" },
    { key: "score", label: "Score", fmt: (v) => fmtNum(v, 3) },
    { key: "direction", label: "Dir" },
  ]);

  const trades = (data.trades || []).slice(-80).reverse();
  document.getElementById("trades").innerHTML = table(trades, [
    { key: "symbol", label: "Symbol" },
    { key: "entry_time", label: "Entry" },
    { key: "exit_time", label: "Exit" },
    { key: "pnl", label: "PnL", fmt: (v) => fmtNum(v, 2) },
    { key: "return_pct", label: "Return", fmt: (v) => fmtPct(v) },
    { key: "exit_reason", label: "Exit" },
  ]);

  const tel = data.telemetry || {};
  document.getElementById("telemetry").innerHTML = `
    <p>Fills: ${tel.n_fills ?? 0} · Avg slippage: ${fmtNum(tel.avg_slippage_bps)} bps · Fees: ${fmtNum(tel.total_commission)}</p>
    <p>Avg latency: ${fmtNum(tel.avg_latency_ms)} ms</p>`;
}

document.getElementById("refresh").addEventListener("click", loadRun);
document.getElementById("run-select").addEventListener("change", loadRun);
loadRuns().then(loadRun);
