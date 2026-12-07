import time
import random
import json
import urllib.error
import urllib.request

URL = "http://127.0.0.1:5000/api/readings"
DEVICE_ID = "hydrosave-01"
SEND_EVERY_SECONDS = 5

# How fast the water level falls. 0.8 is slow (about 15 minutes from 80% to 20%).
# For a quick demo of the automatic pump, change it to 3.
DRAIN_MAX = 0.8
FILL_PER_READING = (3, 5)    # percent added per reading while the pump is ON
FLOW_PER_READING = (0.3, 0.5)  # litres through the flow sensor while the pump is ON

# Starting values for a healthy spinach setup
state = {
    "water_level_pct": 80.0,
    "ph": 6.0,
    "ec": 2.0,
    "water_temp_c": 24.0,
    "air_temp_c": 28.0,
    "humidity_pct": 60.0,
}

# what the server last told us about the pump
pumps = {"circulation": "off"}


def clamp(value, low, high):
    # keeps a value inside a realistic range
    return max(low, min(high, value))


def next_reading():
    pump_on = pumps.get("circulation") == "on"

    # the level rises while the circulation pump is ON, otherwise it falls
    if pump_on:
        state["water_level_pct"] += random.uniform(*FILL_PER_READING)
    else:
        state["water_level_pct"] -= random.uniform(0, DRAIN_MAX)
    state["water_level_pct"] = clamp(state["water_level_pct"], 0, 100)

    # the other values change a little from their previous value
    state["ph"] = clamp(state["ph"] + random.uniform(-0.05, 0.05), 4.5, 8.0)
    state["ec"] = clamp(state["ec"] + random.uniform(-0.03, 0.03), 0.5, 3.5)
    state["water_temp_c"] = clamp(state["water_temp_c"] + random.uniform(-0.2, 0.2), 18, 35)
    state["air_temp_c"] = clamp(state["air_temp_c"] + random.uniform(-0.3, 0.3), 20, 42)
    state["humidity_pct"] = clamp(state["humidity_pct"] + random.uniform(-1, 1), 30, 95)

    # the flow sensor counts litres only while the pump runs
    flow = random.uniform(*FLOW_PER_READING) if pump_on else 0.0

    return {
        "device_id": DEVICE_ID,
        "water_level_pct": round(state["water_level_pct"], 1),
        "ph": round(state["ph"], 2),
        "ec": round(state["ec"], 2),
        "water_temp_c": round(state["water_temp_c"], 1),
        "air_temp_c": round(state["air_temp_c"], 1),
        "humidity_pct": round(state["humidity_pct"], 1),
        "flow_l": round(flow, 2),
    }


print("HydroSave simulator started. Press Ctrl + C to stop.")

while True:
    reading = next_reading()
    try:
        request = urllib.request.Request(
            URL,
            data=json.dumps(reading).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            response_data = json.loads(response.read().decode("utf-8"))
            status_code = response.status
        # the server's reply tells us whether the pump should be on
        pumps = response_data.get("pumps", {})
        print("Level", reading["water_level_pct"], "| flow", reading["flow_l"],
              "| circulation pump:", pumps.get("circulation", "?"),
              "| status", status_code)
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        print("Could not reach the server:", error)
    time.sleep(SEND_EVERY_SECONDS)