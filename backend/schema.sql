CREATE DATABASE IF NOT EXISTS hydrosave;
USE hydrosave;

CREATE TABLE IF NOT EXISTS readings (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    device_id       VARCHAR(50) NOT NULL,
    water_level_pct FLOAT,
    ph              FLOAT,
    ec              FLOAT,
    water_temp_c    FLOAT,
    air_temp_c      FLOAT,
    humidity_pct    FLOAT,
    flow_l          FLOAT,
    recorded_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_device_time (device_id, recorded_at)
);