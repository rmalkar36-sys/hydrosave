import os
import re
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import mysql.connector
import phonenumbers
import requests
from dotenv import load_dotenv
from email_validator import validate_email, EmailNotValidError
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
# 30 as in the synopsis) and in auto mode turns OFF when it reaches this:
WATER_STOP_AT = 90
# In EVERY mode the pump is forced OFF at this level:
WATER_FULL_SAFETY = 98

# letters in groups, separated by spaces, dots, apostrophes or hyphens
NAME_PATTERN = re.compile(r"[^\W\d_]+(?:[ .'\-]+[^\W\d_]+)*\.?")


def get_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "hydrosave"),
    )


IST = timezone(timedelta(hours=5, minutes=30))


def clean_row(row):
    # JSON cannot hold datetime objects, so turn them into text
    for key, value in row.items():
        if isinstance(value, datetime):
            row[key] = value.isoformat()
    return row


def set_session_ist(conn):
    # Align MySQL TIMESTAMP reads and NOW()/CURDATE() to IST (+05:30).
    # Numeric offset works even when MySQL timezone tables are not loaded.
    cursor = conn.cursor()
    try:
        cursor.execute("SET time_zone = '+05:30'")
    finally:
        cursor.close()


def clean_history_row(row):
    # Attach +05:30 to naive IST datetimes from MySQL without double conversion
    for key, value in row.items():
        if isinstance(value, datetime):
            if value.tzinfo is None:
                row[key] = value.replace(tzinfo=IST).isoformat()
            else:
                row[key] = value.astimezone(IST).isoformat()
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


# ---------------- checking what the user types ----------------

def check_email(address):
    # returns (clean address, "") or (None, reason)
    try:
        check_dns = os.getenv("EMAIL_DNS_CHECK", "1") == "1"
        result = validate_email(address, check_deliverability=check_dns)
        return result.normalized, ""
    except EmailNotValidError as error:
        return None, "That email address is not valid: " + str(error)


def check_phone(raw, country):
    # returns (number in +countrycode form, "") or (None, reason)
    try:
        number = phonenumbers.parse(raw, country)
    except phonenumbers.NumberParseException:
        return None, "That phone number could not be read. Use digits only."
    if not phonenumbers.is_valid_number_for_region(number, country):
        return None, "That is not a valid phone number for the selected country."
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164), ""


def check_location(location, country):
    # returns "" when fine, otherwise the reason. No internet never blocks saving.
    letters = re.findall(r"[^\W\d_]", location)
    if (len(location) > 100 or len(letters) < 2
            or not re.fullmatch(r"[^\W\d_][\w .,'()\-]*", location)):
        return "Enter a real place name, for example Pune or Pimpri-Chinchwad."
    try:
        answer = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location, "countrycodes": country.lower(),
                    "format": "json", "limit": 1},
            headers={"User-Agent": "HydroSave-college-project/1.0"},
            timeout=5)
        if answer.status_code == 200 and not answer.json():
            return f"We could not find '{location}' in the selected country. Check the spelling."
    except (requests.RequestException, ValueError):
        pass
    return ""


# ---------------- profile and notifications ----------------

def get_profile(conn):
    rows = query_all(conn, "SELECT * FROM user_profile WHERE id = 1")
    return rows[0] if rows else None


def profile_json(profile):
    if profile is None:
        profile = {"full_name": "", "email": "", "phone": "", "country": "IN",
                   "location": "", "crop": "Indian spinach", "notify_app": 0,
                   "notify_sms": 0, "notify_email": 0, "sms_consent": 0,
                   "onboarded": 0}
    return {
        "full_name": profile["full_name"],
        "email": profile["email"],
        "phone": profile["phone"],
        "country": profile["country"],
        "location": profile["location"],
        "crop": profile["crop"],
        "notify_app": bool(profile["notify_app"]),
        "notify_sms": bool(profile["notify_sms"]),
        "notify_email": bool(profile["notify_email"]),
        "sms_consent": bool(profile["sms_consent"]),
        "onboarded": bool(profile["onboarded"]),
    }


def send_email(to_address, subject, body):
    # Needs SMTP_HOST, SMTP_USER and SMTP_PASSWORD in the .env file
    host = os.getenv("SMTP_HOST")
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    if not host or not user or not password:
        return "not configured"
    try:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = os.getenv("SMTP_FROM", user)
        message["To"] = to_address
        message.set_content(body)
        port = int(os.getenv("SMTP_PORT", "587"))
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(message)
        return "sent"
    except Exception as error:
        return f"failed ({type(error).__name__})"


def send_sms(phone_number, text):
    # No SMS provider is connected yet, so this only pretends to send.
    # When a provider (Twilio, Fast2SMS, MSG91...) is chosen, the real
    # sending code goes here and returns "sent" or "failed".
    return "simulated (no provider yet)"


def deliver_outside_channels(notification_id, profile, wants_email,
                             wants_sms, title, message):
    # runs in a background thread so slow email or SMS never delays the sensor
    parts = ["In app: saved"]
    if wants_email:
        parts.append("Email: " + send_email(profile["email"],
                                            "HydroSave: " + title, message))
    if wants_sms:
        parts.append("SMS: " + send_sms(profile["phone"], "HydroSave: " + message))
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE notifications SET channels = %s WHERE id = %s",
                (" | ".join(parts), notification_id))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.Error:
        pass


def notify(conn, device_id, alert_id, title, message):
    # save the message in the inbox, then send email / SMS if the user allowed it
    profile = get_profile(conn)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO notifications (device_id, alert_id, title, message, channels) "
        "VALUES (%s, %s, %s, %s, %s)",
        (device_id, alert_id, title, message, "In app: saved"))
    conn.commit()
    notification_id = cursor.lastrowid
    cursor.close()

    wants_email = bool(profile and profile["notify_email"] and profile["email"])
    wants_sms = bool(profile and profile["notify_sms"]
                     and profile["sms_consent"] and profile["phone"])
    if wants_email or wants_sms:
        threading.Thread(
            target=deliver_outside_channels,
            args=(notification_id, profile, wants_email, wants_sms, title, message),
            daemon=True).start()
    return notification_id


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

        # out of range and no alert open yet: open one and tell the user
        if kind and not open_alert:
            name = SENSOR_NAMES.get(key, key)
            limit_value = limit["min_value"] if kind == "low" else limit["max_value"]
            message = f"{name} too {kind}: {value} (limit {limit_value})"
            cursor.execute(
                "INSERT INTO alerts (device_id, sensor_key, kind, "
                "reading_value, message) VALUES (%s, %s, %s, %s, %s)",
                (device_id, key, kind, value, message))
            alert_id = cursor.lastrowid
            try:
                notify(conn, device_id, alert_id, f"{name} alert", message)
            except mysql.connector.Error:
                pass   # a message problem must never block sensor data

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
        minutes = max(1, min(int(request.args.get("minutes", 60)), 10080))
        limit = max(1, min(int(request.args.get("limit", 500)), 5000))
    except ValueError:
        return jsonify({"error": "minutes and limit must be numbers"}), 400

    conn = get_connection()
    try:
        set_session_ist(conn)
        rows = query_all(
            conn, "SELECT * FROM readings WHERE device_id = %s "
                  "AND recorded_at >= NOW() - INTERVAL %s MINUTE "
                  "ORDER BY recorded_at DESC, id DESC LIMIT %s",
            (device_id, minutes, limit))
    finally:
        conn.close()
    rows.reverse()   # oldest first, which is what charts expect
    return jsonify([clean_history_row(row) for row in rows])


@app.route("/api/stats/daily")
def get_daily_stats():
    device_id = request.args.get("device_id", "hydrosave-01")
    try:
        days = max(1, min(int(request.args.get("days", 7)), 60))
    except ValueError:
        return jsonify({"error": "days must be a number"}), 400

    conn = get_connection()
    try:
        set_session_ist(conn)
        rows = query_all(
            conn,
            "SELECT DATE(recorded_at) AS day, COUNT(*) AS readings, "
            "AVG(water_level_pct) AS water_level_pct, AVG(ph) AS ph, "
            "AVG(ec) AS ec, AVG(water_temp_c) AS water_temp_c, "
            "AVG(air_temp_c) AS air_temp_c, AVG(humidity_pct) AS humidity_pct "
            "FROM readings WHERE device_id = %s "
            "AND recorded_at >= CURDATE() - INTERVAL %s DAY "
            "GROUP BY DATE(recorded_at) ORDER BY day DESC",
            (device_id, days - 1))
    finally:
        conn.close()

    for row in rows:
        row["day"] = row["day"].isoformat()
        for key in SENSOR_NAMES:
            if row[key] is not None:
                row[key] = round(float(row[key]), 2)
    return jsonify(rows)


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


# ---------------- profile ----------------

@app.route("/api/countries")
def get_countries():
    return jsonify([
        {"code": code, "dial": phonenumbers.country_code_for_region(code)}
        for code in sorted(phonenumbers.SUPPORTED_REGIONS)])


@app.route("/api/profile")
def read_profile():
    conn = get_connection()
    try:
        profile = get_profile(conn)
    finally:
        conn.close()
    return jsonify(profile_json(profile))


@app.route("/api/profile", methods=["POST"])
def save_profile():
    data = request.get_json(silent=True) or {}
    full_name = " ".join(str(data.get("full_name", "")).split())
    email = str(data.get("email", "")).strip()
    phone = str(data.get("phone", "")).strip()
    country = str(data.get("country", "")).strip().upper()
    location = " ".join(str(data.get("location", "")).split())
    crop = " ".join(str(data.get("crop", "")).split())

    def bad(field, message):
        return jsonify({"error": message, "field": field}), 400

    if full_name and (len(full_name) > 100 or not NAME_PATTERN.fullmatch(full_name)):
        return bad("full_name", "Enter your name using letters only. Spaces, dots and hyphens are fine.")
    if country not in phonenumbers.SUPPORTED_REGIONS:
        return bad("country", "Choose your country from the list.")
    if email:
        if len(email) > 150:
            return bad("email", "That email address is too long.")
        email, problem = check_email(email)
        if problem:
            return bad("email", problem)
    if phone:
        phone, problem = check_phone(phone, country)
        if problem:
            return bad("phone", problem)
    if location:
        problem = check_location(location, country)
        if problem:
            return bad("location", problem)
    if crop and (len(crop) > 60 or not NAME_PATTERN.fullmatch(crop)):
        return bad("crop", "Enter the crop name using letters only.")

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE user_profile SET full_name = %s, email = %s, phone = %s, "
            "country = %s, location = %s, crop = %s WHERE id = 1",
            (full_name, email, phone, country, location, crop))
        # removing an email or phone also switches off the alerts that use it
        cursor.execute(
            "UPDATE user_profile SET notify_email = 0 WHERE id = 1 AND email = ''")
        cursor.execute(
            "UPDATE user_profile SET notify_sms = 0, sms_consent = 0 "
            "WHERE id = 1 AND phone = ''")
        conn.commit()
        cursor.close()
    finally:
        conn.close()
    return jsonify({"saved": True})


@app.route("/api/profile/notifications", methods=["POST"])
def save_notification_settings():
    data = request.get_json(silent=True) or {}
    notify_app = 1 if data.get("notify_app") else 0
    notify_sms = 1 if data.get("notify_sms") else 0
    notify_email = 1 if data.get("notify_email") else 0
    sms_consent = 1 if data.get("sms_consent") else 0

    conn = get_connection()
    try:
        profile = get_profile(conn)
        if notify_sms:
            if not profile or not profile["phone"]:
                return jsonify({"error": "Save your phone number first, then turn on SMS alerts"}), 400
            if not sms_consent:
                return jsonify({"error": "Tick the consent box to receive SMS alerts"}), 400
        if notify_email and (not profile or not profile["email"]):
            return jsonify({"error": "Save your email address first, then turn on email alerts"}), 400

        cursor = conn.cursor()
        cursor.execute(
            "UPDATE user_profile SET notify_app = %s, notify_sms = %s, "
            "notify_email = %s, sms_consent = %s WHERE id = 1",
            (notify_app, notify_sms, notify_email, sms_consent))
        conn.commit()
        cursor.close()
    finally:
        conn.close()
    return jsonify({"saved": True})


@app.route("/api/profile/onboarded", methods=["POST"])
def mark_onboarded():
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE user_profile SET onboarded = 1 WHERE id = 1")
        conn.commit()
        cursor.close()
    finally:
        conn.close()
    return jsonify({"done": True})


# ---------------- messages (notifications inbox) ----------------

@app.route("/api/notifications")
def get_notifications():
    device_id = request.args.get("device_id", "hydrosave-01")
    try:
        limit = min(int(request.args.get("limit", 30)), 100)
    except ValueError:
        return jsonify({"error": "limit must be a number"}), 400

    conn = get_connection()
    try:
        items = query_all(
            conn, "SELECT id, alert_id, title, message, channels, is_read, "
                  "created_at FROM notifications WHERE device_id = %s "
                  "ORDER BY id DESC LIMIT %s", (device_id, limit))
        counts = query_all(
            conn, "SELECT COUNT(*) AS unread FROM notifications "
                  "WHERE device_id = %s AND is_read = 0", (device_id,))
        latest = query_all(
            conn, "SELECT COALESCE(MAX(id), 0) AS latest FROM notifications "
                  "WHERE device_id = %s", (device_id,))
    finally:
        conn.close()
    for item in items:
        item["is_read"] = bool(item["is_read"])
    return jsonify({"items": [clean_row(i) for i in items],
                    "unread": int(counts[0]["unread"]),
                    "latest_id": int(latest[0]["latest"])})


@app.route("/api/notifications/read-all", methods=["POST"])
def read_all_notifications():
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id", "hydrosave-01")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE notifications SET is_read = 1 WHERE device_id = %s",
            (device_id,))
        conn.commit()
        cursor.close()
    finally:
        conn.close()
    return jsonify({"done": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)