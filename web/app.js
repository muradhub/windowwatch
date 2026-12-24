const el = (id) => document.getElementById(id);
const colors = ["#81afff", "#ffbc86", "#68e0bd", "#e6a3ff", "#f8e18a"];
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const clock = (seconds, withSeconds = false) =>
  new Date(seconds * 1000).toISOString().slice(11, withSeconds ? 19 : 16);
const dateTime = (seconds) =>
  new Date(seconds * 1000).toISOString().slice(0, 16).replace("T", " ");
const errorRate = (window) => (100 * window.errors) / window.requests;
let snapshot = { windows: [], services: [] };
let latestRequest = 0;

function render() {
  const { counts, watermark, windows, services } = snapshot;
  for (const [key, value] of Object.entries(counts)) el(key).textContent = number.format(value);
  el("watermark").textContent = watermark === null ? "—" : clock(watermark, true);

  const filter = el("service");
  const selected = filter.value;
  filter.replaceChildren(new Option("All services", ""), ...services.map((name) => new Option(name, name)));
  filter.value = services.includes(selected) ? selected : "";

  const rows = windows.map((window) => {
    const row = document.createElement("tr");
    const rate = errorRate(window);
    const cells = [
      dateTime(window.start), window.service, number.format(window.requests),
      number.format(rate) + "%", number.format(window.mean_ms) + " ms",
      number.format(window.latency_max) + " ms", window.final ? "Final" : "Open",
    ];
    cells.forEach((value) => { row.insertCell().textContent = value; });
    if (!window.final) row.cells[6].className = "open";
    if (rate >= 10) row.cells[3].className = "incident";
    return row;
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = row.insertCell();
    cell.colSpan = 7;
    cell.textContent = "Load the demo stream or send events to /api/events to see windows here.";
    rows.push(row);
  }
  el("rows").replaceChildren(...rows);
  draw();
}

function draw() {
  const canvas = el("timeline");
  const legend = el("legend");
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.font = "12px Segoe UI, sans-serif";
  ctx.fillStyle = "#a8b6ca";
  legend.replaceChildren();

  const windows = snapshot.windows;
  if (!windows.length) {
    ctx.textAlign = "center";
    ctx.fillText("Waiting for telemetry", width / 2, height / 2);
    return;
  }

  const metric = el("metric").value;
  const value = (row) => metric === "error_pct" ? errorRate(row) : row[metric];
  const suffix = { mean_ms: " ms", error_pct: "%", requests: "" }[metric];
  const start = windows.at(-1).start;
  const end = windows[0].start + 60;
  const ceiling = Math.max(4, Math.ceil(Math.max(...windows.map(value)) / 4) * 4);
  const x = (ts) => 56 + ((ts - start) / (end - start)) * (width - 68);
  const y = (v) => height - 31 - (v / ceiling) * (height - 46);

  const openStart = Math.min(...windows.filter((row) => !row.final).map((row) => row.start));
  if (openStart !== Infinity) {
    ctx.fillStyle = "#202e43";
    ctx.fillRect(x(openStart), y(ceiling), x(end) - x(openStart), y(0) - y(ceiling));
  }

  ctx.fillStyle = "#a8b6ca";
  ctx.strokeStyle = "#29364b";
  for (let step = 0; step <= 4; step++) {
    const v = ceiling * step / 4;
    ctx.beginPath();
    ctx.moveTo(x(start), y(v));
    ctx.lineTo(x(end), y(v));
    ctx.stroke();
    ctx.textAlign = "right";
    ctx.fillText(number.format(v) + suffix, x(start) - 7, y(v) + 4);
  }
  const ticks = Math.max(1, Math.min(Math.round(width / 145), (end - start) / 60));
  for (let step = 0; step <= ticks; step++) {
    const ts = start + Math.round((step / ticks) * (end - start) / 60) * 60;
    ctx.textAlign = step === ticks ? "right" : "center";
    ctx.fillText(clock(ts), x(ts), height - 10);
  }

  const series = Map.groupBy(windows.toReversed(), (row) => row.service);
  for (const [name, points] of series) {
    const color = colors[snapshot.services.indexOf(name) % colors.length] || colors[0];
    const label = document.createElement("span");
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.background = color;
    label.append(swatch, name);
    legend.append(label);
    ctx.fillStyle = ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    let previous = null;
    for (const point of points) {
      const px = x(point.start + 30);
      const py = y(value(point));
      if (previous !== null && point.start - previous === 60) ctx.lineTo(px, py);
      else ctx.moveTo(px, py);
      previous = point.start;
    }
    ctx.stroke();
    for (const point of points) {
      ctx.beginPath();
      ctx.arc(x(point.start + 30), y(value(point)), 2.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }
}

async function refresh() {
  const request = ++latestRequest;
  const service = el("service").value;
  const url = service ? "/api/windows?service=" + encodeURIComponent(service) : "/api/windows";
  el("export").href = url;
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("Could not load windows.");
    const data = await response.json();
    if (request === latestRequest) {
      snapshot = data;
      render();
    }
  } catch (error) {
    if (request === latestRequest) el("status").textContent = error.message;
  }
}

el("replay").addEventListener("click", async () => {
  el("replay").disabled = true;
  try {
    const response = await fetch("/api/demo", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    el("status").textContent = `Demo replay · ${number.format(data.accepted)} accepted · ${data.late} late · ${data.duplicate} duplicates`;
    await refresh();
  } catch (error) {
    el("status").textContent = error.message;
  } finally {
    el("replay").disabled = false;
  }
});
el("service").addEventListener("change", refresh);
el("metric").addEventListener("change", draw);
new ResizeObserver(draw).observe(el("timeline"));
refresh();
setInterval(refresh, 5000);
