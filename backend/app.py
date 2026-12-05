import os
import mysql.connector
from dotenv import load_dotenv
from flask import Flask, request, jsonify
from flask_cors import CORS

load_dotenv()

app = Flask(__name__, static_folder="../web", static_url_path="")
CORS(app)

FIELDS = ["water_level_pct", "ph", "ec", "water_temp_c",
          "air_temp_c", "humidity_pct", "flow_l"]


def get_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "hydrosave"),
    )


def clean_row(row):
    # JSON cannot hold a datetime object, so turn it into text
    if row.get("recorded_at"):
        row["recorded_at"] = row["recorded_at"].isoformat()
    return row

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
        hours = int(request.args.get("hours", 24))
        limit = min(int(request.args.get("limit", 500)), 5000)
    except ValueError:
        return jsonify({"error": "hours and limit must be numbers"}), 400

    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM readings WHERE device_id = %s "
            "AND recorded_at >= NOW() - INTERVAL %s HOUR "
            "ORDER BY id DESC LIMIT %s", (device_id, hours, limit))
        rows = cursor.fetchall()
    finally:
        conn.close()
    rows.reverse()   # oldest first, which is what charts expect
    return jsonify([clean_row(row) for row in rows])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)