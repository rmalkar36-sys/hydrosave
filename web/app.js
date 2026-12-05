// ---- Settings you can change ----
const DEVICE_ID = "hydrosave-01";
const REFRESH_MS = 5000;   // ask the server every 5 seconds

// One entry per sensor card. min/max are PLACEHOLDER ideal ranges
// for spinach; we will verify and make them editable later.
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

// 1) Build one card for each sensor (runs once, when the page loads)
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

// 2) Put a new value into one card and colour it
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

// 3) Ask the server for the newest reading and update every card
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

refresh();                          // once right away
setInterval(refresh, REFRESH_MS);   // then again and again