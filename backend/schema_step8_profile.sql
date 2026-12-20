USE hydrosave;

-- Preserve existing profile row and upgrade schema for professional profile management.
-- Safe to run once after schema_step6.sql and schema_step7.sql.

ALTER TABLE user_profile
    MODIFY COLUMN email VARCHAR(150) NULL DEFAULT NULL,
    ADD COLUMN username VARCHAR(30) NULL DEFAULT NULL AFTER full_name,
    ADD COLUMN state VARCHAR(100) NOT NULL DEFAULT '' AFTER country,
    ADD COLUMN city VARCHAR(100) NOT NULL DEFAULT '' AFTER state,
    ADD COLUMN email_verified TINYINT(1) NOT NULL DEFAULT 0 AFTER email,
    ADD COLUMN email_verified_at TIMESTAMP NULL DEFAULT NULL AFTER email_verified,
    ADD COLUMN email_pending VARCHAR(150) NOT NULL DEFAULT '' AFTER email_verified_at,
    ADD COLUMN email_verify_token_hash VARCHAR(64) NULL DEFAULT NULL AFTER email_pending,
    ADD COLUMN email_verify_expires_at TIMESTAMP NULL DEFAULT NULL AFTER email_verify_token_hash;

-- Normalize empty emails to NULL so UNIQUE index permits multiple unset emails
-- while strictly rejecting duplicate real addresses at the database level.
UPDATE user_profile SET email = NULL WHERE email = '';
UPDATE user_profile SET username = NULL WHERE username = '';

-- Backfill legacy single-field location into city when city is still empty.
UPDATE user_profile SET city = location WHERE city = '' AND location <> '';

ALTER TABLE user_profile
    ADD UNIQUE KEY uq_user_profile_username (username),
    ADD UNIQUE KEY uq_user_profile_email (email);
