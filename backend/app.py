import os
from datetime import datetime

import mysql.connector
from dotenv import load_dotenv
from flask import Flask, request, jsonify
from flask_cors import CORS

load_dotenv()

app = Flask(__name__, static_folder="../web", static_url_path="")
CORS(app)

FIELDS = ["water_level_pct", "ph", "ec", "water_temp_c",
          "air_temp_c", "humidity_pct", "flow_l"]

SENSOR_NAMES = {
    "water_level_pct": "Water level",
    "ph": "pH",
    "ec": "EC",
    "water_temp_c": "Water temperature",
    "air_temp_c": "Air temperature",
    "humidity_pct": "Humidity",
}

# Circulation pump rules (percent of reservoir)
# The pump turns ON below the minimum water level (stored in the database,
# currently 20) and in auto mode turns OFF when the level reaches this value:
WATER_STOP_AT = 90
# In EVERY mode the pump is forced OFF at this level:
WATER_FULL_SAFETY = 98


def get_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "hydrosave"),
    )


def clean_row(row):
    # JSON cannot hold datetime objects, so turn them into text
    for key, value in row.items():
        if isinstance(value, datetime):
            row[key] = value.isoformat()
    return row


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def query_all(conn, sql, params=()):
    # run a SELECT and return every row as a dictionary
    cursor = conn.cursor(dictionary=True)
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    cursor.close()
    return rows


def get_min_limit(conn, device_id, sensor_key):
    rows = query_all(
        conn, "SELECT min_value FROM thresholds "
              "WHERE device_id = %s AND sensor_key = %s",
        (device_id, sensor_key))
    return rows[0]["min_value"] if rows else None


def latest_reading(conn, device_id):
    rows = query_all(
        conn, "SELECT * FROM readings WHERE device_id = %s "
              "ORDER BY id DESC LIMIT 1", (device_id,))
    return rows[0] if rows else None


# ---------------- alerts ----------------

def check_alerts(conn, device_id, data):
    # Compare each sensor value with its limits, then open or close alerts
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT sensor_key, min_value, max_value FROM thresholds "
        "WHERE device_id = %s", (device_id,))
    limits = cursor.fetchall()

    for limit in limits:
        key = limit["sensor_key"]
        value = to_float(data.get(key))
        if value is None:
            continue

        kind = None
        if value < limit["min_value"]:
            kind = "low"
        elif value > limit["max_value"]:
            kind = "high"

        cursor.execute(
            "SELECT id, kind FROM alerts WHERE device_id = %s "
            "AND sensor_key = %s AND resolved_at IS NULL",
            (device_id, key))
        open_alerts = cursor.fetchall()
        open_alert = open_alerts[0] if open_alerts else None

        # back to normal, or switched from low to high: close the old alert
        if open_alert and open_alert["kind"] != kind:
            cursor.execute(
                "UPDATE alerts SET resolved_at = NOW() WHERE id = %s",
                (open_alert["id"],))
            open_alert = None

        # out of range and no alert open yet: open one
        if kind and not open_alert:
            name = SENSOR_NAMES.get(key, key)
            limit_value = limit["min_value"] if kind == "low" else limit["max_value"]
            message = f"{name} too {kind}: {value} (limit {limit_value})"
            cursor.execute(
                "INSERT INTO alerts (device_id, sensor_key, kind, "
                "reading_value, message) VALUES (%s, %s, %s, %s, %s)",
                (device_id, key, kind, value, message))

    conn.commit()


# ---------------- circulation pump ----------------

def set_pump(conn, device_id, pump_key, is_on, reason):
    # change the pump state and write one line in the log
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE pumps SET is_on = %s WHERE device_id = %s AND pump_key = %s",
        (1 if is_on else 0, device_id, pump_key))
    cursor.execute(
        "INSERT INTO pump_log (device_id, pump_key, action, reason) "
        "VALUES (%s, %s, %s, %s)",
        (device_id, pump_key, "on" if is_on else "off", reason))
    conn.commit()
    cursor.close()


def run_circulation_logic(conn, device_id, level):
    # called every time a new water level arrives
    rows = query_all(
        conn, "SELECT mode, is_on FROM pumps "
              "WHERE device_id = %s AND pump_key = 'circulation'", (device_id,))
    if not rows:
        return
    mode = rows[0]["mode"]
    is_on = bool(rows[0]["is_on"])

    # 1) safety first, in every mode
    if is_on and level >= WATER_FULL_SAFETY:
        set_pump(conn, device_id, "circulation", False,
                 f"Safety stop: tank full ({level}%)")
        return

    # 2) the automatic rule
    if mode != "auto":
        return
    min_level = get_min_limit(conn, device_id, "water_level_pct")
    if min_level is None:
        return

    if (not is_on) and level < min_level:
        set_pump(conn, device_id, "circulation", True,
                 f"Auto: water level {level}% is below {min_level}%")
    elif is_on and level >= WATER_STOP_AT:
        set_pump(conn, device_id, "circulation", False,
                 f"Auto: required level reached ({level}%)")


def pump_states(conn, device_id):
    # the answer the ESP32 reads: {"circulation": "on"} or "off"
    rows = query_all(
        conn, "SELECT pump_key, is_on FROM pumps WHERE device_id = %s",
        (device_id,))
    return {r["pump_key"]: ("on" if r["is_on"] else "off") for r in rows}


# ---------------- pages and readings ----------------

@app.route("/")
def dashboard():
    return app.send_static_file("index.html")


@app.route("/api/health")
def health():
    try:
        conn = get_connection()
        conn.close()
        database = "connected"
    except mysql.connector.Error as error:
        database = f"error: {error}"
    return jsonify({"status": "HydroSave backend is running",
                    "database": database})


@app.route("/api/readings", methods=["POST"])
def receive_reading():
    data = request.get_json(silent=True)
    if not data or "device_id" not in data:
        return jsonify({"error": "device_id is required"}), 400
    device_id = data["device_id"]

    # %s placeholders keep the values separate from the SQL text,
    # which is what protects against SQL injection
    sql = ("INSERT INTO readings (device_id, " + ", ".join(FIELDS) + ") "
           "VALUES (%s, " + ", ".join(["%s"] * len(FIELDS)) + ")")
    values = [device_id] + [data.get(field) for field in FIELDS]

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, values)
        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()

        check_alerts(conn, device_id, data)

        level = to_float(data.get("water_level_pct"))
        if level is not None:
            run_circulation_logic(conn, device_id, level)

        pumps = pump_states(conn, device_id)
    finally:
        conn.close()
    # the reply carries the pump commands for the device
    return jsonify({"saved": True, "id": new_id, "pumps": pumps}), 201


@app.route("/api/readings/latest")
def get_latest():
    device_id = request.args.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        row = latest_reading(conn, device_id)
    finally:
        conn.close()
    if row is None:
        return jsonify({"message": "no readings yet"}), 404
    return jsonify(clean_row(row))


@app.route("/api/readings/history")
def get_history():
    device_id = request.args.get("device_id", "hydrosave-01")
    try:
        minutes = int(request.args.get("minutes", 60))
        limit = min(int(request.args.get("limit", 500)), 5000)
    except ValueError:
        return jsonify({"error": "minutes and limit must be numbers"}), 400

    conn = get_connection()
    try:
        rows = query_all(
            conn, "SELECT * FROM readings WHERE device_id = %s "
                  "AND recorded_at >= NOW() - INTERVAL %s MINUTE "
                  "ORDER BY id DESC LIMIT %s", (device_id, minutes, limit))
    finally:
        conn.close()
    rows.reverse()   # oldest first, which is what charts expect
    return jsonify([clean_row(row) for row in rows])


@app.route("/api/thresholds")
def get_thresholds():
    device_id = request.args.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        rows = query_all(
            conn, "SELECT sensor_key, min_value, max_value FROM thresholds "
                  "WHERE device_id = %s", (device_id,))
    finally:
        conn.close()
    return jsonify(rows)


@app.route("/api/alerts")
def get_alerts():
    device_id = request.args.get("device_id", "hydrosave-01")
    only_open = request.args.get("status") == "open"
    try:
        limit = min(int(request.args.get("limit", 20)), 200)
    except ValueError:
        return jsonify({"error": "limit must be a number"}), 400

    # these added pieces are fixed text, never user input, so this is safe
    sql = "SELECT * FROM alerts WHERE device_id = %s"
    if only_open:
        sql += " AND resolved_at IS NULL"
    sql += " ORDER BY id DESC LIMIT %s"

    conn = get_connection()
    try:
        rows = query_all(conn, sql, (device_id, limit))
    finally:
        conn.close()
    return jsonify([clean_row(row) for row in rows])


# ---------------- circulation pump control ----------------

@app.route("/api/pumps")
def get_pumps():
    device_id = request.args.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        pumps = query_all(
            conn, "SELECT pump_key, mode, is_on, updated_at FROM pumps "
                  "WHERE device_id = %s", (device_id,))
        log = query_all(
            conn, "SELECT pump_key, action, reason, created_at FROM pump_log "
                  "WHERE device_id = %s ORDER BY id DESC LIMIT 10",
            (device_id,))
        min_level = get_min_limit(conn, device_id, "water_level_pct")
    finally:
        conn.close()
    for pump in pumps:
        pump["is_on"] = bool(pump["is_on"])
    return jsonify({"pumps": [clean_row(p) for p in pumps],
                    "log": [clean_row(entry) for entry in log],
                    "min_level": min_level,
                    "stop_level": WATER_STOP_AT,
                    "safety_level": WATER_FULL_SAFETY})


@app.route("/api/pumps/circulation/mode", methods=["POST"])
def set_circulation_mode():
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id", "hydrosave-01")
    mode = data.get("mode")
    if mode not in ("auto", "manual"):
        return jsonify({"error": "mode must be auto or manual"}), 400

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE pumps SET mode = %s WHERE device_id = %s "
            "AND pump_key = 'circulation'", (mode, device_id))
        cursor.execute(
            "INSERT INTO pump_log (device_id, pump_key, action, reason) "
            "VALUES (%s, 'circulation', 'mode', %s)",
            (device_id, f"Mode set to {mode}"))
        conn.commit()
        cursor.close()
    finally:
        conn.close()
    return jsonify({"mode": mode})


@app.route("/api/pumps/circulation/set", methods=["POST"])
def set_circulation_pump():
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id", "hydrosave-01")
    want_on = bool(data.get("on"))

    conn = get_connection()
    try:
        rows = query_all(
            conn, "SELECT mode FROM pumps WHERE device_id = %s "
                  "AND pump_key = 'circulation'", (device_id,))
        if not rows:
            return jsonify({"error": "pump not found"}), 404
        if rows[0]["mode"] != "manual":
            return jsonify({"error": "Switch to manual mode first"}), 400

        if want_on:
            latest = latest_reading(conn, device_id)
            level = to_float(latest["water_level_pct"]) if latest else None
            if level is not None and level >= WATER_FULL_SAFETY:
                return jsonify({"error": f"Tank is already full ({level}%)"}), 400

        set_pump(conn, device_id, "circulation", want_on, "Manual command")
    finally:
        conn.close()
    return jsonify({"circulation": "on" if want_on else "off"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)