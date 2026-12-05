USE hydrosave;

CREATE TABLE IF NOT EXISTS thresholds (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    device_id   VARCHAR(50) NOT NULL,
    sensor_key  VARCHAR(30) NOT NULL,
    min_value   FLOAT NOT NULL,
    max_value   FLOAT NOT NULL,
    UNIQUE KEY uq_device_sensor (device_id, sensor_key)
);

CREATE TABLE IF NOT EXISTS alerts (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    device_id      VARCHAR(50) NOT NULL,
    sensor_key     VARCHAR(30) NOT NULL,
    kind           VARCHAR(10) NOT NULL,
    reading_value  FLOAT,
    message        VARCHAR(200),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_at    TIMESTAMP NULL,
    INDEX idx_alert_open (device_id, sensor_key, resolved_at)
);

INSERT IGNORE INTO thresholds (device_id, sensor_key, min_value, max_value) VALUES
    ('hydrosave-01', 'water_level_pct', 30, 100),
    ('hydrosave-01', 'ph',              5.5, 6.5),
    ('hydrosave-01', 'ec',              1.8, 2.3),
    ('hydrosave-01', 'water_temp_c',    18,  26),
    ('hydrosave-01', 'air_temp_c',      18,  32),
    ('hydrosave-01', 'humidity_pct',    50,  80);