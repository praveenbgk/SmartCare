# SmartCare — Online Hospital Appointment & Live Queue Tracking Platform

SmartCare is a web-based hospital appointment booking and live queue tracking platform built with **Python (Flask)** and **MySQL**. It streamlines outpatient visits by letting patients register online, browse hospitals and doctors, book available time slots, receive digital tokens, track their live queue position, and submit feedback—while giving hospital administrators complete management and queue-control tools.

---

## A. Project Overview

In traditional outpatient departments (OPDs), patients often wait in long physical lines without knowing their turn or estimated consultation time. **SmartCare** solves this by providing:

- **Online Patient Access:** Account registration, secure login, profile management, and time-limited password reset tokens.
- **Hospital & Doctor Discovery:** Browse and search hospitals by name/city, view departments, and filter doctors by hospital, department, specialization, and live availability status.
- **Smart Appointment Booking:** Dynamic slot selection based on each doctor's consultation hours and slot duration, preventing past-date bookings and duplicate exact `(doctor, date, time)` bookings while allowing multiple distinct slots on the same date.
- **Digital Tokens & Live Queue Tracking:** Automatic sequential token issuance per booking and a live queue tracker displaying the currently serving token, patients ahead, queue status, and estimated waiting time.
- **Patient Feedback:** Logged-in patients can submit 1–5 star ratings and comments for their completed appointments (one review per appointment).
- **Administrative Control:** Separate admin authentication and full CRUD management for hospitals, departments, doctors (including availability toggle), appointments, live queue progression (enforcing one serving token per hospital per date), and feedback moderation.

---

## B. Core Modules and Team Responsibilities

| # | Module | Responsibilities | Team Member |
|---|---|---|---|
| 1 | **Patient Module** | Registration, Login & Profile | Praveen |
| 2 | **Hospital & Doctor Module** | Hospital, Doctor & Availability | Prajwal |
| 3 | **Appointment Module** | Appointment Booking & Time Slots | Eshwari |
| 4 | **Token & Queue Module** | Digital Token & Live Queue | Shreya |
| 5 | **Notification & Feedback Module** | Notifications & Feedback | Manjamma |
| 6 | **Admin & Integration** | Admin Dashboard, Flask + MySQL Setup & Deployment | Siddharth |

---

## C. Technology Stack

| Layer / Role | Technology |
|---|---|
| **Backend Language** | Python |
| **Web Framework** | Flask (`3.0.3`) |
| **Database** | MySQL |
| **Database Connectivity** | MySQL Connector (`mysql-connector-python 8.4.0`) |
| **Frontend Markup** | HTML5 |
| **Styling** | CSS3 |
| **Templating Engine** | Jinja2 (bundled with Flask) |
| **Security & WSGI Utilities** | Werkzeug (`3.0.3` — password hashing via `pbkdf2:sha256` / Werkzeug helpers) |
| **Environment Configuration** | `python-dotenv` (`1.0.1`) |

*(No client-side JavaScript is used in the application templates.)*

---

## D. Prerequisites

Ensure the following tools are installed before setting up SmartCare locally:

- **Python** (3.x)
- **MySQL Server** (configured to match `DB_PORT` in `.env`; default in `.env.example` and `config.py` is `3307`)
- **Git**
- **VS Code** (recommended editor)

---

## E. Installation and Setup (Windows)

### 1. Clone the Repository

```cmd
git clone https://github.com/Shreya0752/SmartCare.git
cd SmartCare
```

### 2. Create a Virtual Environment

```cmd
python -m venv venv
```

### 3. Activate the Virtual Environment

```cmd
venv\Scripts\activate
```

### 4. Install Dependencies

```cmd
pip install -r requirements.txt
```

### 5. Create and Configure the MySQL Database

Ensure your MySQL Server is running (default port configured in `config.py` and `.env.example` is `3307`). The setup script `database\smartcare.sql` creates the `smartcare` database automatically using `CREATE DATABASE IF NOT EXISTS smartcare`.

### 6. Import the SQL Database Script

Run the following command from the project root folder:

```cmd
mysql -u root -P 3307 -p < database\smartcare.sql
```

Enter your MySQL password when prompted.

Verify that all **9 tables** were created (`admin`, `appointment`, `department`, `doctor`, `feedback`, `hospital`, `patient`, `queue`, `token`):

```cmd
mysql -u root -P 3307 -p smartcare -e "SHOW TABLES;"
```

*(Note: `database\migration.sql` is also included for upgrading older existing SmartCare databases with `is_available`, indexes, and password-reset columns. For a fresh install, `database\smartcare.sql` already contains those columns.)*

### 7. Configure `.env` Using `.env.example`

Copy `.env.example` to `.env`:

```cmd
copy .env.example .env
```

Open `.env` and fill in your local values:

```env
DB_HOST=localhost
DB_PORT=3307
DB_USER=root
DB_PASSWORD=your_mysql_password_here
DB_NAME=smartcare

SECRET_KEY=change_this_to_a_long_random_secret_key_for_production
```

**Additional optional environment variables supported by `config.py`:**

| Variable | Default in `config.py` | Purpose |
|---|---|---|
| `DEBUG` | `True` | Enable/disable Flask debug mode |
| `MAIL_SERVER` | `""` | Optional SMTP host for password reset emails |
| `MAIL_PORT` | `587` | Optional SMTP port |
| `MAIL_USERNAME` | `""` | Optional SMTP username |
| `MAIL_PASSWORD` | `""` | Optional SMTP password |
| `MAIL_USE_TLS` | `True` | Use TLS for SMTP connection |
| `MAIL_DEFAULT_SENDER` | `noreply@smartcare.local` | Sender address for reset emails |

> **Security Note:** Never commit your actual `.env` file, database password, SMTP credentials, or secret key to Git.

### 8. Create the First Admin Account

Sample admin and patient accounts are intentionally omitted from `database\smartcare.sql` so passwords are never stored in plain text. Create your admin account securely using:

```cmd
python create_admin.py
```

---

## F. Project Folder Structure

```text
SmartCare/
├── app.py                               # Flask routes, auth, booking, queue, feedback & admin logic
├── config.py                            # Environment variable loader (DB, Flask, optional SMTP)
├── database.py                          # MySQL connection & parameterized query helpers
├── create_admin.py                      # One-time interactive admin account creation script
├── requirements.txt                     # Python package dependencies
├── .env.example                         # Sample environment configuration (no real secrets)
├── .gitignore                           # Git ignore rules for secrets, venv, cache & backups
├── README.md                            # Project documentation and setup guide
├── SmartCare_Project_Report.docx        # Academic project report document
├── test_booking_validation.py           # Tests for appointment slot validation rules
├── test_feedback_and_password_reset.py  # Tests for feedback & forgot/reset password workflows
├── test_verification.py                 # End-to-end verification tests
├── database/
│   ├── smartcare.sql                    # Complete schema (9 tables, indexes) + sample data
│   └── migration.sql                    # Incremental migration script for older schemas
├── static/
│   └── css/
│       └── style.css                    # Application styles
└── templates/                           # 35 Jinja2 HTML templates (patient, public & admin)
    ├── base.html
    ├── admin_base.html
    ├── index.html
    ├── register.html
    ├── login.html
    ├── forgot_password.html
    ├── reset_password.html
    ├── patient_dashboard.html
    ├── profile.html
    ├── hospitals.html
    ├── hospital_details.html
    ├── doctors.html
    ├── doctor_details.html
    ├── book_appointment.html
    ├── appointment_confirmation.html
    ├── appointments.html
    ├── appointment_history.html
    ├── confirm_cancel.html
    ├── token.html
    ├── queue.html
    ├── feedback.html
    ├── admin_login.html
    ├── admin_dashboard.html
    ├── manage_hospitals.html
    ├── edit_hospital.html
    ├── manage_departments.html
    ├── edit_department.html
    ├── manage_doctors.html
    ├── edit_doctor.html
    ├── manage_appointments.html
    ├── manage_queue.html
    ├── manage_feedback.html
    ├── admin_confirm_delete.html
    ├── 404.html
    └── 500.html
```

---

## G. Running the Application

With your virtual environment activated and MySQL running:

```cmd
python app.py
```

By default, `app.py` runs at:

- **Patient / Public App:** `http://127.0.0.1:5000`
- **Admin Login:** `http://127.0.0.1:5000/admin/login`

---

## H. Database Schema Overview

9 relational MySQL tables (`InnoDB`, `utf8mb4`):

- `patient` — Patient accounts, profile fields, and password reset token/expiry columns
- `admin` — Administrator accounts (created via `create_admin.py`)
- `hospital` — Hospital directory details
- `department` — Departments linked to hospitals
- `doctor` — Doctors linked to hospitals and departments, with consultation hours, slot duration, and availability toggle
- `appointment` — Scheduled, completed, and cancelled appointments with unique slot constraint `uq_appt_slot (doctor_id, appointment_date, appointment_time, status)`
- `token` — Unique digital token numbers generated per appointment
- `queue` — Live queue tracking state (`Waiting`, `Serving`, `Completed`, `Cancelled`)
- `feedback` — Patient ratings (`1–5`) and comments linked to completed appointments

Sample data included in `database\smartcare.sql`:
- **4 hospitals** (Mumbai, Kolkata, Delhi, Bangalore)
- **9 departments**
- **9 doctors** with consultation schedules

---

## I. Security Features

- Password hashing via Werkzeug security helpers
- CSRF token validation on POST forms
- Separate session handling for patients and administrators
- Parameterized SQL queries across `database.py` and `app.py`
- Cryptographic, time-limited, single-use password reset tokens
- `.env` and sensitive backup files excluded via `.gitignore`

---

## J. Verification Scripts

After configuring the database and `.env`, you can run the included test scripts with your virtual environment active:

```cmd
python test_booking_validation.py
python test_feedback_and_password_reset.py
python test_verification.py
```

---

*SmartCare — Online Hospital Appointment & Live Queue Tracking Platform*
