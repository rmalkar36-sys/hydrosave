// ================= SETTINGS =================
const DEVICE_ID = "hydrosave-01";
const LIVE_REFRESH_MS = 5000;      // live cards and active alerts
const CHARTS_REFRESH_MS = 15000;   // charts and alert history (History tab only)
const MAX_POINTS = 200;            // more points than this make charts messy
const TABS = ["live", "history", "control"];

// One entry per sensor card. min/max are PLACEHOLDER values; the real
// ones are loaded from the database by loadThresholds() below.
const SENSORS = [
  { key: "water_level_pct", label: "Water level",       unit: "%",     min: 30,  max: 100, decimals: 0 },
  { key: "ph",              label: "pH",                unit: "",      min: 5.5, max: 6.5, decimals: 2 },
  { key: "ec",              label: "EC",                unit: "mS/cm", min: 1.8, max: 2.3, decimals: 2 },
  { key: "water_temp_c",    label: "Water temperature", unit: "°C",    min: 18,  max: 26,  decimals: 1 },
  { key: "air_temp_c",      label: "Air temperature",   unit: "°C",    min: 18,  max: 32,  decimals: 1 },
  { key: "humidity_pct",    label: "Humidity",          unit: "%",     min: 50,  max: 80,  decimals: 0 },
];

const cardsEl = document.getElementById("cards");
const statusEl = document.getElementById("status");
let activeTab = "live";

function findSensor(key) {
  return SENSORS.find(function (s) { return s.key === key; });
}

// ================= LIVE TAB: SENSOR CARDS =================

// Build one card per sensor (runs once, when the page loads)
SENSORS.forEach(function (sensor) {
  const card = document.createElement("div");
  card.className = "card";
  card.id = "card-" + sensor.key;
  card.innerHTML =
    '<div class="label">' + sensor.label + '</div>' +
    '<div class="value"><span class="number">--</span> ' +
    '<span class="unit">' + sensor.unit + '</span></div>' +
    '<div class="range">Ideal: ' + sensor.min + ' to ' + sensor.max + '</div>' +
    '<div class="badge">No data</div>';
  cardsEl.appendChild(card);
});

// Put a new value into one card and colour it
function updateCard(sensor, value) {
  const card = document.getElementById("card-" + sensor.key);
  if (value === null || value === undefined) return;

  const inRange = value >= sensor.min && value <= sensor.max;
  card.querySelector(".number").textContent = Number(value).toFixed(sensor.decimals);
  card.classList.toggle("ok", inRange);
  card.classList.toggle("alert", !inRange);

  let message = "Normal";
  if (value < sensor.min) message = "Too low";
  if (value > sensor.max) message = "Too high";
  card.querySelector(".badge").textContent = message;
}

// Ask the server for the newest reading and update every card
async function refresh() {
  try {
    const response = await fetch("/api/readings/latest?device_id=" + DEVICE_ID);
    if (!response.ok) throw new Error("no readings yet");
    const data = await response.json();

    SENSORS.forEach(function (sensor) {
      updateCard(sensor, data[sensor.key]);
    });

    statusEl.textContent = "Last update: " + new Date(data.recorded_at).toLocaleTimeString();
    statusEl.className = "online";
  } catch (error) {
    statusEl.textContent = "Offline: " + error.message;
    statusEl.className = "offline";
  }
}

// Replace the typed-in ranges with the ones stored in the database
async function loadThresholds() {
  try {
    const response = await fetch("/api/thresholds?device_id=" + DEVICE_ID);
    const rows = await response.json();
    rows.forEach(function (row) {
      const sensor = findSensor(row.sensor_key);
      if (!sensor) return;
      sensor.min = row.min_value;
      sensor.max = row.max_value;
      document.querySelector("#card-" + sensor.key + " .range").textContent =
        "Ideal: " + sensor.min + " to " + sensor.max;
    });
    refresh();   // redraw the cards with the new limits
  } catch (error) {
    console.log("Threshold error:", error.message);
  }
}

// ================= ALERTS (used by both tabs) =================

// Draw a list of alerts into any container
function renderAlerts(listEl, alerts, emptyText) {
  if (alerts.length === 0) {
    listEl.innerHTML = '<p class="no-alerts">' + emptyText + '</p>';
    return;
  }
  // the text comes from our own server (sensor names and numbers only)
  listEl.innerHTML = alerts.map(function (a) {
    const open = a.resolved_at === null;
    const time = new Date(a.created_at).toLocaleString([], {
      day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"
    });
    return '<div class="alert-item ' + (open ? "open" : "resolved") + '">' +
           '<span class="alert-state">' + (open ? "ACTIVE" : "Resolved") + '</span>' +
           '<span class="alert-msg">' + a.message + '</span>' +
           '<span class="alert-time">' + time + '</span></div>';
  }).join("");
}

// Live tab: only the active alerts, plus the red dot on the tab
async function refreshActiveAlerts() {
  const list = document.getElementById("active-alerts-list");
  const dot = document.getElementById("live-dot");
  try {
    const response = await fetch("/api/alerts?device_id=" + DEVICE_ID + "&status=open&limit=50");
    const alerts = await response.json();
    renderAlerts(list, alerts, "No active alerts. All good.");
    dot.classList.toggle("hidden", alerts.length === 0);
  } catch (error) {
    list.innerHTML = '<p class="no-alerts">Could not load alerts.</p>';
  }
}

// History tab: the full list, active and resolved
async function refreshAlertHistory() {
  const list = document.getElementById("history-alerts-list");
  try {
    const response = await fetch("/api/alerts?device_id=" + DEVICE_ID + "&limit=50");
    const alerts = await response.json();
    renderAlerts(list, alerts, "No alerts yet.");
  } catch (error) {
    list.innerHTML = '<p class="no-alerts">Could not load alert history.</p>';
  }
}

// ================= HISTORY TAB: CHARTS =================

// One entry per chart. A chart can hold several lines (series).
const CHARTS = [
  { id: "water_level", title: "Water level (%)",  series: [{ key: "water_level_pct", label: "Water level" }] },
  { id: "ph",          title: "pH",               series: [{ key: "ph", label: "pH" }] },
  { id: "ec",          title: "EC (mS/cm)",       series: [{ key: "ec", label: "EC" }] },
  { id: "temps",       title: "Temperature (°C)", series: [
      { key: "water_temp_c", label: "Water" },
      { key: "air_temp_c",   label: "Air" } ] },
  { id: "humidity",    title: "Humidity (%)",     series: [{ key: "humidity_pct", label: "Humidity" }] },
];

const LINE_COLOURS = ["#2e8b57", "#2980b9"];
let selectedMinutes = 60;
const chartObjects = {};
const chartsEl = document.getElementById("charts");

// Build the empty charts once, when the page loads
CHARTS.forEach(function (cfg) {
  const box = document.createElement("div");
  box.className = "chart-box";
  box.innerHTML = "<h3>" + cfg.title + "</h3>" +
    "<div class='canvas-wrap'><canvas id='chart-" + cfg.id + "'></canvas></div>";
  chartsEl.appendChild(box);

  const datasets = cfg.series.map(function (s, i) {
    return { label: s.label, data: [], borderColor: LINE_COLOURS[i],
             backgroundColor: LINE_COLOURS[i], borderWidth: 2,
             pointRadius: 0, tension: 0.3 };
  });

  // Single-sensor charts also get dashed lines for the ideal min and max
  let sensor = null;
  if (cfg.series.length === 1) {
    sensor = findSensor(cfg.series[0].key);
    ["Ideal min", "Ideal max"].forEach(function (name) {
      datasets.push({ label: name, data: [], borderColor: "#c0392b",
                      borderDash: [6, 4], borderWidth: 1, pointRadius: 0 });
    });
  }

  const chart = new Chart(document.getElementById("chart-" + cfg.id), {
    type: "line",
    data: { labels: [], datasets: datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: { legend: { display: cfg.series.length > 1 } },
      scales: { x: { ticks: { maxTicksLimit: 6 } } }
    }
  });

  chartObjects[cfg.id] = { chart: chart, sensor: sensor };
});

function downsample(rows) {
  if (rows.length <= MAX_POINTS) return rows;
  const step = Math.ceil(rows.length / MAX_POINTS);
  return rows.filter(function (row, index) { return index % step === 0; });
}

function formatLabel(isoText) {
  const d = new Date(isoText);
  if (selectedMinutes > 360) {
    return d.toLocaleString([], { day: "2-digit", month: "short",
                                  hour: "2-digit", minute: "2-digit" });
  }
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// Fetch the history and push it into every chart
async function refreshCharts() {
  try {
    const url = "/api/readings/history?device_id=" + DEVICE_ID +
                "&minutes=" + selectedMinutes + "&limit=5000";
    const response = await fetch(url);
    if (!response.ok) throw new Error("history request failed");
    const rows = downsample(await response.json());
    const labels = rows.map(function (r) { return formatLabel(r.recorded_at); });

    CHARTS.forEach(function (cfg) {
      const item = chartObjects[cfg.id];
      item.chart.data.labels = labels;
      cfg.series.forEach(function (s, i) {
        item.chart.data.datasets[i].data = rows.map(function (r) { return r[s.key]; });
      });
      if (item.sensor) {
        item.chart.data.datasets[1].data = labels.map(function () { return item.sensor.min; });
        item.chart.data.datasets[2].data = labels.map(function () { return item.sensor.max; });
      }
      item.chart.update();
    });
  } catch (error) {
    console.log("Chart error:", error.message);
  }
}

// Range buttons (15 min, 1 hour, ...)
document.querySelectorAll("#range-buttons button").forEach(function (button) {
  button.addEventListener("click", function () {
    selectedMinutes = Number(button.dataset.minutes);
    document.querySelectorAll("#range-buttons button").forEach(function (b) {
      b.classList.remove("active");
    });
    button.classList.add("active");
    refreshCharts();
  });
});

// ================= TABS =================

function showTab(name) {
  activeTab = name;

  document.querySelectorAll(".tab-panel").forEach(function (panel) {
    panel.classList.toggle("active", panel.id === "tab-" + name);
  });
  document.querySelectorAll("#tabs .tab").forEach(function (button) {
    button.classList.toggle("active", button.dataset.tab === name);
  });

  // remember the tab in the address, so a page reload stays on it
  window.history.replaceState(null, "", "#" + name);

  if (name === "live") {
    refresh();
    refreshActiveAlerts();
  }
  if (name === "history") {
    // charts built while hidden need a resize once they are visible
    Object.values(chartObjects).forEach(function (item) { item.chart.resize(); });
    refreshCharts();
    refreshAlertHistory();
  }
      if (name === "history") {
      // charts built while hidden need a resize once they are visible
      Object.values(chartObjects).forEach(function (item) { item.chart.resize(); });
      refreshCharts();
      refreshAlertHistory();
    }
    if (name === "control") {
      refreshControl();
    }
  }


document.querySelectorAll("#tabs .tab").forEach(function (button) {
  button.addEventListener("click", function () { showTab(button.dataset.tab); });
});
// ================= CONTROL TAB: WATER PUMP =================

const waterStateEl = document.getElementById("water-state");
const waterHelpEl = document.getElementById("water-help");
const waterManualEl = document.getElementById("water-manual");
const controlMsgEl = document.getElementById("control-msg");
const pumpLogEl = document.getElementById("pump-log");

function showControlMessage(text, isError) {
  controlMsgEl.textContent = text;
  controlMsgEl.className = "control-msg" + (isError ? " error" : "");
}

// Send one command to the server, then redraw the tab
async function sendControl(url, body) {
  try {
    const payload = Object.assign({ device_id: DEVICE_ID }, body);
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) {
      showControlMessage(result.error || "Request failed", true);
    } else {
      showControlMessage("Saved. The pump follows at the next sensor update.", false);
    }
  } catch (error) {
    showControlMessage("Could not reach the server.", true);
  }
  refreshControl();
}

// Read the pump state and the log from the server and draw them
async function refreshControl() {
  try {
    const response = await fetch("/api/pumps?device_id=" + DEVICE_ID);
    const data = await response.json();

    const water = data.pumps.find(function (p) { return p.pump_key === "water"; });
    if (water) {
      waterStateEl.textContent = water.is_on ? "ON" : "OFF";
      waterStateEl.className = "pump-state " + (water.is_on ? "on" : "off");

      document.querySelectorAll("#water-mode button").forEach(function (b) {
        b.classList.toggle("active", b.dataset.mode === water.mode);
      });

      const manual = water.mode === "manual";
      waterManualEl.classList.toggle("hidden", !manual);
      waterHelpEl.textContent = manual
        ? "Manual mode: you decide when the pump runs. It still stops by itself when the tank is full (98%)."
        : "Auto mode: the pump turns ON below the minimum water level and OFF at 90%.";
    }

    if (data.log.length === 0) {
      pumpLogEl.innerHTML = '<p class="no-alerts">No pump activity yet.</p>';
    } else {
      pumpLogEl.innerHTML = data.log.map(function (entry) {
        const time = new Date(entry.created_at).toLocaleString([], {
          day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"
        });
        const label = entry.action === "mode" ? "MODE" : entry.action.toUpperCase();
        return '<div class="alert-item log-' + entry.action + '">' +
               '<span class="alert-state">' + label + '</span>' +
               '<span class="alert-msg">' + entry.reason + '</span>' +
               '<span class="alert-time">' + time + '</span></div>';
      }).join("");
    }
  } catch (error) {
    pumpLogEl.innerHTML = '<p class="no-alerts">Could not load pump data.</p>';
  }
}

document.querySelectorAll("#water-mode button").forEach(function (button) {
  button.addEventListener("click", function () {
    sendControl("/api/pumps/water/mode", { mode: button.dataset.mode });
  });
});
document.getElementById("water-on").addEventListener("click", function () {
  sendControl("/api/pumps/water/set", { on: true });
});
document.getElementById("water-off").addEventListener("click", function () {
  sendControl("/api/pumps/water/set", { on: false });
});

// keep the Control tab fresh while it is open
setInterval(function () {
  if (activeTab === "control") refreshControl();
}, 3000);
// ================= START =================

setInterval(refresh, LIVE_REFRESH_MS);
setInterval(refreshActiveAlerts, LIVE_REFRESH_MS);
setInterval(function () {
  if (activeTab === "history") {      // History only loads while it is open
    refreshCharts();
    refreshAlertHistory();
  }
}, CHARTS_REFRESH_MS);

loadThresholds();
refreshActiveAlerts();

const startTab = window.location.hash.replace("#", "");
showTab(TABS.includes(startTab) ? startTab : "live");