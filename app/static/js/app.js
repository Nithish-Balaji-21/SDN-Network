const NODE_POSITIONS = {
  s1: { x: 220, y: 55 },
  s2: { x: 420, y: 55 },
  l1: { x: 220, y: 165 },
  l2: { x: 420, y: 165 },
  h1: { x: 110, y: 285 },
  h2: { x: 250, y: 285 },
  h3: { x: 390, y: 285 },
  h4: { x: 530, y: 285 },
};

let pollingEnabled = true;
let pollTimer = null;

function utilColor(pct) {
  if (pct >= 80) return "#ef4444";
  if (pct >= 60) return "#f59e0b";
  return "#10b981";
}

function showError(msg) {
  const banner = document.getElementById("error-banner");
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

function clearError() {
  const banner = document.getElementById("error-banner");
  banner.textContent = "";
  banner.classList.add("hidden");
}

async function fetchJson(url, options = {}) {
  const resp = await fetch(url, options);
  if (!resp.ok) {
    throw new Error(`${resp.status} ${resp.statusText} (${url})`);
  }
  return resp.json();
}

function renderTopology(snapshot) {
  const svg = document.getElementById("topology-svg");
  if (!svg || !snapshot) return;

  const parts = [];
  for (const link of snapshot.links) {
    const p1 = NODE_POSITIONS[link.source];
    const p2 = NODE_POSITIONS[link.target];
    if (!p1 || !p2) continue;

    const color = utilColor(link.utilization_pct);
    const width = 2 + (link.utilization_pct / 100) * 3;
    const mx = (p1.x + p2.x) / 2;
    const my = (p1.y + p2.y) / 2;

    parts.push(
      `<line x1="${p1.x}" y1="${p1.y}" x2="${p2.x}" y2="${p2.y}" stroke="${color}" stroke-width="${width.toFixed(1)}" stroke-opacity="0.85" />`
    );
    parts.push(
      `<rect x="${mx - 22}" y="${my - 10}" width="44" height="18" rx="3" fill="#0b0f17" stroke="#1f2937" />`
    );
    parts.push(
      `<text x="${mx}" y="${my + 3}" text-anchor="middle" fill="#e5e7eb" font-size="10" font-family="monospace">${link.utilization_pct.toFixed(0)}%</text>`
    );
  }

  for (const node of snapshot.nodes) {
    const pos = NODE_POSITIONS[node.id];
    if (!pos) continue;
    const isHost = node.role === "host";
    const fill = node.role === "spine" ? "#1e3a8a" : node.role === "leaf" ? "#1f2937" : "#111827";
    const stroke = node.role === "spine" ? "#3b82f6" : "#4b5563";

    if (isHost) {
      parts.push(
        `<rect x="${pos.x - 36}" y="${pos.y - 16}" width="72" height="32" rx="4" fill="${fill}" stroke="${stroke}" stroke-width="1.5" />`
      );
    } else {
      parts.push(
        `<rect x="${pos.x - 42}" y="${pos.y - 18}" width="84" height="36" rx="6" fill="${fill}" stroke="${stroke}" stroke-width="1.5" />`
      );
    }
    parts.push(
      `<text x="${pos.x}" y="${pos.y + 4}" text-anchor="middle" fill="#e5e7eb" font-size="11" font-weight="600">${node.label}</text>`
    );
  }

  svg.innerHTML = parts.join("");
}

function drawGrid(ctx, width, height, pad, maxVal = 100) {
  ctx.clearRect(0, 0, width, height);
  ctx.strokeStyle = "#1f2937";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#9ca3af";
  ctx.font = "11px monospace";

  for (const val of [0, 25, 50, 75, 100]) {
    const y = pad.t + ((maxVal - val) / maxVal) * (height - pad.t - pad.b);
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(width - pad.r, y);
    ctx.stroke();
    ctx.fillText(`${val}%`, 6, y + 4);
  }

  // 80% congestion threshold line
  const yThresh = pad.t + ((maxVal - 80) / maxVal) * (height - pad.t - pad.b);
  ctx.save();
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = "rgba(239, 68, 68, 0.55)";
  ctx.beginPath();
  ctx.moveTo(pad.l, yThresh);
  ctx.lineTo(width - pad.r, yThresh);
  ctx.stroke();
  ctx.restore();
}

function renderHistoryChart(samples) {
  const canvas = document.getElementById("history-chart");
  if (!canvas || !samples.length) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const pad = { l: 42, r: 16, t: 16, b: 22 };
  drawGrid(ctx, w, h, pad);

  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;
  const stepX = samples.length > 1 ? plotW / (samples.length - 1) : plotW;

  ctx.strokeStyle = "#3b82f6";
  ctx.lineWidth = 2;
  ctx.beginPath();
  samples.forEach((s, i) => {
    const x = pad.l + i * stepX;
    const y = pad.t + ((100 - s.link_utilization_percent) / 100) * plotH;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function renderForecastChart(payload) {
  const canvas = document.getElementById("forecast-chart");
  if (!canvas || !payload) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const pad = { l: 44, r: 20, t: 18, b: 26 };
  drawGrid(ctx, w, h, pad);

  const actual = payload.actual_recent || [];
  const forecast = payload.forecast || [];
  const total = actual.length + forecast.length;
  if (total < 2) return;

  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;
  const xAt = (idx) => pad.l + (idx / (total - 1)) * plotW;
  const yAt = (val) => pad.t + ((100 - val) / 100) * plotH;

  // Actual series
  ctx.strokeStyle = "#3b82f6";
  ctx.lineWidth = 2;
  ctx.beginPath();
  actual.forEach((pt, i) => {
    const x = xAt(i);
    const y = yAt(pt.link_utilization_percent);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  if (!forecast.length) return;
  const offset = actual.length;

  // 90% confidence interval band
  ctx.fillStyle = "rgba(16, 185, 129, 0.16)";
  ctx.beginPath();
  forecast.forEach((pt, i) => {
    const x = xAt(offset + i);
    const y = yAt(pt.upper_bound);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  for (let i = forecast.length - 1; i >= 0; i--) {
    ctx.lineTo(xAt(offset + i), yAt(forecast[i].lower_bound));
  }
  ctx.closePath();
  ctx.fill();

  // Predicted mean line connected from last actual
  ctx.save();
  ctx.setLineDash([5, 4]);
  ctx.strokeStyle = "#10b981";
  ctx.lineWidth = 2;
  ctx.beginPath();
  if (actual.length) {
    ctx.moveTo(xAt(actual.length - 1), yAt(actual[actual.length - 1].link_utilization_percent));
  }
  forecast.forEach((pt, i) => {
    const x = xAt(offset + i);
    const y = yAt(pt.predicted_utilization);
    if (!actual.length && i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.restore();
}

function renderBenchmarks(rows) {
  const tbody = document.getElementById("benchmark-tbody");
  if (!rows || !rows.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">No benchmark artifacts found</td></tr>';
    return;
  }
  tbody.innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td class="mono">${r.model_name}</td>
        <td class="num">${r.rmse.toFixed(3)}</td>
        <td class="num">${r.mae.toFixed(3)}</td>
        <td class="num">${r.r2.toFixed(3)}</td>
        <td class="num">${r.precision.toFixed(3)}</td>
        <td class="num">${r.recall.toFixed(3)}</td>
        <td class="num">${r.f1.toFixed(3)}</td>
        <td class="num">${r.inference_p95_ms.toFixed(3)}</td>
      </tr>`
    )
    .join("");
}

function renderFlows(flows) {
  const tbody = document.getElementById("flows-tbody");
  document.getElementById("flows-count").textContent = `${flows.length} active flows`;
  if (!flows.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">No active flows</td></tr>';
    return;
  }
  tbody.innerHTML = flows
    .map(
      (f) => `
      <tr>
        <td class="mono">${f.flow_id}</td>
        <td class="mono">${f.src} &rarr; ${f.dst}</td>
        <td class="mono">${f.path.join(" &rarr; ")}</td>
        <td class="mono">${f.routing_mode}</td>
        <td class="num">${f.throughput_mbps.toFixed(2)} Mbps</td>
        <td class="num">${f.latency_ms.toFixed(2)} ms</td>
        <td class="num">${f.packet_loss_percent.toFixed(2)}%</td>
        <td class="mono">${f.reason}</td>
      </tr>`
    )
    .join("");
}

function renderPolicyActions(actions) {
  const tbody = document.getElementById("actions-tbody");
  if (!actions.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">No policy actions recorded yet</td></tr>';
    return;
  }
  tbody.innerHTML = actions
    .map(
      (a) => `
      <tr>
        <td class="mono">#${a.action_id}</td>
        <td class="mono">${new Date(a.timestamp).toLocaleTimeString()}</td>
        <td class="mono">${a.action_type}</td>
        <td><span class="status-pill ${a.severity}">${a.severity}</span></td>
        <td class="mono">${a.target_link}</td>
        <td class="mono">${a.status}</td>
        <td class="mono">${a.command}</td>
        <td>${a.reason}</td>
      </tr>`
    )
    .join("");
}

async function refreshAll() {
  try {
    clearError();
    const [metrics, topo, history, flows, actions, benchmarks] = await Promise.all([
      fetchJson("/api/v1/metrics"),
      fetchJson("/api/v1/topology"),
      fetchJson("/api/v1/metrics/history?limit=60"),
      fetchJson("/api/v1/flows"),
      fetchJson("/api/v1/policy/actions?limit=30"),
      fetchJson("/api/v1/benchmarks"),
    ]);

    document.getElementById("scenario-select").value = metrics.scenario;
    document.getElementById("routing-select").value = metrics.routing_mode;
    document.getElementById("topo-mode-badge").textContent = metrics.routing_mode;
    document.getElementById("kpi-tick").textContent = `Tick: ${metrics.tick}`;
    document.getElementById("history-count").textContent = `${history.length} samples`;

    if (metrics.active) {
      document.getElementById("kpi-util").textContent = `${metrics.active.link_utilization_percent.toFixed(1)}%`;
      document.getElementById("kpi-latency").textContent = `${metrics.active.latency_ms.toFixed(2)} ms`;
      document.getElementById("kpi-loss").textContent = `${metrics.active.packet_loss_percent.toFixed(2)}%`;
      document.getElementById("kpi-throughput").textContent = `${metrics.active.throughput_mbps.toFixed(2)} Mbps`;
    }
    if (metrics.traditional_baseline) {
      document.getElementById("kpi-util-base").textContent =
        `Traditional ECMP: ${metrics.traditional_baseline.link_utilization_percent.toFixed(1)}%`;
      document.getElementById("kpi-latency-base").textContent =
        `Traditional ECMP: ${metrics.traditional_baseline.latency_ms.toFixed(2)} ms`;
      document.getElementById("kpi-loss-base").textContent =
        `Traditional ECMP: ${metrics.traditional_baseline.packet_loss_percent.toFixed(2)}%`;
    }

    renderTopology(topo);
    renderHistoryChart(history);
    renderFlows(flows);
    renderPolicyActions(actions);
    renderBenchmarks(benchmarks);

    try {
      const pred = await fetchJson("/api/v1/predictions");
      document.getElementById("fc-model").textContent = `${pred.model_name} v${pred.model_version}`;
      document.getElementById("fc-latency").textContent = `Inference: ${pred.inference_latency_ms.toFixed(2)} ms`;
      document.getElementById("fc-prob").textContent = `${(pred.congestion_probability * 100).toFixed(0)}%`;
      const peak = pred.forecast.length
        ? Math.max(...pred.forecast.map((p) => p.predicted_utilization))
        : 0;
      document.getElementById("fc-peak").textContent = `${peak.toFixed(1)}%`;
      renderForecastChart(pred);
    } catch {
      document.getElementById("fc-model").textContent = "Model not loaded";
    }
  } catch (err) {
    showError(`Telemetry refresh failed: ${err.message}`);
  }
}

function setupUiHandlers() {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      document.getElementById(`view-${btn.dataset.view}`).classList.add("active");
    });
  });

  const applyScenario = async () => {
    const scenario = document.getElementById("scenario-select").value;
    const routing_mode = document.getElementById("routing-select").value;
    await fetchJson("/api/v1/simulation/scenario", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenario, routing_mode }),
    });
    await refreshAll();
  };

  document.getElementById("scenario-select").addEventListener("change", applyScenario);
  document.getElementById("routing-select").addEventListener("change", applyScenario);
  document.getElementById("step-btn").addEventListener("click", async () => {
    await fetchJson("/api/v1/simulation/step", { method: "POST" });
    await refreshAll();
  });

  const toggleBtn = document.getElementById("refresh-toggle");
  toggleBtn.addEventListener("click", () => {
    pollingEnabled = !pollingEnabled;
    toggleBtn.dataset.active = String(pollingEnabled);
    toggleBtn.textContent = pollingEnabled ? "Live Polling: On" : "Live Polling: Off";
  });
}

setupUiHandlers();
refreshAll();
pollTimer = window.setInterval(() => {
  if (pollingEnabled) refreshAll();
}, 2000);
