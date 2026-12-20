// ================= SETTINGS =================
const DEVICE_ID = "hydrosave-01";
const LIVE_REFRESH_MS = 5000;      // live cards, alerts, messages
const CHARTS_REFRESH_MS = 15000;   // charts, daily averages (History tab only)
const MAX_POINTS = 200;            // more points than this make charts messy
const TABS = ["live", "history", "control", "profile"];
const DEMO_ALERT = { title: "Demo alert", message: "Water level too low: 24 (limit 30)" };

// One entry per sensor card. min/max are PLACEHOLDER values; the real
// ones are loaded from the database by loadThresholds() below.
const SENSORS = [
  { key: "water_level_pct", label: "Water level",       title: "Water Level",  unit: "%",     min: 30,  max: 100, decimals: 0,
    icon: '<path d="M12 3C12 3 6 10 6 14a6 6 0 0 0 12 0c0-4-6-11-6-11z"/>' },
  { key: "ph",              label: "pH",                title: "pH",           unit: "",      min: 5.5, max: 6.5, decimals: 1,
    icon: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/><path d="M8 14h8"/>' },
  { key: "ec",              label: "EC",                title: "EC",           unit: "mS/cm", min: 1.8, max: 2.3, decimals: 1,
    icon: '<path d="M13 3L5 14h6l-1 7 8-11h-6z"/>' },
  { key: "water_temp_c",    label: "Water temperature", title: "Water Temp",   unit: "°C",    min: 18,  max: 26,  decimals: 0,
    icon: '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>' },
  { key: "air_temp_c",      label: "Air temperature",   title: "Air Temp",     unit: "°C",    min: 18,  max: 32,  decimals: 0,
    icon: '<path d="M3 8h10a3 3 0 1 0-3-3"/><path d="M3 12h15a3 3 0 1 1-3 3"/><path d="M3 16h7"/>' },
  { key: "humidity_pct",    label: "Humidity",          title: "Humidity",     unit: "%",     min: 50,  max: 80,  decimals: 0,
    icon: '<path d="M8 4s-4 5-4 8a4 4 0 0 0 8 0c0-3-4-8-4-8z"/><path d="M16 10s-3 4-3 6.5a3 3 0 0 0 6 0c0-2.5-3-6.5-3-6.5z"/>' },
];

const CHECK_ICON = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#28512D"/><path d="M7.5 12.5l3 3 6-6.5" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const WARN_ICON = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#B3382C"/><path d="M12 7v6.5M12 16.6v.4" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/></svg>';

const cardsEl = document.getElementById("cards");
const statusEl = document.getElementById("status");
let activeTab = "live";

function findSensor(key) {
  return SENSORS.find(function (s) { return s.key === key; });
}

// Makes any text safe to put inside HTML
function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

// ================= LIVE TAB =================

function idealText(sensor) {
  const unit = sensor.unit ? (sensor.unit.length <= 2 ? sensor.unit : " " + sensor.unit) : "";
  return "Ideal: " + sensor.min + " – " + sensor.max + unit;
}

// Build one card per sensor (runs once, when the page loads)
SENSORS.forEach(function (sensor) {
  const card = document.createElement("div");
  card.className = "metric";
  card.id = "card-" + sensor.key;
  const unitClass = sensor.unit.length <= 2 ? "metric-unit big" : "metric-unit";
  card.innerHTML =
    '<div class="metric-top"><span class="icon-circle"><svg viewBox="0 0 24 24">' + sensor.icon + '</svg></span>' +
    '<span class="metric-title">' + sensor.title + '</span></div>' +
    '<div class="metric-main"><span class="metric-value">--</span>' +
    '<span class="' + unitClass + '">' + sensor.unit + '</span></div>' +
    '<div class="metric-bottom"><span class="ideal">' + idealText(sensor) + '</span>' +
    '<span class="status-pill"><span class="pill-icon"></span><span class="pill-text">No data</span></span></div>';
  cardsEl.appendChild(card);
});

// Put a new value into one card and colour it
function updateCard(sensor, value) {
  const card = document.getElementById("card-" + sensor.key);
  if (value === null || value === undefined) return;

  const inRange = value >= sensor.min && value <= sensor.max;
  card.querySelector(".metric-value").textContent = Number(value).toFixed(sensor.decimals);
  card.classList.toggle("alert", !inRange);
  card.querySelector(".pill-icon").innerHTML = inRange ? CHECK_ICON : WARN_ICON;

  let message = "Normal";
  if (value < sensor.min) message = "Too low";
  if (value > sensor.max) message = "Too high";
  card.querySelector(".pill-text").textContent = message;
}

// Ask the server for the newest reading and update the cards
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
      document.querySelector("#card-" + sensor.key + " .ideal").textContent = idealText(sensor);
    });
    refresh();   // redraw with the new limits
  } catch (error) {
    console.log("Threshold error:", error.message);
  }
}

// The greeting line, the "View alerts" button and the red dot on the Live tab
function updateAlertSummary(count) {
  const sub = document.getElementById("hero-sub");
  const button = document.getElementById("hero-alert");
  document.getElementById("live-dot").classList.toggle("hidden", count === 0);
  if (count === 0) {
    sub.textContent = "Your hydroponics system is running smoothly.";
    button.classList.add("hidden");
  } else {
    sub.textContent = count === 1 ? "One reading needs your attention."
                                  : count + " readings need your attention.";
    button.classList.remove("hidden");
  }
}

async function refreshActiveAlerts() {
  try {
    const response = await fetch("/api/alerts?device_id=" + DEVICE_ID + "&status=open&limit=50");
    const alerts = await response.json();
    updateAlertSummary(alerts.length);
  } catch (error) {
    console.log("Alert error:", error.message);
  }
}

document.getElementById("hero-alert").addEventListener("click", function () {
  showTab("history");
  setTimeout(function () {
    document.getElementById("history-alerts-list").scrollIntoView({ behavior: "smooth" });
  }, 250);
});

// ================= ALERT AND PUMP LOG LISTS =================

function renderAlerts(listEl, alerts, emptyText) {
  if (alerts.length === 0) {
    listEl.innerHTML = '<p class="no-alerts">' + emptyText + '</p>';
    return;
  }
  listEl.innerHTML = alerts.map(function (a) {
    const open = a.resolved_at === null;
    const time = new Date(a.created_at).toLocaleString([], {
      day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"
    });
    return '<div class="alert-item ' + (open ? "open" : "resolved") + '">' +
           '<span class="alert-state">' + (open ? "ACTIVE" : "Resolved") + '</span>' +
           '<span class="alert-msg">' + escapeHtml(a.message) + '</span>' +
           '<span class="alert-time">' + time + '</span></div>';
  }).join("");
}

function renderPumpLog(listEl, entries, emptyText) {
  if (entries.length === 0) {
    listEl.innerHTML = '<p class="no-alerts">' + emptyText + '</p>';
    return;
  }
  listEl.innerHTML = entries.map(function (entry) {
    const time = new Date(entry.created_at).toLocaleString([], {
      day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"
    });
    const label = entry.action === "mode" ? "MODE" : entry.action.toUpperCase();
    return '<div class="alert-item log-' + escapeHtml(entry.action) + '">' +
           '<span class="alert-state">' + label + '</span>' +
           '<span class="alert-msg">' + escapeHtml(entry.reason) + '</span>' +
           '<span class="alert-time">' + time + '</span></div>';
  }).join("");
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
const IST_TIMEZONE = "Asia/Kolkata";
const IST_OFFSET_MS = 5.5 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

const IST_TIME_FMT = new Intl.DateTimeFormat("en-US", {
  timeZone: IST_TIMEZONE, hour: "numeric", minute: "2-digit", hour12: true
});
const IST_HOUR_FMT = new Intl.DateTimeFormat("en-US", {
  timeZone: IST_TIMEZONE, hour: "numeric", hour12: true
});
const IST_TIME_SEC_FMT = new Intl.DateTimeFormat("en-US", {
  timeZone: IST_TIMEZONE, hour: "numeric", minute: "2-digit", second: "2-digit", hour12: true
});
const IST_DATE_FMT = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST_TIMEZONE, day: "2-digit", month: "short"
});
const IST_DATE_KEY_FMT = new Intl.DateTimeFormat("en-CA", {
  timeZone: IST_TIMEZONE, year: "numeric", month: "2-digit", day: "2-digit"
});
const IST_DAY_LABEL_FMT = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST_TIMEZONE, weekday: "short", day: "2-digit", month: "short"
});

// How each time range draws its IST time axis and detects missing-data gaps:
// - 15 min:   5:00 PM, 5:15 PM, 5:30 PM, 5:45 PM, 6:00 PM (15-min steps across 1h IST slot)
// - 1 hour:   1 PM, 2 PM, 3 PM, 4 PM (1-hour steps across 3h IST slot)
// - 6 hours:  6 PM, 12 AM / 20 Dec, 6 AM, 12 PM (6-hour steps across 18h IST slot)
// - 24 hours: direct dates (e.g. 19 Dec, 20 Dec)
const RANGE_CONFIG = {
  15:   { unit: "minute", stepMinutes: 15,   axisSpanMinutes: 60,   maxTicks: 6, gapMinMs: 2 * 60000,  gapMaxMs: 3 * 60000,  name: "Last 15 minutes" },
  60:   { unit: "hour",   stepMinutes: 60,   axisSpanMinutes: 180,  maxTicks: 5, gapMinMs: 5 * 60000,  gapMaxMs: 15 * 60000, name: "Last hour" },
  360:  { unit: "hour",   stepMinutes: 360,  axisSpanMinutes: 1080, maxTicks: 5, gapMinMs: 15 * 60000, gapMaxMs: 30 * 60000, name: "Last 6 hours" },
  1440: { unit: "day",    stepMinutes: 1440, axisSpanMinutes: 1440, maxTicks: 4, gapMinMs: 25 * 60000, gapMaxMs: 45 * 60000, name: "Last 24 hours" }
};

const LINE_COLOURS = ["#1F6B45", "#D68A2E"];
let selectedMinutes = 60;
let chartsRequestId = 0;
const chartObjects = {};
const chartsEl = document.getElementById("charts");
const rangeBannerEl = document.getElementById("range-banner");

// Parse timestamps without double conversion: respect explicit offsets (Z / ±HH:MM),
// and treat naive strings as IST (+05:30).
function parseHistoryTimestamp(value) {
  if (typeof value === "number") return Number.isFinite(value) ? value : NaN;
  if (value instanceof Date) return value.getTime();
  if (typeof value !== "string") return NaN;
  const trimmed = value.trim().replace(" ", "T");
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const parsed = new Date(hasOffset ? trimmed : trimmed + "+05:30").getTime();
  return Number.isFinite(parsed) ? parsed : NaN;
}

function formatIstDateKey(ms) {
  return IST_DATE_KEY_FMT.format(new Date(ms));
}

function isIstMidnight(ms) {
  return ((ms + IST_OFFSET_MS) % DAY_MS) === 0;
}

function formatIstTooltip(ms) {
  const when = new Date(ms);
  return IST_DATE_FMT.format(when) + ", " + IST_TIME_SEC_FMT.format(when) + " IST";
}

function parseSensorValue(value) {
  if (value === null || value === undefined || value === "") return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

// Generate ticks aligned to IST (+05:30) boundaries rather than browser timezone
// so hourly ticks hit :00 IST and midnight marks hit 12 AM IST everywhere.
function buildIstTicks(scale) {
  const range = RANGE_CONFIG[selectedMinutes] || RANGE_CONFIG[60];
  const startMs = scale.min;
  const endMs = scale.max;
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return;

  // 24 hours: show direct IST date ticks (start date and next date across midnight)
  if (selectedMinutes === 1440) {
    const startKey = formatIstDateKey(startMs);
    const endKey = formatIstDateKey(endMs);
    const firstMidnight = Math.ceil((startMs + IST_OFFSET_MS) / DAY_MS) * DAY_MS - IST_OFFSET_MS;
    const ticks = [{ value: startMs, major: isIstMidnight(startMs) }];
    if (firstMidnight > startMs && firstMidnight <= endMs) {
      if (firstMidnight - startMs < 2 * 3600000) {
        ticks.push({ value: Math.min(endMs, Math.max(firstMidnight, startMs + 3 * 3600000)), major: false });
      } else {
        ticks.push({ value: firstMidnight, major: true });
      }
    } else if (endKey !== startKey) {
      ticks.push({ value: endMs, major: isIstMidnight(endMs) });
    }
    scale.ticks = ticks;
    return;
  }

  const stepMs = range.stepMinutes * 60000;
  const firstShifted = Math.ceil((startMs + IST_OFFSET_MS) / stepMs) * stepMs;
  const ticks = [];
  for (let shifted = firstShifted; shifted <= endMs + IST_OFFSET_MS; shifted += stepMs) {
    const value = shifted - IST_OFFSET_MS;
    if (value >= startMs && value <= endMs) {
      ticks.push({ value: value, major: isIstMidnight(value) });
    }
  }
  scale.ticks = ticks;
}

// Tick text in 12-hour IST on every chart:
// - 15 min:   5:00 PM, 5:15 PM, 5:30 PM, 5:45 PM, 6:00 PM (with date on midnight/date change)
// - 1 hour:   1 PM, 2 PM, 3 PM, 4 PM (with date on midnight/date change)
// - 6 hours:  6 PM, 12 AM / 20 Dec, 6 AM, 12 PM (with date on midnight/date change)
// - 24 hours: direct dates (e.g. 19 Dec, 20 Dec)
function makeTickLabel() {
  return function (label, index, ticks) {
    const tick = ticks[index];
    if (!tick) return label;
    const when = new Date(tick.value);
    const date = IST_DATE_FMT.format(when);
    if (selectedMinutes === 1440) {
      return date;
    }
    const time = selectedMinutes === 15 ? IST_TIME_FMT.format(when) : IST_HOUR_FMT.format(when);
    const prevTick = index > 0 ? ticks[index - 1] : null;
    const dateChanged = prevTick && formatIstDateKey(prevTick.value) !== formatIstDateKey(tick.value);
    if (dateChanged || isIstMidnight(tick.value)) {
      return [time, date];
    }
    return time;
  };
}

function computeGapThresholdMs(rows, minutes) {
  const range = RANGE_CONFIG[minutes] || RANGE_CONFIG[60];
  const intervals = [];
  for (let i = 1; i < rows.length; i++) {
    const dt = rows[i]._ts - rows[i - 1]._ts;
    if (dt > 0) intervals.push(dt);
  }
  if (intervals.length < 3) return range.gapMinMs;
  intervals.sort(function (a, b) { return a - b; });
  const median = intervals[Math.floor(intervals.length / 2)];
  return Math.min(range.gapMaxMs, Math.max(range.gapMinMs, median * 2.5));
}

// Build the empty charts once, when the page loads
CHARTS.forEach(function (cfg) {
  const box = document.createElement("div");
  box.className = "chart-box";
  box.innerHTML = "<h3>" + cfg.title + "</h3>" +
    "<div class='chart-stat' id='stat-" + cfg.id + "'></div>" +
    "<div class='canvas-wrap'><canvas id='chart-" + cfg.id + "'></canvas></div>";
  chartsEl.appendChild(box);

  const datasets = cfg.series.map(function (s, i) {
    const lineColor = LINE_COLOURS[i];
    return {
      label: s.label,
      data: [],
      borderColor: lineColor,
      backgroundColor: lineColor,
      borderWidth: 2,
      tension: 0.25,
      spanGaps: false,
      pointRadius: function (ctx) {
        const data = ctx.dataset.data;
        const idx = ctx.dataIndex;
        const curr = data && data[idx];
        if (!curr || curr.y === null || curr.y === undefined) return 0;
        if (data.length <= 3) return 3;
        const gapMs = ctx.chart.$gapThresholdMs || RANGE_CONFIG[selectedMinutes].gapMinMs;
        const prev = data[idx - 1];
        const next = data[idx + 1];
        const gapLeft = !prev || prev.y === null || prev.y === undefined || (curr.x - prev.x) > gapMs;
        const gapRight = !next || next.y === null || next.y === undefined || (next.x - curr.x) > gapMs;
        return (gapLeft && gapRight) ? 3 : 0;
      },
      pointHoverRadius: 4,
      segment: {
        borderColor: function (ctx) {
          const gapMs = ctx.chart.$gapThresholdMs || RANGE_CONFIG[selectedMinutes].gapMinMs;
          if (ctx.p0 && ctx.p1 && (ctx.p1.parsed.x - ctx.p0.parsed.x) > gapMs) {
            return "rgba(0,0,0,0)";
          }
          return lineColor;
        }
      }
    };
  });

  // Single-sensor charts also get dashed lines for the ideal min and max
  let sensor = null;
  if (cfg.series.length === 1) {
    sensor = findSensor(cfg.series[0].key);
    ["Ideal min", "Ideal max"].forEach(function (name) {
      datasets.push({ label: name, data: [], borderColor: "#C0392B",
                      borderDash: [6, 4], borderWidth: 1, pointRadius: 0 });
    });
  }

  const chart = new Chart(document.getElementById("chart-" + cfg.id), {
    type: "line",
    data: { datasets: datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      parsing: false,
      normalized: true,
      interaction: { mode: "index", intersect: false },
      layout: { padding: { right: 8 } },
      plugins: {
        legend: { display: cfg.series.length > 1 },
        tooltip: {
          callbacks: {
            title: function (items) {
              if (!items || !items.length) return "";
              const x = items[0].parsed.x;
              return Number.isFinite(x) ? formatIstTooltip(x) : "";
            }
          }
        }
      },
      scales: {
        x: {
          type: "time",
          time: {
            unit: "minute",
            displayFormats: { minute: "h:mm a", hour: "h a", day: "dd MMM" }
          },
          afterBuildTicks: buildIstTicks,
          ticks: {
            autoSkip: true,
            autoSkipPadding: 8,
            maxTicksLimit: 7,
            maxRotation: 0,
            major: { enabled: true },
            callback: makeTickLabel()
          }
        },
        y: {
          ticks: { maxTicksLimit: 5 },
          // the same left-axis width on every chart keeps the time axes lined up
          afterFit: function (scale) { scale.width = 56; }
        }
      }
    }
  });

  chartObjects[cfg.id] = { chart: chart, sensor: sensor,
                           statEl: document.getElementById("stat-" + cfg.id) };
});

function downsample(rows) {
  if (rows.length <= MAX_POINTS) return rows;
  const step = Math.ceil(rows.length / MAX_POINTS);
  const picked = rows.filter(function (row, index) { return index % step === 0; });
  if (picked[picked.length - 1] !== rows[rows.length - 1]) picked.push(rows[rows.length - 1]);
  return picked;
}

function seriesText(rows, series) {
  const sensor = findSensor(series.key);
  const decimals = sensor ? sensor.decimals + 1 : 1;
  const values = rows.map(function (r) { return parseSensorValue(r[series.key]); })
                     .filter(function (v) { return v !== null; });
  if (values.length === 0) return series.label + ": no data";
  return series.label + " now " + values[values.length - 1].toFixed(decimals) +
         " (low " + Math.min.apply(null, values).toFixed(decimals) +
         ", high " + Math.max.apply(null, values).toFixed(decimals) + ")";
}

function bannerTime(ms) {
  const when = new Date(ms);
  return IST_DATE_FMT.format(when) + ", " + IST_TIME_FMT.format(when);
}

// Fetch the history and draw it on a rolling IST time axis that spans the chosen range
async function refreshCharts() {
  const requestedMinutes = selectedMinutes;
  const requestId = ++chartsRequestId;
  try {
    const url = "/api/readings/history?device_id=" + DEVICE_ID +
                "&minutes=" + requestedMinutes + "&limit=5000";
    const response = await fetch(url);
    if (!response.ok) throw new Error("history request failed");
    const rawRows = await response.json();
    if (requestId !== chartsRequestId) return;

    const endTime = Date.now();
    const startTime = endTime - requestedMinutes * 60000;
    const range = RANGE_CONFIG[requestedMinutes];

    // Keep only valid readings inside the rolling window, sorted chronologically
    const allRows = rawRows.map(function (r) {
      return Object.assign({ _ts: parseHistoryTimestamp(r.recorded_at) }, r);
    }).filter(function (r) {
      return Number.isFinite(r._ts) && r._ts >= startTime;
    }).sort(function (a, b) {
      if (a._ts !== b._ts) return a._ts - b._ts;
      return (a.id || 0) - (b.id || 0);
    });

    const rows = downsample(allRows);
    const gapThresholdMs = computeGapThresholdMs(rows, requestedMinutes);
    rangeBannerEl.textContent = range.name + ": " + bannerTime(startTime) + "  to  " + bannerTime(endTime) + " IST";

    let axisMin = startTime;
    let axisMax = endTime;
    if (requestedMinutes !== 1440) {
      const stepMs = range.stepMinutes * 60000;
      const spanMs = range.axisSpanMinutes * 60000;
      const alignMs = requestedMinutes === 15 ? spanMs : stepMs;
      axisMax = Math.ceil((endTime + IST_OFFSET_MS) / alignMs) * alignMs - IST_OFFSET_MS;
      axisMin = axisMax - spanMs;
      if (axisMin > startTime) {
        axisMin -= stepMs;
      }
    }

    CHARTS.forEach(function (cfg) {
      const item = chartObjects[cfg.id];
      const xAxis = item.chart.options.scales.x;
      xAxis.time.unit = range.unit;
      xAxis.ticks.maxTicksLimit = range.maxTicks;
      xAxis.min = axisMin;
      xAxis.max = axisMax;
      item.chart.$gapThresholdMs = gapThresholdMs;

      cfg.series.forEach(function (s, i) {
        item.chart.data.datasets[i].data = rows.map(function (r) {
          return { x: r._ts, y: parseSensorValue(r[s.key]) };
        });
      });
      if (item.sensor) {
        item.chart.data.datasets[1].data = [
          { x: axisMin, y: item.sensor.min }, { x: axisMax, y: item.sensor.min }
        ];
        item.chart.data.datasets[2].data = [
          { x: axisMin, y: item.sensor.max }, { x: axisMax, y: item.sensor.max }
        ];
      }
      item.statEl.textContent = cfg.series.map(function (s) {
        return seriesText(allRows, s);
      }).join("   ·   ");
      item.chart.update();
    });
  } catch (error) {
    console.log("Chart error:", error.message);
  }
}

// Range buttons (15 min, 1 hour, ...)
document.querySelectorAll("#range-buttons button").forEach(function (button) {
  button.addEventListener("click", function () {
    const minutes = Number(button.dataset.minutes);
    if (!RANGE_CONFIG[minutes]) return;
    selectedMinutes = minutes;
    document.querySelectorAll("#range-buttons button").forEach(function (b) {
      b.classList.remove("active");
    });
    button.classList.add("active");
    refreshCharts();
  });
});

// ================= HISTORY TAB: DAILY AVERAGES =================

function formatDay(dayText) {
  const day = new Date(dayText + "T00:00:00+05:30");
  const isToday = dayText === formatIstDateKey(Date.now());
  const text = IST_DAY_LABEL_FMT.format(day);
  return isToday ? text + " (today)" : text;
}

async function refreshDailyStats() {
  const box = document.getElementById("daily-table");
  try {
    const response = await fetch("/api/stats/daily?device_id=" + DEVICE_ID + "&days=7");
    const rows = await response.json();
    if (!Array.isArray(rows) || rows.length === 0) {
      box.innerHTML = '<p class="no-alerts" style="padding:0 16px">No data yet.</p>';
      return;
    }

    let html = '<table class="daily-table"><thead><tr><th>Date</th>';
    SENSORS.forEach(function (s) {
      html += "<th>" + s.label + (s.unit ? " (" + s.unit + ")" : "") + "</th>";
    });
    html += "<th>Readings</th></tr></thead><tbody>";

    rows.forEach(function (r) {
      html += "<tr><td>" + formatDay(r.day) + "</td>";
      SENSORS.forEach(function (s) {
        const v = r[s.key];
        if (v === null || v === undefined) {
          html += "<td>--</td>";
        } else {
          const out = v < s.min || v > s.max;
          html += '<td class="' + (out ? "out" : "") + '">' + Number(v).toFixed(s.decimals) + "</td>";
        }
      });
      html += "<td>" + r.readings + "</td></tr>";
    });
    html += "</tbody></table>";
    box.innerHTML = html;
  } catch (error) {
    box.innerHTML = '<p class="no-alerts" style="padding:0 16px">Could not load daily averages.</p>';
  }
}

// ================= TABS =================

function showTab(name) {
  activeTab = name;

  document.querySelectorAll(".tab-panel").forEach(function (panel) {
    panel.classList.toggle("active", panel.id === "tab-" + name);
  });
  document.querySelectorAll("#tabs .nav-item").forEach(function (button) {
    button.classList.toggle("active", button.dataset.tab === name);
  });

  // remember the tab in the address, so a page reload stays on it
  window.history.replaceState(null, "", "#" + name);
  window.scrollTo(0, 0);

  if (name === "live") {
    refresh();
    refreshActiveAlerts();
  }
  if (name === "history") {
    // charts built while hidden need a resize once they are visible
    Object.values(chartObjects).forEach(function (item) { item.chart.resize(); });
    refreshCharts();
    refreshDailyStats();
    refreshAlertHistory();
  }
  if (name === "control") {
    refreshControl();
  }
  if (name === "profile") {
    loadProfile(false);
  }
}

document.querySelectorAll("#tabs .nav-item").forEach(function (button) {
  button.addEventListener("click", function () { showTab(button.dataset.tab); });
});
document.getElementById("header-avatar").addEventListener("click", function () {
  showTab("profile");
});

// ================= CONTROL TAB: CIRCULATION PUMP =================

const circStateEl = document.getElementById("circ-state");
const circHelpEl = document.getElementById("circ-help");
const circManualEl = document.getElementById("circ-manual");
const controlMsgEl = document.getElementById("control-msg");
const pumpLogEl = document.getElementById("pump-log");
const pumpRowEl = document.getElementById("pump-row");
const chipModeEl = document.getElementById("chip-mode");
const chipPowerEl = document.getElementById("chip-power");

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

    const pump = data.pumps.find(function (p) { return p.pump_key === "circulation"; });
    if (pump) {
      circStateEl.textContent = pump.is_on ? "ON" : "OFF";
      circStateEl.className = pump.is_on ? "on" : "off";
      chipPowerEl.textContent = pump.is_on ? "ON" : "OFF";
      chipModeEl.textContent = pump.mode === "auto" ? "Auto" : "Manual";
      pumpRowEl.classList.toggle("running", pump.is_on);

      document.querySelectorAll("#circ-mode button").forEach(function (b) {
        b.classList.toggle("active", b.dataset.mode === pump.mode);
      });

      const manual = pump.mode === "manual";
      circManualEl.classList.toggle("hidden", !manual);
      circHelpEl.textContent = manual
        ? "Manual mode: you decide when the pump runs. It still stops by itself when the tank is full (" + data.safety_level + "%)."
        : "Auto mode: the pump turns ON when the water level falls below " + data.min_level + "% and OFF when it reaches " + data.stop_level + "%.";
    }
    renderPumpLog(pumpLogEl, data.log, "No pump activity yet.");
  } catch (error) {
    pumpLogEl.innerHTML = '<p class="no-alerts">Could not load pump data.</p>';
  }
}

document.querySelectorAll("#circ-mode button").forEach(function (button) {
  button.addEventListener("click", function () {
    sendControl("/api/pumps/circulation/mode", { mode: button.dataset.mode });
  });
});
document.getElementById("circ-on").addEventListener("click", function () {
  sendControl("/api/pumps/circulation/set", { on: true });
});
document.getElementById("circ-off").addEventListener("click", function () {
  sendControl("/api/pumps/circulation/set", { on: false });
});

// keep the Control tab fresh while it is open
setInterval(function () {
  if (activeTab === "control") refreshControl();
}, 3000);

// ================= PROFILE TAB =================

const pfFields = {
  full_name: "pf-name",
  username: "pf-username",
  email: "pf-email",
  country: "pf-country",
  phone: "pf-phone",
  state: "pf-state",
  city: "pf-city",
  crop: "pf-crop",
};
const pfMsgEl = document.getElementById("pf-msg");
const pfSaveBtn = document.getElementById("pf-save");
const pfEmailBadge = document.getElementById("pf-email-badge");
const pfEmailSuggest = document.getElementById("pf-email-suggest");
const pfEmailVerifyBtn = document.getElementById("pf-email-verify");
const pfDialPrefix = document.getElementById("pf-dial-prefix");
const pfCountrySearch = document.getElementById("pf-country-search");
const pfCountryList = document.getElementById("pf-country-list");
const pfCountrySelect = document.getElementById("pf-country");
const pfStateSearch = document.getElementById("pf-state-search");
const pfStateList = document.getElementById("pf-state-list");
const pfStateInput = document.getElementById("pf-state");
const pfPhoneInput = document.getElementById("pf-phone");
const pfCityInput = document.getElementById("pf-city");
const pfNameInput = document.getElementById("pf-name");
const pfUsernameInput = document.getElementById("pf-username");
const pfEmailInput = document.getElementById("pf-email");
const pfCropInput = document.getElementById("pf-crop");

const notifyMsgEl = document.getElementById("notify-msg");
const swSms = document.getElementById("sw-sms");
const swEmail = document.getElementById("sw-email");
const smsConsent = document.getElementById("sms-consent");
const pushBtn = document.getElementById("push-btn");
const pushHelpEl = document.getElementById("push-help");

let profileData = null;
let csrfToken = "";
let notifyEdited = false;   // true while the switches hold changes not saved yet
let countriesData = [];
let statesData = [];
let suggestedEmailValue = "";
let isSavingProfile = false;

const pfState = {
  invalid: {},
  pending: {},
  timers: {},
  reqIds: { username: 0, email: 0, phone: 0 },
};

const PF_DANGEROUS_RE = /[<>`]|javascript:|vbscript:|on\w+\s*=/i;
const PF_USERNAME_RE = /^[A-Za-z0-9._]{3,30}$/;
const PF_EMAIL_BASIC_RE = /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]{2,}$/;
const PF_EMAIL_TYPO_MAP = {
  "gmsl.com": "gmail.com",
  "gmial.com": "gmail.com",
  "gamil.com": "gmail.com",
  "gmai.com": "gmail.com",
  "gmal.com": "gmail.com",
  "gmaill.com": "gmail.com",
  "gnail.com": "gmail.com",
  "gmail.con": "gmail.com",
  "gmail.co": "gmail.com",
  "gmail.cm": "gmail.com",
  "iclod.com": "icloud.com",
  "icoud.com": "icloud.com",
  "icloud.con": "icloud.com",
  "outlok.com": "outlook.com",
  "outllok.com": "outlook.com",
  "outlook.con": "outlook.com",
  "yaho.com": "yahoo.com",
  "yahho.com": "yahoo.com",
  "yahoo.con": "yahoo.com",
  "hotmial.com": "hotmail.com",
  "hotmail.con": "hotmail.com",
};

function setMessage(el, text, isError) {
  el.textContent = text;
  el.className = "control-msg" + (isError ? " error" : "");
}

function profileHeaders() {
  const headers = { "Content-Type": "application/json" };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  return headers;
}

function setFieldFeedback(field, message, kind) {
  const msgEl = document.getElementById("err-" + field);
  const inputId = field === "country" ? "pf-country-search"
                : field === "state" ? "pf-state-search"
                : pfFields[field];
  const inputEl = inputId ? document.getElementById(inputId) : null;

  if (msgEl) {
    msgEl.textContent = message || "";
    msgEl.className = "field-msg" + (kind ? " " + kind : "");
  }
  if (inputEl) {
    inputEl.classList.toggle("invalid", kind === "error");
    inputEl.classList.toggle("valid", kind === "ok");
  }
  pfState.invalid[field] = (kind === "error");
  updateSaveButtonState();
}

function updateSaveButtonState() {
  const hasInvalid = Object.keys(pfState.invalid).some(function (k) { return pfState.invalid[k]; });
  const hasPending = Object.keys(pfState.pending).some(function (k) { return pfState.pending[k]; });
  pfSaveBtn.disabled = isSavingProfile || hasInvalid || hasPending;
}

function clearEmailSuggestion() {
  suggestedEmailValue = "";
  pfEmailSuggest.textContent = "";
  pfEmailSuggest.classList.add("hidden");
}

function showEmailSuggestion(suggestedDomain, suggestedEmail) {
  suggestedEmailValue = suggestedEmail || "";
  pfEmailSuggest.textContent = "Did you mean " + suggestedDomain + "? Click to use " + suggestedEmail;
  pfEmailSuggest.classList.remove("hidden");
}

function stripLeadingDialCode(phone, dial) {
  const trimmed = String(phone || "").trim();
  if (!trimmed || !dial) return trimmed;
  const prefix = "+" + dial;
  if (trimmed.indexOf(prefix) === 0) {
    return trimmed.slice(prefix.length).trim();
  }
  return trimmed;
}

function getSelectedCountryObj() {
  const code = (pfCountrySelect.value || "IN").toUpperCase();
  return countriesData.find(function (c) { return c.code === code; }) || null;
}

function updateDialPrefixUI(code) {
  const item = countriesData.find(function (c) { return c.code === code; });
  const dial = item ? item.dial : "91";
  pfDialPrefix.textContent = "+" + dial;
}

function renderComboList(listEl, items, onPick, emptyText) {
  listEl.textContent = "";
  if (!items.length) {
    const empty = document.createElement("li");
    empty.className = "combo-empty";
    empty.textContent = emptyText;
    listEl.appendChild(empty);
    return;
  }
  items.slice(0, 60).forEach(function (item) {
    const li = document.createElement("li");
    li.className = "combo-item";
    li.setAttribute("role", "option");
    li.textContent = item.label;
    li.addEventListener("mousedown", function (e) {
      e.preventDefault();
      onPick(item);
    });
    listEl.appendChild(li);
  });
}

function openCountryDropdown(filterText) {
  const q = String(filterText || "").trim().toLowerCase();
  const filtered = countriesData.filter(function (c) {
    if (!q) return true;
    return c.name.toLowerCase().indexOf(q) !== -1 ||
           c.code.toLowerCase().indexOf(q) !== -1 ||
           ("+" + c.dial).indexOf(q) !== -1;
  }).map(function (c) {
    return { code: c.code, name: c.name, dial: c.dial, label: c.name + " (+" + c.dial + ")" };
  });
  renderComboList(pfCountryList, filtered, function (picked) {
    selectCountry(picked.code, true);
  }, "No matching countries");
  pfCountryList.classList.remove("hidden");
  pfCountrySearch.setAttribute("aria-expanded", "true");
}

function closeCountryDropdown() {
  pfCountryList.classList.add("hidden");
  pfCountrySearch.setAttribute("aria-expanded", "false");
  const current = getSelectedCountryObj();
  if (current) pfCountrySearch.value = current.name + " (+" + current.dial + ")";
}

function openStateDropdown(filterText) {
  const q = String(filterText || "").trim().toLowerCase();
  const filtered = statesData.filter(function (s) {
    return !q || s.name.toLowerCase().indexOf(q) !== -1 || s.code.toLowerCase().indexOf(q) !== -1;
  }).map(function (s) {
    return { code: s.code, name: s.name, label: s.name };
  });
  const emptyText = statesData.length === 0
    ? "No predefined regions for this country"
    : "No matching states";
  renderComboList(pfStateList, filtered, function (picked) {
    const changed = pfStateInput.value !== picked.name;
    pfStateInput.value = picked.name;
    pfStateSearch.value = picked.name;
    pfStateList.classList.add("hidden");
    pfStateSearch.setAttribute("aria-expanded", "false");
    setFieldFeedback("state", "", "");
    if (changed) {
      pfCityInput.value = "";
      setFieldFeedback("city", "", "");
    }
  }, emptyText);
  pfStateList.classList.remove("hidden");
  pfStateSearch.setAttribute("aria-expanded", "true");
}

function closeStateDropdown() {
  pfStateList.classList.add("hidden");
  pfStateSearch.setAttribute("aria-expanded", "false");
}

async function loadStatesForCountry(countryCode, presetState) {
  statesData = [];
  pfStateSearch.placeholder = "Loading states...";
  try {
    const response = await fetch("/api/states?country=" + encodeURIComponent(countryCode));
    if (response.ok) {
      const list = await response.json();
      statesData = Array.isArray(list) ? list : [];
    }
  } catch (error) {
    statesData = [];
  }
  pfStateSearch.placeholder = statesData.length > 0
    ? "Search state / province..."
    : "Enter state / region (optional)";

  if (presetState) {
    pfStateInput.value = presetState;
    pfStateSearch.value = presetState;
  } else {
    pfStateInput.value = "";
    pfStateSearch.value = "";
  }
}

async function selectCountry(code, userInitiated) {
  const upper = String(code || "IN").toUpperCase();
  const prevCode = pfCountrySelect.value;
  pfCountrySelect.value = upper;
  const item = countriesData.find(function (c) { return c.code === upper; });
  if (item) {
    pfCountrySearch.value = item.name + " (+" + item.dial + ")";
    pfDialPrefix.textContent = "+" + item.dial;
  } else {
    updateDialPrefixUI(upper);
  }
  pfCountryList.classList.add("hidden");
  pfCountrySearch.setAttribute("aria-expanded", "false");
  setFieldFeedback("country", "", "");

  if (userInitiated && prevCode !== upper) {
    pfStateInput.value = "";
    pfStateSearch.value = "";
    pfCityInput.value = "";
    setFieldFeedback("state", "", "");
    setFieldFeedback("city", "", "");
    await loadStatesForCountry(upper, "");
    if (pfPhoneInput.value.trim()) {
      schedulePhoneValidation(true);
    }
  }
}

// ---------- Client-side + debounced backend validators ----------

function validateFullNameLocal() {
  const raw = pfNameInput.value;
  if (raw === "") { setFieldFeedback("full_name", "", ""); return true; }
  if (raw.trim() === "") { setFieldFeedback("full_name", "Name cannot contain only spaces.", "error"); return false; }
  const clean = raw.trim().replace(/\s+/g, " ");
  if (PF_DANGEROUS_RE.test(clean)) {
    setFieldFeedback("full_name", "Name cannot contain HTML tags or scripts.", "error");
    return false;
  }
  if (clean.length < 2) {
    setFieldFeedback("full_name", "Full name must be at least 2 characters.", "error");
    return false;
  }
  if (clean.length > 100) {
    setFieldFeedback("full_name", "Full name must be 100 characters or fewer.", "error");
    return false;
  }
  if (/[0-9]/.test(clean) || !/^[\p{L}\p{M} .'\u2019-]+$/u.test(clean)) {
    setFieldFeedback("full_name", "Name cannot contain numbers or unsupported characters.", "error");
    return false;
  }
  if ((clean.match(/\p{L}/gu) || []).length < 2) {
    setFieldFeedback("full_name", "Full name must contain at least 2 letters.", "error");
    return false;
  }
  setFieldFeedback("full_name", "", "ok");
  return true;
}

function scheduleUsernameCheck() {
  clearTimeout(pfState.timers.username);
  const raw = pfUsernameInput.value.trim();
  if (!raw) {
    pfState.pending.username = false;
    setFieldFeedback("username", "", "");
    return;
  }
  if (PF_DANGEROUS_RE.test(raw)) {
    pfState.pending.username = false;
    setFieldFeedback("username", "Username cannot contain HTML tags or scripts.", "error");
    return;
  }
  if (/\s/.test(raw)) {
    pfState.pending.username = false;
    setFieldFeedback("username", "Username cannot contain spaces.", "error");
    return;
  }
  if (raw.length < 3 || raw.length > 30) {
    pfState.pending.username = false;
    setFieldFeedback("username", "Username must be between 3 and 30 characters.", "error");
    return;
  }
  if (!PF_USERNAME_RE.test(raw) || !/[A-Za-z0-9]/.test(raw) || raw.startsWith(".") || raw.endsWith(".") || raw.indexOf("..") !== -1) {
    pfState.pending.username = false;
    setFieldFeedback("username", "Use letters, numbers, underscores, or single periods (no leading/trailing period).", "error");
    return;
  }

  pfState.pending.username = true;
  setFieldFeedback("username", "Checking availability...", "loading");
  const reqId = ++pfState.reqIds.username;
  pfState.timers.username = setTimeout(async function () {
    try {
      const response = await fetch("/api/profile/check-username?username=" + encodeURIComponent(raw));
      const data = await response.json();
      if (reqId !== pfState.reqIds.username) return;
      pfState.pending.username = false;
      if (data.valid && data.available) {
        setFieldFeedback("username", "Username is available.", "ok");
      } else {
        setFieldFeedback("username", data.error || "This username is already taken.", "error");
      }
    } catch (error) {
      if (reqId !== pfState.reqIds.username) return;
      pfState.pending.username = false;
      setFieldFeedback("username", "Could not verify username availability.", "error");
    }
  }, 350);
}

function scheduleEmailCheck() {
  clearTimeout(pfState.timers.email);
  clearEmailSuggestion();
  const raw = pfEmailInput.value.trim();
  if (!raw) {
    pfState.pending.email = false;
    setFieldFeedback("email", "", "");
    return;
  }
  if (PF_DANGEROUS_RE.test(raw) || /\s/.test(raw) || !PF_EMAIL_BASIC_RE.test(raw) || raw.indexOf("..") !== -1) {
    pfState.pending.email = false;
    setFieldFeedback("email", "Please enter a valid email address.", "error");
    return;
  }
  const domain = raw.split("@")[1].toLowerCase();
  if (PF_EMAIL_TYPO_MAP[domain]) {
    const local = raw.split("@")[0];
    const suggestedDomain = PF_EMAIL_TYPO_MAP[domain];
    pfState.pending.email = false;
    setFieldFeedback("email", "Did you mean " + suggestedDomain + "?", "error");
    showEmailSuggestion(suggestedDomain, local + "@" + suggestedDomain);
    return;
  }

  pfState.pending.email = true;
  setFieldFeedback("email", "Checking email address...", "loading");
  const reqId = ++pfState.reqIds.email;
  pfState.timers.email = setTimeout(async function () {
    try {
      const response = await fetch("/api/profile/check-email?email=" + encodeURIComponent(raw));
      const data = await response.json();
      if (reqId !== pfState.reqIds.email) return;
      pfState.pending.email = false;
      if (data.suggested_domain) {
        setFieldFeedback("email", data.suggestion || ("Did you mean " + data.suggested_domain + "?"), "error");
        showEmailSuggestion(data.suggested_domain, data.suggested_email);
      } else if (data.valid && data.available) {
        const verifiedSame = profileData && profileData.email_verified &&
                             profileData.email.toLowerCase() === raw.toLowerCase();
        setFieldFeedback(
          "email",
          verifiedSame ? "Verified email address." : "Format looks valid. Verification email required after saving.",
          "ok"
        );
      } else {
        setFieldFeedback("email", data.error || "Please enter a valid email address.", "error");
      }
    } catch (error) {
      if (reqId !== pfState.reqIds.email) return;
      pfState.pending.email = false;
      setFieldFeedback("email", "Could not validate email right now.", "error");
    }
  }, 450);
}

function schedulePhoneValidation(immediate) {
  clearTimeout(pfState.timers.phone);
  const raw = pfPhoneInput.value.trim();
  if (!raw) {
    pfState.pending.phone = false;
    setFieldFeedback("phone", "", "");
    return;
  }
  if (PF_DANGEROUS_RE.test(raw)) {
    pfState.pending.phone = false;
    setFieldFeedback("phone", "This phone number is invalid for the selected country.", "error");
    return;
  }
  const country = pfCountrySelect.value || "IN";
  const dial = (getSelectedCountryObj() || { dial: "91" }).dial;
  const fullNumber = raw.startsWith("+") ? raw : ("+" + dial + raw);

  pfState.pending.phone = true;
  setFieldFeedback("phone", "Validating number...", "loading");
  const reqId = ++pfState.reqIds.phone;
  const run = async function () {
    try {
      const response = await fetch(
        "/api/profile/validate-phone?country=" + encodeURIComponent(country) +
        "&phone=" + encodeURIComponent(fullNumber)
      );
      const data = await response.json();
      if (reqId !== pfState.reqIds.phone) return;
      pfState.pending.phone = false;
      if (data.valid) {
        setFieldFeedback("phone", "Valid (" + data.e164 + ")", "ok");
      } else {
        setFieldFeedback("phone", data.error || "This phone number is invalid for the selected country.", "error");
      }
    } catch (error) {
      if (reqId !== pfState.reqIds.phone) return;
      pfState.pending.phone = false;
      setFieldFeedback("phone", "Could not validate phone number.", "error");
    }
  };
  if (immediate) run();
  else pfState.timers.phone = setTimeout(run, 300);
}

function validateStateLocal() {
  const typed = pfStateSearch.value.trim();
  if (!typed) {
    pfStateInput.value = "";
    setFieldFeedback("state", "", "");
    return true;
  }
  if (PF_DANGEROUS_RE.test(typed)) {
    setFieldFeedback("state", "Please select a valid state.", "error");
    return false;
  }
  if (statesData.length > 0) {
    const match = statesData.find(function (s) {
      return s.name.toLowerCase() === typed.toLowerCase() || s.code.toLowerCase() === typed.toLowerCase();
    });
    if (!match) {
      setFieldFeedback("state", "Please select a valid state for the selected country.", "error");
      return false;
    }
    pfStateInput.value = match.name;
  } else {
    pfStateInput.value = typed;
  }
  setFieldFeedback("state", "", "ok");
  return true;
}

function validateCityLocal() {
  const raw = pfCityInput.value.trim();
  if (!raw) { setFieldFeedback("city", "", ""); return true; }
  if (PF_DANGEROUS_RE.test(raw)) {
    setFieldFeedback("city", "City cannot contain HTML tags or scripts.", "error");
    return false;
  }
  if (raw.length > 100 || (raw.match(/\p{L}/gu) || []).length < 2 || !/^[\p{L}][\p{L}\p{M} .,'()-]*$/u.test(raw)) {
    setFieldFeedback("city", "Enter a valid city name, for example Pune or Pimpri-Chinchwad.", "error");
    return false;
  }
  setFieldFeedback("city", "", "ok");
  return true;
}

function validateCropLocal() {
  const raw = pfCropInput.value.trim();
  if (!raw) { setFieldFeedback("crop", "", ""); return true; }
  if (PF_DANGEROUS_RE.test(raw)) {
    setFieldFeedback("crop", "Crop name cannot contain HTML tags or scripts.", "error");
    return false;
  }
  if (raw.length > 60 || !/^[\p{L}\p{M} .'-]+$/u.test(raw)) {
    setFieldFeedback("crop", "Enter the crop name using letters only.", "error");
    return false;
  }
  setFieldFeedback("crop", "", "ok");
  return true;
}

function canNotify() {
  return window.isSecureContext && typeof Notification !== "undefined";
}

// Fill the searchable country list from the backend (ISO 3166-1 + dialing codes)
async function loadCountries() {
  try {
    const response = await fetch("/api/countries");
    const list = await response.json();
    countriesData = Array.isArray(list) ? list : [];
  } catch (error) {
    countriesData = [{ code: "IN", name: "India", dial: "91" }];
  }
  pfCountrySelect.textContent = "";
  countriesData.forEach(function (c) {
    const opt = document.createElement("option");
    opt.value = c.code;
    opt.textContent = c.name + " (+" + c.dial + ")";
    pfCountrySelect.appendChild(opt);
  });
  if (!pfCountrySelect.value) pfCountrySelect.value = "IN";
  const current = getSelectedCountryObj();
  if (current) {
    pfCountrySearch.value = current.name + " (+" + current.dial + ")";
    pfDialPrefix.textContent = "+" + current.dial;
  }
  await loadStatesForCountry(pfCountrySelect.value || "IN", profileData ? profileData.state : "");
}

// Show whether notifications are possible, allowed or blocked
function updatePushUi() {
  const on = profileData && profileData.notify_app;
  if (!canNotify()) {
    pushHelpEl.textContent = "Needs a secure page (localhost or https) and a supported browser. The Android app will show alerts on the phone. SMS and email do not need this.";
    pushBtn.disabled = true;
    pushBtn.textContent = "Not available";
    return;
  }
  pushBtn.disabled = false;
  if (Notification.permission === "denied") {
    pushHelpEl.textContent = "Blocked in the browser settings. Allow notifications for this site there to use them.";
    pushBtn.disabled = true;
    pushBtn.textContent = "Blocked";
  } else if (Notification.permission === "granted") {
    pushHelpEl.textContent = on ? "On. Alerts pop up while this page is open." : "Allowed, but turned off.";
    pushBtn.textContent = on ? "Turn off" : "Turn on";
  } else {
    pushHelpEl.textContent = "Tap Allow so HydroSave can show alert notifications.";
    pushBtn.textContent = "Allow";
  }
}

function updateEmailVerificationUi(p) {
  const hasEmail = Boolean(p.email || p.email_pending);
  if (!hasEmail) {
    pfEmailBadge.classList.add("hidden");
    pfEmailVerifyBtn.classList.add("hidden");
    return;
  }
  pfEmailBadge.classList.remove("hidden");
  if (p.email_verified && !p.email_pending) {
    pfEmailBadge.textContent = "Verified";
    pfEmailBadge.className = "verify-badge verified";
    pfEmailVerifyBtn.classList.add("hidden");
  } else if (p.email_pending) {
    pfEmailBadge.textContent = "Pending verification";
    pfEmailBadge.className = "verify-badge pending";
    pfEmailVerifyBtn.classList.remove("hidden");
  } else {
    pfEmailBadge.textContent = "Unverified";
    pfEmailBadge.className = "verify-badge";
    pfEmailVerifyBtn.classList.remove("hidden");
  }
}

async function drawProfile(fillForm) {
  const p = profileData;
  const shownName = p.full_name || "Grower";
  document.getElementById("profile-name").textContent = shownName;
  document.getElementById("profile-avatar").textContent = shownName.charAt(0).toUpperCase();
  document.getElementById("profile-sub").textContent = p.username
    ? ("@" + p.username + (p.email ? " · " + p.email : ""))
    : (p.email || p.phone || "Add your details below");

  if (fillForm) {
    pfNameInput.value = p.full_name || "";
    pfUsernameInput.value = p.username || "";
    pfEmailInput.value = p.email || "";
    pfCropInput.value = p.crop || "";
    pfCityInput.value = p.city || p.location || "";
    const countryCode = (p.country || "IN").toUpperCase();
    pfCountrySelect.value = countryCode;
    const countryObj = getSelectedCountryObj();
    if (countryObj) {
      pfCountrySearch.value = countryObj.name + " (+" + countryObj.dial + ")";
      pfDialPrefix.textContent = "+" + countryObj.dial;
      pfPhoneInput.value = stripLeadingDialCode(p.phone || "", countryObj.dial);
    } else {
      pfPhoneInput.value = p.phone || "";
    }
    await loadStatesForCountry(countryCode, p.state || "");
    clearEmailSuggestion();
    Object.keys(pfFields).forEach(function (k) { setFieldFeedback(k, "", ""); });
  }
  updateEmailVerificationUi(p);
  if (!notifyEdited) {
    swSms.checked = p.notify_sms;
    swEmail.checked = p.notify_email;
    smsConsent.checked = p.sms_consent;
  }
  updatePushUi();
}

// fillForm is true only at the start and after saving, so typing is never overwritten
async function loadProfile(fillForm) {
  try {
    const response = await fetch("/api/profile");
    const data = await response.json();
    if (data && data.csrf_token) csrfToken = data.csrf_token;
    profileData = data;
    await drawProfile(fillForm);
  } catch (error) {
    setMessage(pfMsgEl, "Could not load your profile.", true);
  }
}

// ---------- Profile field event bindings ----------

pfNameInput.addEventListener("input", validateFullNameLocal);
pfUsernameInput.addEventListener("input", scheduleUsernameCheck);
pfEmailInput.addEventListener("input", scheduleEmailCheck);
pfPhoneInput.addEventListener("input", function () { schedulePhoneValidation(false); });
pfCityInput.addEventListener("input", validateCityLocal);
pfCropInput.addEventListener("input", validateCropLocal);

pfEmailSuggest.addEventListener("click", function () {
  if (!suggestedEmailValue) return;
  pfEmailInput.value = suggestedEmailValue;
  clearEmailSuggestion();
  scheduleEmailCheck();
});

pfCountrySearch.addEventListener("focus", function () { openCountryDropdown(""); });
pfCountrySearch.addEventListener("input", function () { openCountryDropdown(pfCountrySearch.value); });
pfCountrySearch.addEventListener("blur", function () { setTimeout(closeCountryDropdown, 150); });

pfStateSearch.addEventListener("focus", function () { openStateDropdown(""); });
pfStateSearch.addEventListener("input", function () {
  const prevState = pfStateInput.value;
  openStateDropdown(pfStateSearch.value);
  if (pfStateSearch.value.trim() === "") {
    pfStateInput.value = "";
    setFieldFeedback("state", "", "");
    if (prevState) {
      pfCityInput.value = "";
      setFieldFeedback("city", "", "");
    }
  }
});
pfStateSearch.addEventListener("blur", function () {
  setTimeout(function () {
    closeStateDropdown();
    validateStateLocal();
  }, 150);
});

pfEmailVerifyBtn.addEventListener("click", async function () {
  pfEmailVerifyBtn.disabled = true;
  setMessage(pfMsgEl, "Sending verification link...", false);
  try {
    const response = await fetch("/api/profile/email/request-verification", {
      method: "POST",
      headers: profileHeaders(),
      body: JSON.stringify({})
    });
    const result = await response.json();
    setMessage(pfMsgEl, result.message || result.error || "Request completed.", !response.ok);
  } catch (error) {
    setMessage(pfMsgEl, "Could not reach the server.", true);
  }
  pfEmailVerifyBtn.disabled = false;
});

pfSaveBtn.addEventListener("click", async function () {
  const nameOk = validateFullNameLocal();
  const stateOk = validateStateLocal();
  const cityOk = validateCityLocal();
  const cropOk = validateCropLocal();
  if (!nameOk || !stateOk || !cityOk || !cropOk) {
    setMessage(pfMsgEl, "Please fix the highlighted fields before saving.", true);
    return;
  }

  const countryCode = pfCountrySelect.value || "IN";
  const dial = (getSelectedCountryObj() || { dial: "91" }).dial;
  const rawPhone = pfPhoneInput.value.trim();
  const phoneToSend = rawPhone ? (rawPhone.startsWith("+") ? rawPhone : "+" + dial + rawPhone) : "";

  const body = {
    full_name: pfNameInput.value.trim(),
    username: pfUsernameInput.value.trim(),
    email: pfEmailInput.value.trim(),
    country: countryCode,
    phone: phoneToSend,
    state: pfStateInput.value.trim(),
    city: pfCityInput.value.trim(),
    crop: pfCropInput.value.trim(),
  };

  isSavingProfile = true;
  updateSaveButtonState();
  setMessage(pfMsgEl, "Saving your profile...", false);
  let saved = false;
  try {
    const response = await fetch("/api/profile", {
      method: "POST",
      headers: profileHeaders(),
      body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) {
      setMessage(pfMsgEl, result.error || "Could not save profile.", true);
      if (result.field) {
        setFieldFeedback(result.field, result.error || "Invalid value.", "error");
        if (result.field === "email" && result.suggested_domain) {
          showEmailSuggestion(result.suggested_domain, result.suggested_email);
        }
        const focusId = result.field === "country" ? "pf-country-search"
                      : result.field === "state" ? "pf-state-search"
                      : pfFields[result.field];
        const el = focusId ? document.getElementById(focusId) : null;
        if (el) el.focus();
      }
    } else {
      let msg = "Profile saved.";
      if (result.email_verification_status === "sent") {
        msg = "Profile saved. Verification link sent to your email.";
      } else if (result.email_verification_status === "not configured") {
        msg = "Profile saved. Email is pending verification (configure SMTP to send links).";
      }
      setMessage(pfMsgEl, msg, false);
      saved = true;
    }
  } catch (error) {
    setMessage(pfMsgEl, "Could not reach the server.", true);
  }
  isSavingProfile = false;
  updateSaveButtonState();
  if (saved) await loadProfile(true);
});

// Save the notification switches (overrides lets one button change one setting)
async function saveNotifySettings(overrides) {
  const body = Object.assign({
    notify_app: profileData ? profileData.notify_app : false,
    notify_sms: swSms.checked,
    notify_email: swEmail.checked,
    sms_consent: smsConsent.checked
  }, overrides || {});
  try {
    const response = await fetch("/api/profile/notifications", {
      method: "POST",
      headers: profileHeaders(),
      body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) {
      setMessage(notifyMsgEl, result.error || "Could not save", true);
    } else {
      setMessage(notifyMsgEl, "Notification settings saved.", false);
      notifyEdited = false;
    }
  } catch (error) {
    setMessage(notifyMsgEl, "Could not reach the server.", true);
  }
  await loadProfile(false);
}

[swSms, swEmail, smsConsent].forEach(function (box) {
  box.addEventListener("change", function () { notifyEdited = true; });
});
document.getElementById("notify-save").addEventListener("click", function () {
  saveNotifySettings();
});

// The Allow button asks the browser for permission, like a phone app does
pushBtn.addEventListener("click", async function () {
  if (!profileData || !canNotify()) return;
  if (Notification.permission === "default") {
    const result = await Notification.requestPermission();
    if (result !== "granted") { updatePushUi(); return; }
    await saveNotifySettings({ notify_app: true });
  } else if (Notification.permission === "granted") {
    await saveNotifySettings({ notify_app: !profileData.notify_app });
  }
});

// ================= MESSAGES (BELL) =================

const notifListEl = document.getElementById("notif-list");
const bellCountEl = document.getElementById("bell-count");
const sheetEl = document.getElementById("notif-sheet");
const backdropEl = document.getElementById("sheet-backdrop");
let lastNotifId = null;   // newest message already seen by this page

// Pop up a browser notification, only if the user allowed it
function showBrowserNotification(item) {
  if (!profileData || !profileData.notify_app) return;
  if (!canNotify() || Notification.permission !== "granted") return;
  try {
    new Notification(item.title, { body: item.message });
  } catch (error) {
    console.log("Notification error:", error.message);
  }
}

async function refreshNotifications() {
  try {
    const response = await fetch("/api/notifications?device_id=" + DEVICE_ID + "&limit=30");
    const data = await response.json();

    bellCountEl.textContent = data.unread;
    bellCountEl.classList.toggle("hidden", data.unread === 0);

    if (lastNotifId === null) {
      lastNotifId = data.latest_id;          // first load: do not pop up old messages
    } else {
      data.items.filter(function (n) { return n.id > lastNotifId; })
                .reverse()
                .forEach(showBrowserNotification);
      lastNotifId = Math.max(lastNotifId, data.latest_id);
    }

    if (data.items.length === 0) {
      notifListEl.innerHTML = '<p class="no-alerts">No messages yet.</p>';
      return;
    }
    notifListEl.innerHTML = data.items.map(function (n) {
      const time = new Date(n.created_at).toLocaleString([], {
        day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"
      });
      return '<div class="alert-item ' + (n.is_read ? "read" : "unread") + '">' +
             '<span class="alert-state">' + (n.is_read ? "Read" : "NEW") + '</span>' +
             '<span class="alert-msg"><b>' + escapeHtml(n.title) + '</b><br>' +
             escapeHtml(n.message) + '<br><small>' + escapeHtml(n.channels) + '</small></span>' +
             '<span class="alert-time">' + time + '</span></div>';
    }).join("");
  } catch (error) {
    notifListEl.innerHTML = '<p class="no-alerts">Could not load messages.</p>';
  }
}

function openSheet() {
  sheetEl.classList.add("open");
  backdropEl.classList.add("open");
  refreshNotifications();
}
function closeSheet() {
  sheetEl.classList.remove("open");
  backdropEl.classList.remove("open");
}
document.getElementById("bell-btn").addEventListener("click", openSheet);
document.getElementById("sheet-close").addEventListener("click", closeSheet);
backdropEl.addEventListener("click", closeSheet);

document.getElementById("notif-readall").addEventListener("click", async function () {
  try {
    await fetch("/api/notifications/read-all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_id: DEVICE_ID })
    });
  } catch (error) {
    console.log("Read-all error:", error.message);
  }
  refreshNotifications();
});

// ================= FIRST-TIME WELCOME TOUR =================

const onboardEl = document.getElementById("onboard");
const toastEl = document.getElementById("toast");

function showObStep(n) {
  [1, 2, 3].forEach(function (i) {
    document.getElementById("ob-step-" + i).classList.toggle("hidden", i !== n);
  });
  document.querySelectorAll(".ob-dot").forEach(function (dot, index) {
    dot.classList.toggle("active", index === n - 1);
  });
}

function showToast(title, text) {
  toastEl.innerHTML = "<b>" + escapeHtml(title) + "</b>" + escapeHtml(text);
  toastEl.classList.remove("hidden");
  setTimeout(function () { toastEl.classList.add("hidden"); }, 4500);
}

function openOnboarding() {
  onboardEl.classList.remove("hidden");
  showObStep(1);
}

async function finishOnboarding(goToProfile) {
  try {
    await fetch("/api/profile/onboarded", {
      method: "POST",
      headers: profileHeaders(),
      body: JSON.stringify({})
    });
  } catch (error) {
    console.log("Onboarding error:", error.message);
  }
  if (profileData) profileData.onboarded = true;
  onboardEl.classList.add("hidden");
  if (goToProfile) {
    showTab("profile");
    document.getElementById("panel-notify").open = true;
  }
}

document.getElementById("ob-next-1").addEventListener("click", function () { showObStep(2); });
document.getElementById("ob-skip-2").addEventListener("click", function () { showObStep(3); });

// The demonstration: ask permission like a phone app, then show a sample alert
document.getElementById("ob-demo").addEventListener("click", async function () {
  if (canNotify() && Notification.permission === "default") {
    const result = await Notification.requestPermission();
    if (result === "granted") await saveNotifySettings({ notify_app: true });
  }
  showToast(DEMO_ALERT.title, DEMO_ALERT.message);
  showBrowserNotification(DEMO_ALERT);
  setTimeout(function () { showObStep(3); }, 2200);
});

document.getElementById("ob-profile").addEventListener("click", function () { finishOnboarding(true); });
document.getElementById("ob-done").addEventListener("click", function () { finishOnboarding(false); });

// ================= START =================

setInterval(refresh, LIVE_REFRESH_MS);
setInterval(refreshActiveAlerts, LIVE_REFRESH_MS);
setInterval(refreshNotifications, LIVE_REFRESH_MS);
setInterval(function () {
  if (activeTab === "history") {      // History only loads while it is open
    refreshCharts();
    refreshDailyStats();
    refreshAlertHistory();
  }
}, CHARTS_REFRESH_MS);

loadThresholds();
refreshActiveAlerts();
refreshNotifications();

// the welcome tour shows only if this user has never seen it
loadCountries().then(function () { return loadProfile(true); }).then(function () {
  if (profileData && !profileData.onboarded) openOnboarding();
});

const startTab = window.location.hash.replace("#", "");
showTab(TABS.includes(startTab) ? startTab : "live");