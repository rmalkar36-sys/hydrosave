USE hydrosave;

CREATE TABLE IF NOT EXISTS user_profile (
    id           INT PRIMARY KEY,
    full_name    VARCHAR(100) NOT NULL DEFAULT '',
    email        VARCHAR(150) NOT NULL DEFAULT '',
    phone        VARCHAR(20)  NOT NULL DEFAULT '',
    farm_name    VARCHAR(100) NOT NULL DEFAULT '',
    location     VARCHAR(100) NOT NULL DEFAULT '',
    crop         VARCHAR(60)  NOT NULL DEFAULT 'Indian spinach',
    notify_app   TINYINT(1) NOT NULL DEFAULT 0,
    notify_sms   TINYINT(1) NOT NULL DEFAULT 0,
    notify_email TINYINT(1) NOT NULL DEFAULT 0,
    sms_consent  TINYINT(1) NOT NULL DEFAULT 0,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

INSERT IGNORE INTO user_profile (id) VALUES (1);

CREATE TABLE IF NOT EXISTS notifications (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    device_id  VARCHAR(50) NOT NULL,
    alert_id   INT NULL,
    title      VARCHAR(100) NOT NULL,
    message    VARCHAR(250) NOT NULL,
    channels   VARCHAR(250) NOT NULL DEFAULT '',
    is_read    TINYINT(1) NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_notif_device (device_id, id)
);