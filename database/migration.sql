-- ============================================================
-- SmartCare Migration: Hospital-wise Common Live Queue & Doctor Availability
-- Database: smartcare
-- ============================================================

USE smartcare;

-- 1. Feature B: Add is_available column to doctor table if it doesn't exist
SET @col_exists = 0;
SELECT COUNT(*) INTO @col_exists
FROM information_schema.columns
WHERE table_schema = DATABASE()
  AND table_name = 'doctor'
  AND column_name = 'is_available';

SET @stmt = IF(@col_exists = 0,
    'ALTER TABLE doctor ADD COLUMN is_available TINYINT(1) NOT NULL DEFAULT 1 AFTER availability;',
    'SELECT "Column is_available already exists" AS notice;');
PREPARE run_stmt FROM @stmt;
EXECUTE run_stmt;
DEALLOCATE PREPARE run_stmt;

-- 2. Indexes for fast hospital-wise date-wise token and hourly capacity queries
CREATE INDEX IF NOT EXISTS idx_appt_hosp_date ON appointment(hospital_id, appointment_date);
CREATE INDEX IF NOT EXISTS idx_token_date_num ON token(token_date, token_number);

-- 3. Password Reset: Add reset_token and reset_token_expiry to patient table
SET @reset_col_exists = 0;
SELECT COUNT(*) INTO @reset_col_exists
FROM information_schema.columns
WHERE table_schema = DATABASE()
  AND table_name = 'patient'
  AND column_name = 'reset_token';

SET @reset_stmt = IF(@reset_col_exists = 0,
    'ALTER TABLE patient ADD COLUMN reset_token VARCHAR(255) NULL DEFAULT NULL AFTER gender, ADD COLUMN reset_token_expiry DATETIME NULL DEFAULT NULL AFTER reset_token, ADD INDEX idx_patient_reset_token (reset_token);',
    'SELECT "Reset token columns already exist in patient table" AS notice;');
PREPARE run_reset_stmt FROM @reset_stmt;
EXECUTE run_reset_stmt;
DEALLOCATE PREPARE run_reset_stmt;


