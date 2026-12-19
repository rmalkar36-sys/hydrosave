import math
import os
from datetime import datetime, timedelta

import mysql.connector
from dotenv import load_dotenv

load_dotenv()
conn = mysql.connector.connect(
    host=os.getenv("DB_HOST", "localhost"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    database=os.getenv("DB_NAME", "hydrosave"),
)
cursor = conn.cursor()

now = datetime.now().replace(second=0, microsecond=0)
rows = []
for step in range(72 * 6, 0, -1):          # every 10 minutes for 72 hours
    moment = now - timedelta(minutes=10 * step)
    hour = moment.hour + moment.minute / 60
    daily = math.sin((hour - 9) / 24 * 2 * math.pi)    # warmest mid-afternoon
    rows.append((
        "hydrosave-01",
        round(90 - (step % 90) * 0.66, 1),             # level slowly falls, then refills
        round(6.0 + 0.15 * math.sin(step / 15), 2),
        round(2.0 + 0.12 * math.sin(step / 25), 2),
        round(23.5 + 1.5 * daily, 1),
        round(27 + 4 * daily, 1),
        round(62 - 8 * daily, 1),
        0.01,                                           # marker for test rows
        moment,
    ))

cursor.executemany(
    "INSERT INTO readings (device_id, water_level_pct, ph, ec, water_temp_c, "
    "air_temp_c, humidity_pct, flow_l, recorded_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", rows)
conn.commit()

print("Added", len(rows), "test readings.")
conn.close()