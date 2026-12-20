import difflib
import hashlib
import hmac
import html as html_lib
import os
import re
import secrets
import smtplib
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import mysql.connector
import phonenumbers
import pycountry
import requests
from dotenv import load_dotenv
from email_validator import validate_email, EmailNotValidError
from flask import Flask, request, jsonify, session, make_response
from flask_cors import CORS

load_dotenv()

app = Flask(__name__, static_folder="../web", static_url_path="")
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "0") == "1",
)

_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    CORS(app, origins=_cors_origins, supports_credentials=True)
else:
    CORS(app, resources={r"/api/readings": {"origins": "*"}}, supports_credentials=False)


@app.after_request
def add_security_headers(response):
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response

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


# ---------------- security: CSRF, ownership & token hashing ----------------

EMAIL_VERIFY_TTL_MINUTES = 30

COMMON_EMAIL_DOMAINS = (
    "gmail.com",
    "icloud.com",
    "outlook.com",
    "yahoo.com",
    "hotmail.com",
    "live.com",
    "proton.me",
    "me.com",
)

EMAIL_TYPO_MAP = {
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
    "gmail.om": "gmail.com",
    "gmail.cmo": "gmail.com",
    "googlemail.con": "gmail.com",
    "iclod.com": "icloud.com",
    "icoud.com": "icloud.com",
    "icluod.com": "icloud.com",
    "icloud.con": "icloud.com",
    "outlok.com": "outlook.com",
    "outllok.com": "outlook.com",
    "outook.com": "outlook.com",
    "outlook.con": "outlook.com",
    "yaho.com": "yahoo.com",
    "yahho.com": "yahoo.com",
    "yahooo.com": "yahoo.com",
    "yahoo.con": "yahoo.com",
    "yhoo.com": "yahoo.com",
    "hotmial.com": "hotmail.com",
    "hotmal.com": "hotmail.com",
    "hotmail.con": "hotmail.com",
}

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._]{3,30}$")
CITY_ALLOWED_PATTERN = re.compile(r"^[^\W\d_][\w .,'()\-]*$", re.UNICODE)
DANGEROUS_TEXT_PATTERN = re.compile(r"[<>`]|javascript:|vbscript:|on\w+\s*=", re.IGNORECASE)


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def require_csrf(data=None):
    expected = session.get("csrf_token")
    provided = request.headers.get("X-CSRF-Token", "")
    if not provided and isinstance(data, dict):
        provided = str(data.get("csrf_token", ""))
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        return (jsonify({"error": "Invalid or missing CSRF token. Refresh the page and try again."}), 403)
    return None


def hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def authorize_profile_access(requested_id=None, data=None):
    # Single-user prototype defaults to owner id 1 unless PROFILE_AUTH_REQUIRED=1.
    auth_required = os.getenv("PROFILE_AUTH_REQUIRED", "0") == "1"
    if auth_required and "user_id" not in session:
        return None, (jsonify({"error": "Authentication required."}), 401)
    owner_id = int(session.get("user_id", 1))

    candidates = []
    if requested_id is not None:
        candidates.append(requested_id)
    for key in ("user_id", "profile_id", "id"):
        if key in request.args:
            candidates.append(request.args.get(key))
        if isinstance(data, dict) and key in data:
            candidates.append(data.get(key))

    for raw in candidates:
        if raw is None or str(raw).strip() == "":
            continue
        try:
            target_id = int(str(raw).strip())
        except ValueError:
            return None, (jsonify({"error": "Invalid profile identifier."}), 400)
        if target_id != owner_id:
            return None, (jsonify({"error": "You do not have permission to access another user's profile."}), 403)
    return owner_id, None


# ---------------- checking what the user types ----------------

def has_dangerous_markup(text):
    return bool(DANGEROUS_TEXT_PATTERN.search(text))


def check_full_name(raw):
    # returns (clean name, "") or (None, reason)
    if not isinstance(raw, str):
        return None, "Please enter a valid full name."
    if raw.strip() == "":
        if len(raw) > 0:
            return None, "Name cannot contain only spaces."
        return "", ""
    clean = " ".join(raw.split())
    if has_dangerous_markup(clean):
        return None, "Name cannot contain HTML tags or scripts."
    if len(clean) < 2:
        return None, "Full name must be at least 2 characters."
    if len(clean) > 100:
        return None, "Full name must be 100 characters or fewer."

    letters = 0
    prev_punct = False
    for ch in clean:
        cat = unicodedata.category(ch)
        if cat.startswith("L") or cat.startswith("M"):
            if cat.startswith("L"):
                letters += 1
            prev_punct = False
        elif ch in (" ", "'", "-", ".", "\u2019"):
            if prev_punct and ch != " ":
                return None, "Name cannot contain consecutive punctuation characters."
            prev_punct = (ch != " ")
        elif cat.startswith("N"):
            return None, "Name cannot contain numbers or unsupported characters."
        else:
            return None, "Name cannot contain numbers or unsupported characters."

    if letters < 2:
        return None, "Full name must contain at least 2 letters."
    first_cat = unicodedata.category(clean[0])
    last_cat = unicodedata.category(clean[-1])
    if not first_cat.startswith("L"):
        return None, "Full name must start with a letter."
    if not (last_cat.startswith("L") or last_cat.startswith("M") or clean[-1] == "."):
        return None, "Full name must end with a letter."
    return clean, ""


def check_username(raw):
    # returns (normalized username, "") or (None, reason)
    if not isinstance(raw, str):
        return None, "Please enter a valid username."
    trimmed = raw.strip()
    if not trimmed:
        return "", ""
    if has_dangerous_markup(trimmed):
        return None, "Username cannot contain HTML tags or scripts."
    if " " in trimmed or any(ch.isspace() for ch in trimmed):
        return None, "Username cannot contain spaces."
    if len(trimmed) < 3:
        return None, "Username must be at least 3 characters."
    if len(trimmed) > 30:
        return None, "Username must be 30 characters or fewer."
    if not USERNAME_PATTERN.fullmatch(trimmed):
        return None, "Username can only contain letters, numbers, underscores, and periods."
    if not any(ch.isalnum() for ch in trimmed):
        return None, "Username must contain at least one letter or number."
    if trimmed.startswith(".") or trimmed.endswith("."):
        return None, "Username cannot start or end with a period."
    if ".." in trimmed:
        return None, "Username cannot contain consecutive periods."
    return trimmed.lower(), ""


def detect_email_typo(normalized_email):
    if "@" not in normalized_email:
        return None, None
    local, domain = normalized_email.rsplit("@", 1)
    domain_lower = domain.lower()
    if domain_lower in COMMON_EMAIL_DOMAINS:
        return None, None
    if domain_lower in EMAIL_TYPO_MAP:
        suggested_domain = EMAIL_TYPO_MAP[domain_lower]
        return suggested_domain, f"{local}@{suggested_domain}"
    # Catch close single-edit typos against well-known providers (e.g. gmal.com, icloud.co)
    matches = difflib.get_close_matches(domain_lower, COMMON_EMAIL_DOMAINS, n=1, cutoff=0.82)
    if matches:
        suggested_domain = matches[0]
        return suggested_domain, f"{local}@{suggested_domain}"
    return None, None


def check_email(address, check_dns_override=None):
    # returns (normalized_email, suggested_domain, suggested_email, error_message)
    if not isinstance(address, str):
        return None, None, None, "Please enter a valid email address."
    trimmed = address.strip()
    if not trimmed:
        return "", None, None, ""
    if len(trimmed) > 150:
        return None, None, None, "That email address is too long (maximum 150 characters)."
    if has_dangerous_markup(trimmed) or any(ch.isspace() for ch in trimmed):
        return None, None, None, "Please enter a valid email address."

    try:
        # First pass: strict syntax validation (no DNS yet) so we can detect obvious typos fast
        syntax_result = validate_email(trimmed, check_deliverability=False)
        normalized = syntax_result.local_part + "@" + syntax_result.domain.lower()
    except EmailNotValidError:
        return None, None, None, "Please enter a valid email address."

    suggested_domain, suggested_email = detect_email_typo(normalized)
    if suggested_domain:
        return (
            None,
            suggested_domain,
            suggested_email,
            f"Did you mean {suggested_domain}?"
        )

    check_dns = (os.getenv("EMAIL_DNS_CHECK", "1") == "1") if check_dns_override is None else check_dns_override
    if check_dns:
        try:
            dns_result = validate_email(normalized, check_deliverability=True)
            normalized = dns_result.local_part + "@" + dns_result.domain.lower()
        except EmailNotValidError as error:
            msg = str(error).lower()
            if "does not exist" in msg or "does not accept email" in msg or "no mx" in msg:
                return None, None, None, "That email domain cannot receive mail. Please check the spelling."
            return None, None, None, "Please enter a valid email address."

    return normalized, None, None, ""


def check_phone(raw, country):
    # returns (E.164 string, "") or (None, reason)
    if not isinstance(raw, str):
        return None, "This phone number is invalid for the selected country."
    trimmed = raw.strip()
    if not trimmed:
        return "", ""
    if has_dangerous_markup(trimmed):
        return None, "This phone number is invalid for the selected country."
    if country not in phonenumbers.SUPPORTED_REGIONS:
        return None, "Please select a valid country first."

    dial_code = str(phonenumbers.country_code_for_region(country))
    # Prevent accidentally duplicating the dialing code like +91+91... or +91 91...
    cleaned = re.sub(r"^\+{2,}", "+", trimmed)
    if cleaned.startswith(f"+{dial_code}+{dial_code}"):
        cleaned = cleaned[len(dial_code) + 1:]

    try:
        number = phonenumbers.parse(cleaned, country)
    except phonenumbers.NumberParseException:
        return None, "This phone number is invalid for the selected country."
    if not phonenumbers.is_valid_number_for_region(number, country):
        return None, "This phone number is invalid for the selected country."
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164), ""


def _clean_subdivision_name(name):
    stripped = re.sub(r"\s*\[[^\]]+\]\s*$", "", name).strip()
    decomposed = unicodedata.normalize("NFKD", stripped)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def get_countries_list():
    countries = []
    for code in sorted(phonenumbers.SUPPORTED_REGIONS):
        country = pycountry.countries.get(alpha_2=code)
        if not country:
            continue
        countries.append({
            "code": code,
            "name": country.name,
            "dial": str(phonenumbers.country_code_for_region(code)),
        })
    countries.sort(key=lambda c: c["name"].lower())
    return countries


def get_states_for_country(country_code):
    code = (country_code or "").strip().upper()
    if code not in phonenumbers.SUPPORTED_REGIONS:
        return []
    subs = list(pycountry.subdivisions.get(country_code=code) or [])
    if not subs:
        return []
    top = [s for s in subs if s.parent_code is None]
    source = top if top else subs
    items = [{"code": s.code, "name": _clean_subdivision_name(s.name)} for s in source]
    items.sort(key=lambda s: s["name"].lower())
    return items


def check_state(raw_state, country_code):
    # returns (canonical state name, "") or (None, reason)
    if not isinstance(raw_state, str):
        return None, "Please select a valid state."
    clean = " ".join(raw_state.split())
    if not clean:
        return "", ""
    if has_dangerous_markup(clean):
        return None, "Please select a valid state."
    states = get_states_for_country(country_code)
    if not states:
        # Country has no ISO 3166-2 subdivisions in dataset; accept clean plain text up to 100 chars
        if len(clean) > 100 or not CITY_ALLOWED_PATTERN.fullmatch(clean):
            return None, "Please enter a valid state or region."
        return clean, ""

    needle = _clean_subdivision_name(clean).casefold()
    for item in states:
        if _clean_subdivision_name(item["name"]).casefold() == needle or item["code"].casefold() == needle:
            return item["name"], ""
    return None, "Please select a valid state for the selected country."


def check_city(raw_city):
    if not isinstance(raw_city, str):
        return None, "Please enter a valid city name."
    clean = " ".join(raw_city.split())
    if not clean:
        return "", ""
    if has_dangerous_markup(clean):
        return None, "City cannot contain HTML tags or scripts."
    letters = [ch for ch in clean if unicodedata.category(ch).startswith("L")]
    if len(clean) > 100 or len(letters) < 2 or not CITY_ALLOWED_PATTERN.fullmatch(clean):
        return None, "Enter a valid city name, for example Pune or Pimpri-Chinchwad."
    return clean, ""


def check_crop(raw_crop):
    if not isinstance(raw_crop, str):
        return None, "Enter the crop name using letters only."
    clean = " ".join(raw_crop.split())
    if not clean:
        return "", ""
    if has_dangerous_markup(clean):
        return None, "Crop name cannot contain HTML tags or scripts."
    if len(clean) > 60 or not NAME_PATTERN.fullmatch(clean):
        return None, "Enter the crop name using letters only."
    return clean, ""


# ---------------- profile and notifications ----------------

def get_profile(conn, user_id=1):
    rows = query_all(conn, "SELECT * FROM user_profile WHERE id = %s", (user_id,))
    return rows[0] if rows else None


def profile_json(profile, include_csrf=False):
    if profile is None:
        profile = {
            "full_name": "", "username": "", "email": "", "email_verified": 0,
            "email_verified_at": None, "email_pending": "", "phone": "",
            "country": "IN", "state": "", "city": "", "location": "",
            "crop": "Indian spinach", "notify_app": 0, "notify_sms": 0,
            "notify_email": 0, "sms_consent": 0, "onboarded": 0,
        }
    verified_at = profile.get("email_verified_at")
    if isinstance(verified_at, datetime):
        verified_at = verified_at.isoformat()
    payload = {
        "full_name": profile.get("full_name") or "",
        "username": profile.get("username") or "",
        "email": profile.get("email") or "",
        "email_verified": bool(profile.get("email_verified")),
        "email_verified_at": verified_at,
        "email_pending": profile.get("email_pending") or "",
        "phone": profile.get("phone") or "",
        "country": profile.get("country") or "IN",
        "state": profile.get("state") or "",
        "city": profile.get("city") or profile.get("location") or "",
        "location": profile.get("location") or profile.get("city") or "",
        "crop": profile.get("crop") or "",
        "notify_app": bool(profile.get("notify_app")),
        "notify_sms": bool(profile.get("notify_sms")),
        "notify_email": bool(profile.get("notify_email")),
        "sms_consent": bool(profile.get("sms_consent")),
        "onboarded": bool(profile.get("onboarded")),
    }
    if include_csrf:
        payload["csrf_token"] = get_csrf_token()
    return payload


def send_verification_email(to_address, token):
    base_url = os.getenv("APP_BASE_URL", request.host_url.rstrip("/"))
    verify_url = f"{base_url}/api/profile/email/verify?token={token}"
    subject = "Verify your HydroSave email address"
    body = (
        "Hello,\n\n"
        "Please verify your email address for your HydroSave profile by opening this link:\n\n"
        f"{verify_url}\n\n"
        f"This link expires in {EMAIL_VERIFY_TTL_MINUTES} minutes.\n"
        "If you did not request this change, you can safely ignore this email."
    )
    return send_email(to_address, subject, body)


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
    return jsonify(get_countries_list())


@app.route("/api/states")
def get_states():
    country = request.args.get("country", "").strip().upper()
    if country not in phonenumbers.SUPPORTED_REGIONS:
        return jsonify({"error": "Please select a valid country."}), 400
    return jsonify(get_states_for_country(country))


@app.route("/api/profile/check-username")
def check_username_availability():
    owner_id, auth_error = authorize_profile_access()
    if auth_error:
        return auth_error
    raw = request.args.get("username", "")
    username, problem = check_username(raw)
    if problem:
        return jsonify({"valid": False, "available": False, "error": problem})
    if not username:
        return jsonify({"valid": False, "available": False, "error": "Username is required."})

    try:
        conn = get_connection()
        try:
            taken = query_all(
                conn,
                "SELECT id FROM user_profile WHERE LOWER(username) = LOWER(%s) AND id <> %s LIMIT 1",
                (username, owner_id))
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"valid": False, "available": False, "error": "Could not check username right now."}), 500

    if taken:
        return jsonify({"valid": False, "available": False, "error": "This username is already taken."})
    return jsonify({"valid": True, "available": True, "username": username, "error": ""})


@app.route("/api/profile/check-email")
def check_email_availability():
    owner_id, auth_error = authorize_profile_access()
    if auth_error:
        return auth_error
    raw = request.args.get("email", "")
    normalized, suggested_domain, suggested_email, problem = check_email(raw)
    if suggested_domain:
        return jsonify({
            "valid": False,
            "available": False,
            "error": problem,
            "suggestion": problem,
            "suggested_domain": suggested_domain,
            "suggested_email": suggested_email,
        })
    if problem:
        return jsonify({"valid": False, "available": False, "error": problem})
    if not normalized:
        return jsonify({"valid": False, "available": False, "error": "Please enter a valid email address."})

    try:
        conn = get_connection()
        try:
            taken = query_all(
                conn,
                "SELECT id FROM user_profile WHERE LOWER(email) = LOWER(%s) AND id <> %s LIMIT 1",
                (normalized, owner_id))
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"valid": False, "available": False, "error": "Could not check email right now."}), 500

    if taken:
        return jsonify({"valid": False, "available": False, "error": "This email address is already registered."})
    return jsonify({
        "valid": True,
        "available": True,
        "email": normalized,
        "error": "",
        "note": "Syntax and domain look valid. Verification email is required to confirm mailbox ownership."
    })


@app.route("/api/profile/validate-phone")
def validate_phone_endpoint():
    _, auth_error = authorize_profile_access()
    if auth_error:
        return auth_error
    raw = request.args.get("phone", "")
    country = request.args.get("country", "").strip().upper()
    if not raw.strip():
        return jsonify({"valid": False, "e164": "", "error": "Phone number is empty."})
    e164, problem = check_phone(raw, country)
    if problem:
        return jsonify({"valid": False, "e164": "", "error": problem})
    return jsonify({"valid": True, "e164": e164, "error": ""})


@app.route("/api/profile")
def read_profile():
    owner_id, auth_error = authorize_profile_access()
    if auth_error:
        return auth_error
    try:
        conn = get_connection()
        try:
            profile = get_profile(conn, owner_id)
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"error": "Could not load profile right now."}), 500
    return jsonify(profile_json(profile, include_csrf=True))


@app.route("/api/profile/<int:target_id>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def profile_by_id_guard(target_id):
    owner_id, auth_error = authorize_profile_access(requested_id=target_id)
    if auth_error:
        return auth_error
    if request.method == "GET":
        return read_profile()
    return jsonify({"error": "Method not allowed. Use /api/profile."}), 405


@app.route("/api/profile", methods=["POST"])
def save_profile():
    data = request.get_json(silent=True) or {}
    owner_id, auth_error = authorize_profile_access(data=data)
    if auth_error:
        return auth_error
    csrf_error = require_csrf(data)
    if csrf_error:
        return csrf_error

    def bad(field, message, status=400, extra=None):
        body = {"error": message, "field": field}
        if extra:
            body.update(extra)
        return jsonify(body), status

    full_name_raw = data.get("full_name", "")
    username_raw = data.get("username", "")
    email_raw = data.get("email", "")
    phone_raw = data.get("phone", "")
    country_raw = data.get("country", "")
    state_raw = data.get("state", "")
    city_raw = data.get("city", data.get("location", ""))
    crop_raw = data.get("crop", "")

    if not isinstance(country_raw, str):
        return bad("country", "Choose your country from the list.")
    country = country_raw.strip().upper()
    if country not in phonenumbers.SUPPORTED_REGIONS:
        return bad("country", "Choose your country from the list.")

    full_name, problem = check_full_name(full_name_raw)
    if problem:
        return bad("full_name", problem)

    username, problem = check_username(username_raw)
    if problem:
        return bad("username", problem)

    email, suggested_domain, suggested_email, problem = check_email(email_raw)
    if suggested_domain:
        return bad("email", problem, 400, {
            "suggestion": problem,
            "suggested_domain": suggested_domain,
            "suggested_email": suggested_email,
        })
    if problem:
        return bad("email", problem)

    phone, problem = check_phone(phone_raw, country)
    if problem:
        return bad("phone", problem)

    state, problem = check_state(state_raw, country)
    if problem:
        return bad("state", problem)

    city, problem = check_city(city_raw)
    if problem:
        return bad("city", problem)

    crop, problem = check_crop(crop_raw)
    if problem:
        return bad("crop", problem)

    verification_status = None
    email_pending = ""
    raw_token = None
    try:
        conn = get_connection()
        try:
            current = get_profile(conn, owner_id)
            current_email = (current.get("email") or "").lower() if current else ""
            current_verified = bool(current.get("email_verified")) if current else False

            if username:
                taken_user = query_all(
                    conn,
                    "SELECT id FROM user_profile WHERE LOWER(username) = LOWER(%s) AND id <> %s LIMIT 1",
                    (username, owner_id))
                if taken_user:
                    return bad("username", "This username is already taken.", 409)

            if email:
                taken_email = query_all(
                    conn,
                    "SELECT id FROM user_profile WHERE LOWER(email) = LOWER(%s) AND id <> %s LIMIT 1",
                    (email, owner_id))
                if taken_email:
                    return bad("email", "This email address is already registered.", 409)

            # Determine email verification state: NEVER mark as verified from syntax/MX alone.
            email_to_store = email or None
            username_to_store = username or None
            location_display = ", ".join(p for p in (city, state) if p)

            email_changed = (email.lower() != current_email)
            token_hash = None
            expires_at = None
            if email and (email_changed or not current_verified):
                email_pending = email
                raw_token = secrets.token_urlsafe(32)
                token_hash = hash_token(raw_token)
                expires_at = (datetime.now(timezone.utc) + timedelta(minutes=EMAIL_VERIFY_TTL_MINUTES)).replace(tzinfo=None)
                email_verified_val = 0
                email_verified_at_val = None
            elif not email:
                email_pending = ""
                email_verified_val = 0
                email_verified_at_val = None
            else:
                email_pending = current.get("email_pending") or ""
                email_verified_val = 1
                email_verified_at_val = current.get("email_verified_at")
                token_hash = current.get("email_verify_token_hash")
                expires_at = current.get("email_verify_expires_at")

            cursor = conn.cursor()
            cursor.execute(
                "UPDATE user_profile SET full_name = %s, username = %s, email = %s, "
                "email_verified = %s, email_verified_at = %s, email_pending = %s, "
                "email_verify_token_hash = %s, email_verify_expires_at = %s, "
                "phone = %s, country = %s, state = %s, city = %s, location = %s, crop = %s "
                "WHERE id = %s",
                (full_name, username_to_store, email_to_store,
                 email_verified_val, email_verified_at_val, email_pending,
                 token_hash, expires_at,
                 phone, country, state, city, location_display, crop, owner_id))
            # removing an email or phone also switches off the alerts that use it
            if not email:
                cursor.execute(
                    "UPDATE user_profile SET notify_email = 0 WHERE id = %s", (owner_id,))
            if not phone:
                cursor.execute(
                    "UPDATE user_profile SET notify_sms = 0, sms_consent = 0 WHERE id = %s",
                    (owner_id,))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.IntegrityError:
        return jsonify({"error": "That username or email address is already registered."}), 409
    except mysql.connector.Error:
        return jsonify({"error": "Could not save profile right now. Please try again."}), 500

    if raw_token and email_pending:
        verification_status = send_verification_email(email_pending, raw_token)

    return jsonify({
        "saved": True,
        "email_verification_sent": verification_status == "sent",
        "email_verification_status": verification_status,
        "email_verified": bool(email and not raw_token and current_verified),
    })


@app.route("/api/profile/email/request-verification", methods=["POST"])
def request_email_verification():
    data = request.get_json(silent=True) or {}
    owner_id, auth_error = authorize_profile_access(data=data)
    if auth_error:
        return auth_error
    csrf_error = require_csrf(data)
    if csrf_error:
        return csrf_error

    try:
        conn = get_connection()
        try:
            profile = get_profile(conn, owner_id)
            target_email = ((profile.get("email_pending") or profile.get("email") or "")
                            if profile else "").strip()
            if not target_email:
                return jsonify({"error": "Save an email address first before requesting verification."}), 400
            if profile.get("email_verified") and not profile.get("email_pending"):
                return jsonify({"sent": False, "message": "This email address is already verified."})

            raw_token = secrets.token_urlsafe(32)
            token_hash = hash_token(raw_token)
            expires_at = (datetime.now(timezone.utc) + timedelta(minutes=EMAIL_VERIFY_TTL_MINUTES)).replace(tzinfo=None)
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE user_profile SET email_pending = %s, email_verify_token_hash = %s, "
                "email_verify_expires_at = %s WHERE id = %s",
                (target_email, token_hash, expires_at, owner_id))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"error": "Could not send verification email right now."}), 500

    status = send_verification_email(target_email, raw_token)
    if status == "sent":
        return jsonify({"sent": True, "message": "Verification link sent. Check your inbox."})
    if status == "not configured":
        return jsonify({
            "sent": False,
            "message": "Verification link generated, but SMTP mail is not configured on the server yet."
        })
    return jsonify({"sent": False, "message": "Could not deliver verification email. Please check SMTP settings."}), 502


@app.route("/api/profile/email/verify")
def verify_email_token():
    raw_token = request.args.get("token", "").strip()

    def render_page(title, message, status_code=200):
        safe_title = html_lib.escape(title)
        safe_msg = html_lib.escape(message)
        body = (
            "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{safe_title} - HydroSave</title></head>"
            "<body style='font-family:system-ui,sans-serif;background:#E8EEE1;color:#1E4A2B;"
            "padding:40px 20px;text-align:center'>"
            f"<div style='max-width:460px;margin:0 auto;background:#F3F4EB;padding:28px;"
            f"border-radius:20px'><h1>{safe_title}</h1><p>{safe_msg}</p>"
            "<a href='/#profile' style='color:#28512D;font-weight:700'>Return to HydroSave profile</a>"
            "</div></body></html>"
        )
        return make_response(body, status_code)

    if not raw_token or len(raw_token) > 128:
        return render_page("Invalid link", "The verification link is invalid or incomplete.", 400)

    provided_hash = hash_token(raw_token)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        conn = get_connection()
        try:
            rows = query_all(
                conn,
                "SELECT id, email, email_pending, email_verify_token_hash, email_verify_expires_at "
                "FROM user_profile WHERE email_verify_token_hash = %s LIMIT 1",
                (provided_hash,))
            if not rows:
                return render_page("Invalid link", "This verification link is invalid or has already been used.", 400)
            row = rows[0]
            stored_hash = row.get("email_verify_token_hash") or ""
            if not hmac.compare_digest(stored_hash, provided_hash):
                return render_page("Invalid link", "This verification link is invalid.", 400)
            expires_at = row.get("email_verify_expires_at")
            if not expires_at or expires_at < now_utc:
                return render_page("Link expired", "This verification link has expired. Request a new one from your profile.", 400)

            verified_email = row.get("email_pending") or row.get("email")
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE user_profile SET email = %s, email_verified = 1, "
                "email_verified_at = NOW(), email_pending = '', "
                "email_verify_token_hash = NULL, email_verify_expires_at = NULL "
                "WHERE id = %s",
                (verified_email, row["id"]))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.Error:
        return render_page("Verification error", "Could not verify email right now. Please try again later.", 500)

    return render_page("Email verified", "Your email address has been verified successfully.")


@app.route("/api/profile/notifications", methods=["POST"])
def save_notification_settings():
    data = request.get_json(silent=True) or {}
    owner_id, auth_error = authorize_profile_access(data=data)
    if auth_error:
        return auth_error
    csrf_error = require_csrf(data)
    if csrf_error:
        return csrf_error

    notify_app = 1 if data.get("notify_app") else 0
    notify_sms = 1 if data.get("notify_sms") else 0
    notify_email = 1 if data.get("notify_email") else 0
    sms_consent = 1 if data.get("sms_consent") else 0

    try:
        conn = get_connection()
        try:
            profile = get_profile(conn, owner_id)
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
                "notify_email = %s, sms_consent = %s WHERE id = %s",
                (notify_app, notify_sms, notify_email, sms_consent, owner_id))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"error": "Could not save notification settings right now."}), 500
    return jsonify({"saved": True})


@app.route("/api/profile/onboarded", methods=["POST"])
def mark_onboarded():
    data = request.get_json(silent=True) or {}
    owner_id, auth_error = authorize_profile_access(data=data)
    if auth_error:
        return auth_error
    csrf_error = require_csrf(data)
    if csrf_error:
        return csrf_error

    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("UPDATE user_profile SET onboarded = 1 WHERE id = %s", (owner_id,))
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except mysql.connector.Error:
        return jsonify({"error": "Could not update onboarding status."}), 500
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