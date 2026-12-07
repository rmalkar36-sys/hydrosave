USE hydrosave;

CREATE TABLE IF NOT EXISTS pumps (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    device_id  VARCHAR(50) NOT NULL,
    pump_key   VARCHAR(20) NOT NULL,
    mode       VARCHAR(10) NOT NULL DEFAULT 'auto',
    is_on      TINYINT(1)  NOT NULL DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_pump (device_id, pump_key)
);

CREATE TABLE IF NOT EXISTS pump_log (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    device_id  VARCHAR(50) NOT NULL,
    pump_key   VARCHAR(20) NOT NULL,
    action     VARCHAR(10) NOT NULL,
    reason     VARCHAR(150),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT IGNORE INTO pumps (device_id, pump_key) VALUES ('hydrosave-01', 'water');