-- ============================================================
-- SmartCare – Online Hospital Appointment & Live Queue Tracking
-- Database: smartcare
-- MySQL port: 3307
-- ============================================================
-- HOW TO IMPORT SAFELY (Windows):
--   1. Open Command Prompt
--   2. cd to your project folder
--   3. Run: mysql -u root -P 3307 -p < database/smartcare.sql
--   4. Enter your MySQL password when prompted
-- ============================================================

-- Create database (only if it does not already exist)
CREATE DATABASE IF NOT EXISTS smartcare
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE smartcare;

-- ============================================================
-- TABLE: patient
-- ============================================================
CREATE TABLE IF NOT EXISTS patient (
    patient_id          INT          NOT NULL AUTO_INCREMENT,
    name                VARCHAR(100) NOT NULL,
    email               VARCHAR(150) NOT NULL,
    phone               VARCHAR(15)  NOT NULL,
    password            VARCHAR(255) NOT NULL,
    address             TEXT,
    dob                 DATE,
    gender              ENUM('Male','Female','Other') DEFAULT NULL,
    reset_token         VARCHAR(255) DEFAULT NULL,
    reset_token_expiry  DATETIME     DEFAULT NULL,
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (patient_id),
    UNIQUE KEY uq_patient_email (email),
    KEY idx_patient_reset_token (reset_token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: admin
-- ============================================================
CREATE TABLE IF NOT EXISTS admin (
    admin_id     INT          NOT NULL AUTO_INCREMENT,
    username     VARCHAR(50)  NOT NULL,
    password     VARCHAR(255) NOT NULL,
    created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (admin_id),
    UNIQUE KEY uq_admin_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: hospital
-- ============================================================
CREATE TABLE IF NOT EXISTS hospital (
    hospital_id  INT          NOT NULL AUTO_INCREMENT,
    name         VARCHAR(150) NOT NULL,
    address      TEXT         NOT NULL,
    city         VARCHAR(100) NOT NULL,
    phone        VARCHAR(15),
    email        VARCHAR(150),
    description  TEXT,
    created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (hospital_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: department
-- ============================================================
CREATE TABLE IF NOT EXISTS department (
    department_id   INT          NOT NULL AUTO_INCREMENT,
    hospital_id     INT          NOT NULL,
    name            VARCHAR(100) NOT NULL,
    description     TEXT,
    PRIMARY KEY (department_id),
    CONSTRAINT fk_dept_hospital
        FOREIGN KEY (hospital_id) REFERENCES hospital(hospital_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: doctor
-- ============================================================
CREATE TABLE IF NOT EXISTS doctor (
    doctor_id           INT          NOT NULL AUTO_INCREMENT,
    hospital_id         INT          NOT NULL,
    department_id       INT          NOT NULL,
    name                VARCHAR(100) NOT NULL,
    specialization      VARCHAR(150) NOT NULL,
    phone               VARCHAR(15),
    availability        VARCHAR(255) COMMENT 'e.g. Mon,Wed,Fri',
    is_available        TINYINT(1)   NOT NULL DEFAULT 1 COMMENT '1=Available, 0=Unavailable',
    consultation_start  TIME         NOT NULL COMMENT 'e.g. 09:00:00',
    consultation_end    TIME         NOT NULL COMMENT 'e.g. 17:00:00',
    slot_duration       INT          NOT NULL DEFAULT 20 COMMENT 'minutes per slot',
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (doctor_id),
    CONSTRAINT fk_doctor_hospital
        FOREIGN KEY (hospital_id) REFERENCES hospital(hospital_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_doctor_department
        FOREIGN KEY (department_id) REFERENCES department(department_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: appointment
-- ============================================================
CREATE TABLE IF NOT EXISTS appointment (
    appointment_id    INT          NOT NULL AUTO_INCREMENT,
    patient_id        INT          NOT NULL,
    hospital_id       INT          NOT NULL,
    doctor_id         INT          NOT NULL,
    appointment_date  DATE         NOT NULL,
    appointment_time  TIME         NOT NULL,
    reason            TEXT,
    status            ENUM('Scheduled','Completed','Cancelled') NOT NULL DEFAULT 'Scheduled',
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (appointment_id),
    CONSTRAINT fk_appt_patient
        FOREIGN KEY (patient_id) REFERENCES patient(patient_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_appt_hospital
        FOREIGN KEY (hospital_id) REFERENCES hospital(hospital_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_appt_doctor
        FOREIGN KEY (doctor_id) REFERENCES doctor(doctor_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    -- Prevent a patient from booking the same doctor at the same date/time twice (when active)
    UNIQUE KEY uq_appt_slot (doctor_id, appointment_date, appointment_time, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: token
-- ============================================================
CREATE TABLE IF NOT EXISTS token (
    token_id        INT      NOT NULL AUTO_INCREMENT,
    appointment_id  INT      NOT NULL,
    token_number    INT      NOT NULL,
    token_date      DATE     NOT NULL,
    status          ENUM('Waiting','Serving','Completed','Cancelled') NOT NULL DEFAULT 'Waiting',
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (token_id),
    UNIQUE KEY uq_token_appointment (appointment_id),
    CONSTRAINT fk_token_appointment
        FOREIGN KEY (appointment_id) REFERENCES appointment(appointment_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: queue
-- ============================================================
CREATE TABLE IF NOT EXISTS queue (
    queue_id      INT      NOT NULL AUTO_INCREMENT,
    token_id      INT      NOT NULL,
    doctor_id     INT      NOT NULL,
    queue_date    DATE     NOT NULL,
    queue_status  ENUM('Waiting','Serving','Completed','Cancelled') NOT NULL DEFAULT 'Waiting',
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (queue_id),
    UNIQUE KEY uq_queue_token (token_id),
    CONSTRAINT fk_queue_token
        FOREIGN KEY (token_id) REFERENCES token(token_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_queue_doctor
        FOREIGN KEY (doctor_id) REFERENCES doctor(doctor_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- TABLE: feedback
-- ============================================================
CREATE TABLE IF NOT EXISTS feedback (
    feedback_id     INT      NOT NULL AUTO_INCREMENT,
    patient_id      INT      NOT NULL,
    hospital_id     INT      NOT NULL,
    appointment_id  INT      NOT NULL,
    rating          TINYINT  NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comments        TEXT,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (feedback_id),
    UNIQUE KEY uq_feedback_appointment (appointment_id),
    CONSTRAINT fk_feedback_patient
        FOREIGN KEY (patient_id) REFERENCES patient(patient_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_feedback_hospital
        FOREIGN KEY (hospital_id) REFERENCES hospital(hospital_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_feedback_appointment
        FOREIGN KEY (appointment_id) REFERENCES appointment(appointment_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================

-- ============================================================
-- Smartcare - INDEXES for common query patterns
-- ============================================================
CREATE INDEX idx_appt_patient ON appointment(patient_id);
CREATE INDEX idx_appt_doctor ON appointment(doctor_id);
CREATE INDEX idx_appt_date ON appointment(appointment_date);
CREATE INDEX idx_appt_hosp_date ON appointment(hospital_id, appointment_date);
CREATE INDEX idx_token_date ON token(token_date);
CREATE INDEX idx_queue_date ON queue(queue_date);
CREATE INDEX idx_queue_doctor ON queue(doctor_id);
CREATE INDEX idx_dept_hospital ON department(hospital_id);
CREATE INDEX idx_doctor_hosp ON doctor(hospital_id);
CREATE INDEX idx_doctor_dept ON doctor(department_id);

-- ============================================================
-- SAMPLE DATA
-- ============================================================

-- Hospitals
INSERT INTO hospital (name, address, city, phone, email, description) VALUES
('City General Hospital',  '12 MG Road, Bandra',     'Mumbai',    '022-11223344', 'info@citygeneral.in',  'A leading multi-specialty hospital providing world-class healthcare.'),
('Apollo Wellness Centre', '45 Park Street',          'Kolkata',   '033-55667788', 'apollo@wellness.in',   'State-of-the-art wellness and diagnostic centre with experienced specialists.'),
('Sunrise Medical Center', '78 Nehru Nagar, Sector 4','Delhi',     '011-99887766', 'sunrise@medical.in',   'Comprehensive healthcare with advanced technology and compassionate care.'),
('Green Valley Hospital',  '23 Ring Road',            'Bangalore', '080-44332211', 'info@greenvalley.in',  'Multi-specialty hospital focused on affordable quality healthcare.');

-- Departments
INSERT INTO department (hospital_id, name, description) VALUES
(1, 'Cardiology',      'Heart and cardiovascular care with expert cardiologists.'),
(1, 'Neurology',       'Diagnosis and treatment of nervous system disorders.'),
(1, 'Orthopedics',     'Bone, joint, and musculoskeletal treatments.'),
(2, 'Dermatology',     'Skin, hair, and nail disease treatments.'),
(2, 'Gastroenterology','Digestive system diseases and disorders.'),
(3, 'Pediatrics',      'Healthcare for infants, children, and adolescents.'),
(3, 'Ophthalmology',   'Eye care, vision correction, and surgery.'),
(4, 'General Medicine','Primary care and treatment of common illnesses.'),
(4, 'Gynecology',      'Women health, obstetrics, and reproductive care.');

-- Doctors
INSERT INTO doctor (hospital_id, department_id, name, specialization, phone, availability, consultation_start, consultation_end, slot_duration) VALUES
(1, 1, 'Dr. Ramesh Kumar',   'Cardiologist',           '9876543210', 'Mon,Wed,Fri', '09:00:00', '13:00:00', 20),
(1, 2, 'Dr. Sunita Sharma',  'Neurologist',            '9876543211', 'Tue,Thu',     '10:00:00', '14:00:00', 30),
(1, 3, 'Dr. Anil Gupta',     'Orthopedic Surgeon',     '9876543212', 'Mon,Wed,Sat', '14:00:00', '18:00:00', 25),
(2, 4, 'Dr. Priya Mehta',    'Dermatologist',          '9876543213', 'Mon,Tue,Thu', '09:00:00', '12:00:00', 15),
(2, 5, 'Dr. Vikram Bose',    'Gastroenterologist',     '9876543214', 'Wed,Fri',     '11:00:00', '16:00:00', 30),
(3, 6, 'Dr. Kavita Reddy',   'Pediatrician',           '9876543215', 'Mon,Tue,Wed,Thu,Fri', '08:00:00', '12:00:00', 15),
(3, 7, 'Dr. Suresh Nair',    'Ophthalmologist',        '9876543216', 'Mon,Thu,Sat', '14:00:00', '17:00:00', 20),
(4, 8, 'Dr. Meena Pillai',   'General Physician',      '9876543217', 'Mon,Tue,Wed,Thu,Fri', '09:00:00', '17:00:00', 20),
(4, 9, 'Dr. Ananya Singh',   'Gynecologist',           '9876543218', 'Mon,Wed,Fri', '10:00:00', '14:00:00', 30);

-- NOTE: Admin accounts are created using the setup script (create_admin.py).
-- Passwords are always hashed — never stored in plain text.
-- No sample admin or patient passwords are inserted here.
