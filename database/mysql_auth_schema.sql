-- ============================================================================
-- APDASETU Authentication Schema (MySQL 8.0+ / InnoDB / utf8mb4)
-- Matches SQLAlchemy ORM models (`backend/auth_models.py`) and Alembic 0001.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS `apdasetu`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `apdasetu`;

-- 1. users
CREATE TABLE IF NOT EXISTS `users` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `full_name` VARCHAR(150) NOT NULL,
  `email` VARCHAR(255) NOT NULL,
  `mobile_number` VARCHAR(30) NULL,
  `password_hash` VARCHAR(255) NULL,
  `role` VARCHAR(30) NOT NULL DEFAULT 'CITIZEN',
  `auth_provider` VARCHAR(30) NOT NULL DEFAULT 'email',
  `is_email_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `last_login_at` DATETIME NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_users_email` (`email`),
  KEY `ix_users_mobile_number` (`mobile_number`),
  KEY `ix_users_email_active` (`email`, `is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. user_profiles
CREATE TABLE IF NOT EXISTS `user_profiles` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `user_id` BIGINT NOT NULL,
  `display_name` VARCHAR(150) NOT NULL,
  `avatar_url` TEXT NULL,
  `preferred_language` VARCHAR(20) NOT NULL DEFAULT 'hinglish',
  `city` VARCHAR(120) NULL,
  `state` VARCHAR(120) NULL,
  `emergency_contact_name` VARCHAR(150) NULL,
  `emergency_contact_phone` VARCHAR(30) NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_profiles_user_id` (`user_id`),
  CONSTRAINT `fk_user_profiles_user_id`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. google_accounts
CREATE TABLE IF NOT EXISTS `google_accounts` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `user_id` BIGINT NOT NULL,
  `google_sub` VARCHAR(128) NOT NULL,
  `email` VARCHAR(255) NOT NULL,
  `email_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `name` VARCHAR(150) NULL,
  `picture_url` TEXT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_google_accounts_sub` (`google_sub`),
  KEY `ix_google_accounts_user_id` (`user_id`),
  KEY `ix_google_accounts_email` (`email`),
  KEY `ix_google_accounts_user_email` (`user_id`, `email`),
  CONSTRAINT `fk_google_accounts_user_id`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. user_sessions
CREATE TABLE IF NOT EXISTS `user_sessions` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `user_id` BIGINT NOT NULL,
  `jti` VARCHAR(64) NOT NULL,
  `refresh_token_hash` VARCHAR(64) NOT NULL,
  `user_agent` VARCHAR(512) NULL,
  `ip_address` VARCHAR(64) NULL,
  `device_type` VARCHAR(40) NOT NULL DEFAULT 'web',
  `is_revoked` TINYINT(1) NOT NULL DEFAULT 0,
  `expires_at` DATETIME NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `last_used_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_sessions_jti` (`jti`),
  KEY `ix_user_sessions_user_id` (`user_id`),
  KEY `ix_user_sessions_refresh_hash` (`refresh_token_hash`),
  KEY `ix_user_sessions_expires_at` (`expires_at`),
  KEY `ix_user_sessions_user_revoked` (`user_id`, `is_revoked`),
  CONSTRAINT `fk_user_sessions_user_id`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. email_verification_tokens
CREATE TABLE IF NOT EXISTS `email_verification_tokens` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `user_id` BIGINT NOT NULL,
  `token_hash` VARCHAR(64) NOT NULL,
  `expires_at` DATETIME NOT NULL,
  `used_at` DATETIME NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_email_verif_token_hash` (`token_hash`),
  KEY `ix_email_verif_user_id` (`user_id`),
  KEY `ix_email_verif_expires_at` (`expires_at`),
  KEY `ix_email_verif_user_expires` (`user_id`, `expires_at`),
  CONSTRAINT `fk_email_verif_user_id`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. password_reset_tokens
CREATE TABLE IF NOT EXISTS `password_reset_tokens` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `user_id` BIGINT NOT NULL,
  `token_hash` VARCHAR(64) NOT NULL,
  `expires_at` DATETIME NOT NULL,
  `used_at` DATETIME NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_pwd_reset_token_hash` (`token_hash`),
  KEY `ix_pwd_reset_user_id` (`user_id`),
  KEY `ix_pwd_reset_expires_at` (`expires_at`),
  KEY `ix_pwd_reset_user_expires` (`user_id`, `expires_at`),
  CONSTRAINT `fk_pwd_reset_user_id`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
