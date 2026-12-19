USE hydrosave;

ALTER TABLE user_profile ADD COLUMN country VARCHAR(2) NOT NULL DEFAULT 'IN';
ALTER TABLE user_profile ADD COLUMN onboarded TINYINT(1) NOT NULL DEFAULT 0;

-- clear the details saved earlier without checks, so you enter them again properly
UPDATE user_profile SET phone = '', email = '', notify_sms = 0,
    notify_email = 0, sms_consent = 0 WHERE id = 1;