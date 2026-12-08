USE hydrosave;

UPDATE thresholds SET min_value = 30
    WHERE device_id = 'hydrosave-01' AND sensor_key = 'water_level_pct';

CREATE TABLE IF NOT EXISTS water_usage_settings (
    device_id      VARCHAR(50) PRIMARY KEY,
    initial_fill_l FLOAT NOT NULL DEFAULT 10,
    started_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT IGNORE INTO water_usage_settings (device_id) VALUES ('hydrosave-01');