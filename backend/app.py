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

    # %s placeholders keep the values separate from the SQL text,
    # which is what protects against SQL injection
    sql = ("INSERT INTO readings (device_id, " + ", ".join(FIELDS) + ") "
           "VALUES (%s, " + ", ".join(["%s"] * len(FIELDS)) + ")")
    values = [data["device_id"]] + [data.get(field) for field in FIELDS]

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, values)
        conn.commit()
        new_id = cursor.lastrowid
        check_alerts(conn, data["device_id"], data)
    finally:
        conn.close()
    return jsonify({"saved": True, "id": new_id}), 201


@app.route("/api/readings/latest")
def get_latest():
    device_id = request.args.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM readings WHERE device_id = %s "
            "ORDER BY id DESC LIMIT 1", (device_id,))
        row = cursor.fetchone()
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
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM readings WHERE device_id = %s "
            "AND recorded_at >= NOW() - INTERVAL %s MINUTE "
            "ORDER BY id DESC LIMIT %s", (device_id, minutes, limit))
        rows = cursor.fetchall()
    finally:
        conn.close()
    rows.reverse()   # oldest first, which is what charts expect
    return jsonify([clean_row(row) for row in rows])


@app.route("/api/thresholds")
def get_thresholds():
    device_id = request.args.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT sensor_key, min_value, max_value FROM thresholds "
            "WHERE device_id = %s", (device_id,))
        rows = cursor.fetchall()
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
        cursor = conn.cursor(dictionary=True)
        cursor.execute(sql, (device_id, limit))
        rows = cursor.fetchall()
    finally:
        conn.close()
    return jsonify([clean_row(row) for row in rows])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)