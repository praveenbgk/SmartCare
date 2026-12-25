"""
SmartCare – Online Hospital Appointment & Live Queue Tracking Platform
Main Flask application: routes, authentication, authorization, and business logic.
"""

import os
import secrets
from datetime import datetime, date, timedelta
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, g, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash

import config
import database as db

# ---------------------------------------------------------------------------
# App initialisation
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.secret_key = config.SECRET_KEY

# ---------------------------------------------------------------------------
# CSRF protection (pure-Python, no JS required)
# ---------------------------------------------------------------------------

def generate_csrf_token():
    if '_csrf_token' not in session:
        session['_csrf_token'] = secrets.token_hex(32)
    return session['_csrf_token']

def validate_csrf(token):
    return token and token == session.get('_csrf_token')

app.jinja_env.globals['csrf_token'] = generate_csrf_token


# ---------------------------------------------------------------------------
# Route guards
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'patient_id' not in session:
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'admin_id' not in session:
            flash('Admin login required.', 'warning')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def generate_time_slots(start_time, end_time, duration_minutes):
    """Return list of 'HH:MM' strings between start and end at given interval."""
    slots = []
    current = datetime.strptime(str(start_time), '%H:%M:%S')
    end    = datetime.strptime(str(end_time),   '%H:%M:%S')
    delta  = timedelta(minutes=duration_minutes)
    while current < end:
        slots.append(current.strftime('%H:%M'))
        current += delta
    return slots


def get_booked_slots(doctor_id, appt_date):
    """Return set of 'HH:MM' strings already booked for a doctor on a date (excluding cancelled)."""
    conn = cursor = None
    try:
        conn = db.get_connection()
        rows = db.execute_query(
            conn,
            """SELECT TIME_FORMAT(appointment_time, '%H:%i') AS t
               FROM appointment
               WHERE doctor_id = %s AND appointment_date = %s
                 AND status != 'Cancelled'""",
            (doctor_id, appt_date),
            fetchall=True
        )
        return {r['t'] for r in rows}
    finally:
        db.close_connection(conn, cursor)


def get_hourly_capacity(conn, doctor_id, appt_date):
    """
    Return a dict mapping hour int (0-23) to count of active appointments
    booked for that doctor on appt_date. Cancelled appointments do not count.
    """
    rows = db.execute_query(
        conn,
        """SELECT HOUR(appointment_time) AS slot_hour, COUNT(*) AS booked_count
           FROM appointment
           WHERE doctor_id = %s AND appointment_date = %s
             AND status != 'Cancelled'
           GROUP BY HOUR(appointment_time)""",
        (doctor_id, appt_date),
        fetchall=True
    )
    return {r['slot_hour']: r['booked_count'] for r in rows}


def get_slots_detail(conn, doctor, appt_date_str):
    """
    Compute all time slots for doctor with real-time status:
    - Checks working hours
    - Checks whether slot is in the past (if date is today)
    - Checks if exact slot is already taken
    - Checks if the 1-hour slot window has reached maximum 5 appointments
    """
    all_slots = generate_time_slots(
        doctor['consultation_start'],
        doctor['consultation_end'],
        doctor['slot_duration']
    )
    booked_exact = get_booked_slots(doctor['doctor_id'], appt_date_str)
    hourly_counts = get_hourly_capacity(conn, doctor['doctor_id'], appt_date_str)

    now = datetime.now()
    today_str = date.today().isoformat()
    is_today = (appt_date_str == today_str)

    detailed_slots = []
    for s in all_slots:
        slot_hour = int(s.split(':')[0])
        slot_dt = datetime.strptime(f"{appt_date_str} {s}", "%Y-%m-%d %H:%M")
        is_past = is_today and (slot_dt <= now)
        is_booked = s in booked_exact
        hour_count = hourly_counts.get(slot_hour, 0)
        is_hourly_full = (hour_count >= 5)

        is_available = (not is_past) and (not is_booked) and (not is_hourly_full)

        if is_past:
            status_label = "Past"
        elif is_booked:
            status_label = "Booked"
        elif is_hourly_full:
            status_label = "Full (Max 5/hr)"
        else:
            remaining = 5 - hour_count
            status_label = f"Available ({remaining} left this hr)"

        detailed_slots.append({
            'time': s,
            'is_available': is_available,
            'is_past': is_past,
            'is_booked': is_booked,
            'is_hourly_full': is_hourly_full,
            'status_label': status_label,
            'hour_count': hour_count
        })
    return detailed_slots


def next_hospital_token_number(conn, hospital_id, token_date):
    """
    Return the next sequential token number for a hospital on a given date.
    Shared across all doctors in the same hospital on the same date.
    Uses SELECT ... FOR UPDATE within the active transaction to safely prevent
    duplicate token numbers when multiple users book concurrently.
    Resets daily token sequence for a new date.
    """
    row = db.execute_query(
        conn,
        """SELECT COALESCE(MAX(t.token_number), 0) + 1 AS next_num
           FROM token t
           JOIN appointment a ON t.appointment_id = a.appointment_id
           WHERE a.hospital_id = %s AND t.token_date = %s
           FOR UPDATE""",
        (hospital_id, token_date),
        fetchone=True
    )
    return row['next_num'] if row else 1


def next_token_number(doctor_id, token_date):
    """Backward-compatible helper: finds hospital_id and generates next hospital token."""
    conn = None
    try:
        conn = db.get_connection()
        doc = db.execute_query(conn, "SELECT hospital_id FROM doctor WHERE doctor_id = %s",
                               (doctor_id,), fetchone=True)
        if doc and doc['hospital_id']:
            return next_hospital_token_number(conn, doc['hospital_id'], token_date)
        row = db.execute_query(
            conn,
            """SELECT COALESCE(MAX(t.token_number), 0) + 1 AS next_num
               FROM token t
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.doctor_id = %s AND t.token_date = %s""",
            (doctor_id, token_date),
            fetchone=True
        )
        return row['next_num'] if row else 1
    finally:
        db.close_connection(conn)


# ---------------------------------------------------------------------------
# PUBLIC ROUTES
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    conn = None
    try:
        conn = db.get_connection()
        hospitals = db.execute_query(conn,
            "SELECT * FROM hospital ORDER BY created_at DESC LIMIT 4",
            fetchall=True)
        doctors = db.execute_query(conn,
            """SELECT d.*, h.name AS hospital_name
               FROM doctor d JOIN hospital h ON d.hospital_id = h.hospital_id
               ORDER BY d.created_at DESC LIMIT 6""",
            fetchall=True)
    except Exception as e:
        hospitals, doctors = [], []
        flash('Could not load data. Check your database connection.', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('index.html', hospitals=hospitals, doctors=doctors)


# ---------------------------------------------------------------------------
# PATIENT AUTH
# ---------------------------------------------------------------------------

@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'patient_id' in session:
        return redirect(url_for('patient_dashboard'))

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission. Please try again.', 'danger')
            return redirect(url_for('register'))

        name     = request.form.get('name', '').strip()
        email    = request.form.get('email', '').strip().lower()
        phone    = request.form.get('phone', '').strip()
        password = request.form.get('password', '')
        confirm  = request.form.get('confirm_password', '')
        address  = request.form.get('address', '').strip()
        dob      = request.form.get('dob', '').strip()
        gender   = request.form.get('gender', '').strip()

        # --- Validation ---
        errors = []
        if not name:       errors.append('Name is required.')
        if not email:      errors.append('Email is required.')
        if not phone:      errors.append('Phone number is required.')
        if len(password) < 6:
            errors.append('Password must be at least 6 characters.')
        if password != confirm:
            errors.append('Passwords do not match.')
        if gender not in ('Male', 'Female', 'Other', ''):
            errors.append('Invalid gender selection.')

        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('register.html',
                                   form=request.form)

        conn = None
        try:
            conn = db.get_connection()
            existing = db.execute_query(
                conn, "SELECT patient_id FROM patient WHERE email = %s",
                (email,), fetchone=True)
            if existing:
                flash('An account with this email already exists.', 'danger')
                return render_template('register.html', form=request.form)

            hashed_pw = generate_password_hash(password)
            dob_val   = dob if dob else None
            gender_val = gender if gender else None

            cur = db.execute_query(
                conn,
                """INSERT INTO patient (name, email, phone, password, address, dob, gender)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (name, email, phone, hashed_pw, address, dob_val, gender_val)
            )
            conn.commit()
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))

        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'Registration failed: {str(e)}', 'danger')
        finally:
            db.close_connection(conn)

    return render_template('register.html', form={})


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'patient_id' in session:
        return redirect(url_for('patient_dashboard'))

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('login'))

        email    = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        if not email or not password:
            flash('Email and password are required.', 'danger')
            return render_template('login.html')

        conn = None
        try:
            conn = db.get_connection()
            patient = db.execute_query(
                conn,
                "SELECT * FROM patient WHERE email = %s",
                (email,), fetchone=True)

            if patient and check_password_hash(patient['password'], password):
                session['patient_id'] = patient['patient_id']
                session['patient_name'] = patient['name']
                flash(f"Welcome back, {patient['name']}!", 'success')
                return redirect(url_for('patient_dashboard'))
            else:
                flash('Invalid email or password.', 'danger')
        except Exception as e:
            flash(f'Login error: {str(e)}', 'danger')
        finally:
            db.close_connection(conn)

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out successfully.', 'info')
    return redirect(url_for('index'))


# ---------------------------------------------------------------------------
# PATIENT DASHBOARD & PROFILE
# ---------------------------------------------------------------------------

@app.route('/dashboard')
@login_required
def patient_dashboard():
    pid = session['patient_id']
    conn = None
    today_appt = None
    try:
        conn = db.get_connection()
        patient = db.execute_query(
            conn, "SELECT * FROM patient WHERE patient_id = %s", (pid,), fetchone=True)
        upcoming = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      t.token_id, t.token_number, t.status AS token_status,
                      q.queue_id, q.queue_status
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               LEFT JOIN token t ON t.appointment_id = a.appointment_id
               LEFT JOIN queue q ON q.token_id = t.token_id
               WHERE a.patient_id = %s
                 AND a.status = 'Scheduled'
                 AND a.appointment_date >= CURDATE()
               ORDER BY a.appointment_date, a.appointment_time
               LIMIT 5""",
            (pid,), fetchall=True)
        recent = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               WHERE a.patient_id = %s
               ORDER BY a.appointment_date DESC
               LIMIT 5""",
            (pid,), fetchall=True)

        # Check if patient has an appointment today for live queue quick view
        for appt in upcoming:
            appt_d = appt['appointment_date']
            appt_d_str = appt_d.isoformat() if hasattr(appt_d, 'isoformat') else str(appt_d)
            if appt_d_str == date.today().isoformat():
                today_appt = appt
                break

    except Exception as e:
        patient, upcoming, recent = None, [], []
        flash(f'Error loading dashboard: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('patient_dashboard.html',
                           patient=patient, upcoming=upcoming, recent=recent,
                           today_appt=today_appt)


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    pid = session['patient_id']
    conn = None

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('profile'))

        name    = request.form.get('name', '').strip()
        phone   = request.form.get('phone', '').strip()
        address = request.form.get('address', '').strip()
        dob     = request.form.get('dob', '').strip()
        gender  = request.form.get('gender', '').strip()

        if not name:
            flash('Name is required.', 'danger')
        else:
            try:
                conn = db.get_connection()
                db.execute_query(conn,
                    """UPDATE patient SET name=%s, phone=%s, address=%s, dob=%s, gender=%s
                       WHERE patient_id=%s""",
                    (name, phone, address, dob or None, gender or None, pid),
                    commit=True)
                session['patient_name'] = name
                flash('Profile updated successfully.', 'success')
                return redirect(url_for('profile'))
            except Exception as e:
                if conn:
                    conn.rollback()
                flash(f'Update failed: {str(e)}', 'danger')
            finally:
                db.close_connection(conn)

    try:
        conn = db.get_connection()
        patient = db.execute_query(
            conn, "SELECT * FROM patient WHERE patient_id = %s", (pid,), fetchone=True)
    except Exception as e:
        patient = None
        flash(f'Error loading profile: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('profile.html', patient=patient)


# ---------------------------------------------------------------------------
# HOSPITALS
# ---------------------------------------------------------------------------

@app.route('/hospitals')
def hospitals():
    search = request.args.get('q', '').strip()
    conn = None
    try:
        conn = db.get_connection()
        if search:
            hospital_list = db.execute_query(conn,
                """SELECT * FROM hospital
                   WHERE name LIKE %s OR city LIKE %s
                   ORDER BY name""",
                (f'%{search}%', f'%{search}%'), fetchall=True)
        else:
            hospital_list = db.execute_query(conn,
                "SELECT * FROM hospital ORDER BY name",
                fetchall=True)
    except Exception as e:
        hospital_list = []
        flash(f'Error loading hospitals: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('hospitals.html',
                           hospitals=hospital_list, search=search)


@app.route('/hospitals/<int:hospital_id>')
def hospital_details(hospital_id):
    conn = None
    try:
        conn = db.get_connection()
        hospital = db.execute_query(conn,
            "SELECT * FROM hospital WHERE hospital_id = %s",
            (hospital_id,), fetchone=True)
        if not hospital:
            flash('Hospital not found.', 'danger')
            return redirect(url_for('hospitals'))
        departments = db.execute_query(conn,
            "SELECT * FROM department WHERE hospital_id = %s ORDER BY name",
            (hospital_id,), fetchall=True)
        doctors = db.execute_query(conn,
            """SELECT d.*, dep.name AS dept_name
               FROM doctor d
               JOIN department dep ON d.department_id = dep.department_id
               WHERE d.hospital_id = %s
               ORDER BY d.name""",
            (hospital_id,), fetchall=True)
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('hospitals'))
    finally:
        db.close_connection(conn)
    return render_template('hospital_details.html',
                           hospital=hospital,
                           departments=departments,
                           doctors=doctors)


# ---------------------------------------------------------------------------
# DOCTORS
# ---------------------------------------------------------------------------

@app.route('/doctors')
def doctors():
    search    = request.args.get('q', '').strip()
    hosp_id   = request.args.get('hospital_id', '').strip()
    dept_id   = request.args.get('department_id', '').strip()
    conn = None
    try:
        conn = db.get_connection()
        query = """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
                   FROM doctor d
                   JOIN hospital h    ON d.hospital_id    = h.hospital_id
                   JOIN department dep ON d.department_id = dep.department_id
                   WHERE 1=1"""
        params = []
        if search:
            query += " AND (d.name LIKE %s OR d.specialization LIKE %s)"
            params += [f'%{search}%', f'%{search}%']
        if hosp_id:
            query += " AND d.hospital_id = %s"
            params.append(hosp_id)
        if dept_id:
            query += " AND d.department_id = %s"
            params.append(dept_id)
        query += " ORDER BY d.name"
        doctor_list  = db.execute_query(conn, query, params, fetchall=True)
        hospital_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)
        dept_list = db.execute_query(conn,
            "SELECT department_id, name FROM department ORDER BY name", fetchall=True)
    except Exception as e:
        doctor_list, hospital_list, dept_list = [], [], []
        flash(f'Error loading doctors: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('doctors.html',
                           doctors=doctor_list,
                           hospitals=hospital_list,
                           departments=dept_list,
                           search=search,
                           sel_hospital=hosp_id,
                           sel_dept=dept_id)


@app.route('/doctors/<int:doctor_id>')
def doctor_details(doctor_id):
    conn = None
    try:
        conn = db.get_connection()
        doctor = db.execute_query(conn,
            """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
               FROM doctor d
               JOIN hospital h    ON d.hospital_id    = h.hospital_id
               JOIN department dep ON d.department_id = dep.department_id
               WHERE d.doctor_id = %s""",
            (doctor_id,), fetchone=True)
        if not doctor:
            flash('Doctor not found.', 'danger')
            return redirect(url_for('doctors'))
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('doctors'))
    finally:
        db.close_connection(conn)
    return render_template('doctor_details.html', doctor=doctor)


# ---------------------------------------------------------------------------
# APPOINTMENT BOOKING
# ---------------------------------------------------------------------------

@app.route('/book', methods=['GET', 'POST'])
@login_required
def book_appointment():
    pid = session['patient_id']
    conn = None

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('book_appointment'))

        doctor_id   = request.form.get('doctor_id', '').strip()
        appt_date   = request.form.get('appointment_date', '').strip()
        appt_time   = request.form.get('appointment_time', '').strip()
        reason      = request.form.get('reason', '').strip()

        # --- Backend validation ---
        errors = []
        if not doctor_id:  errors.append('Please select a doctor.')
        if not appt_date:  errors.append('Please select a date.')
        if not appt_time:  errors.append('Please select a time slot.')

        if errors:
            for e in errors:
                flash(e, 'danger')
            return redirect(url_for('book_appointment'))

        try:
            chosen_date = datetime.strptime(appt_date, '%Y-%m-%d').date()
            if chosen_date < date.today():
                flash('Cannot book an appointment in the past.', 'danger')
                return redirect(url_for('book_appointment'))
        except ValueError:
            flash('Invalid date format.', 'danger')
            return redirect(url_for('book_appointment'))

        # Check if slot time has already passed for today
        try:
            now = datetime.now()
            slot_dt = datetime.strptime(f"{appt_date} {appt_time}", "%Y-%m-%d %H:%M")
            if chosen_date == date.today() and slot_dt <= now:
                flash('Cannot book a time slot in the past.', 'danger')
                return redirect(url_for('book_appointment', doctor_id=doctor_id, appointment_date=appt_date))
        except ValueError:
            flash('Invalid time slot format.', 'danger')
            return redirect(url_for('book_appointment'))

        try:
            conn = db.get_connection()

            # Verify doctor exists and get hospital_id
            doctor = db.execute_query(conn,
                "SELECT * FROM doctor WHERE doctor_id = %s", (doctor_id,), fetchone=True)
            if not doctor:
                flash('Selected doctor does not exist.', 'danger')
                return redirect(url_for('book_appointment'))

            # Feature B: Prevent booking if doctor is marked Unavailable
            if not doctor.get('is_available', 1):
                flash(f"Dr. {doctor['name']} is currently unavailable for consultations. Please choose another doctor.", 'danger')
                return redirect(url_for('book_appointment'))

            hospital_id = doctor['hospital_id']

            # Check the chosen slot is within doctor's schedule
            available_slots = generate_time_slots(
                doctor['consultation_start'],
                doctor['consultation_end'],
                doctor['slot_duration']
            )
            if appt_time not in available_slots:
                flash('Selected time slot is not valid for this doctor.', 'danger')
                return redirect(url_for('book_appointment', doctor_id=doctor_id, appointment_date=appt_date))

            # Feature A: Maximum 5 Appointments Per Hour validation with row lock
            hour_capacity = db.execute_query(conn,
                """SELECT COUNT(*) AS booked_count
                   FROM appointment
                   WHERE doctor_id = %s
                     AND appointment_date = %s
                     AND HOUR(appointment_time) = HOUR(%s)
                     AND status != 'Cancelled'
                   FOR UPDATE""",
                (doctor_id, appt_date, appt_time),
                fetchone=True)

            if hour_capacity and hour_capacity['booked_count'] >= 5:
                flash(f'Booking rejected: Maximum capacity of 5 appointments per hour reached for Dr. {doctor["name"]} at this hour. Please choose another time slot.', 'danger')
                return redirect(url_for('book_appointment', doctor_id=doctor_id, appointment_date=appt_date))

            # Prevent duplicate or concurrent booking of the exact same doctor, date, and time slot
            slot_conflict = db.execute_query(conn,
                """SELECT patient_id FROM appointment
                   WHERE doctor_id = %s AND appointment_date = %s
                     AND appointment_time = %s AND status != 'Cancelled'
                   FOR UPDATE""",
                (doctor_id, appt_date, appt_time), fetchone=True)
            if slot_conflict:
                if str(slot_conflict['patient_id']) == str(pid):
                    flash('You already have a scheduled appointment with this doctor at this exact time slot.', 'danger')
                else:
                    flash('This slot is already booked. Please choose another time.', 'danger')
                return redirect(url_for('book_appointment', doctor_id=doctor_id, appointment_date=appt_date))

            # All good — insert appointment, token, queue in a transaction
            cur = db.execute_query(conn,
                """INSERT INTO appointment
                   (patient_id, hospital_id, doctor_id, appointment_date, appointment_time, reason, status)
                   VALUES (%s, %s, %s, %s, %s, %s, 'Scheduled')""",
                (pid, hospital_id, doctor_id, appt_date, appt_time, reason or None))
            appointment_id = cur.lastrowid

            # Section 1: Common Token Generation (Hospital-wide and Date-wide)
            token_num = next_hospital_token_number(conn, hospital_id, appt_date)

            cur2 = db.execute_query(conn,
                """INSERT INTO token (appointment_id, token_number, token_date, status)
                   VALUES (%s, %s, %s, 'Waiting')""",
                (appointment_id, token_num, appt_date))
            token_id = cur2.lastrowid

            db.execute_query(conn,
                """INSERT INTO queue (token_id, doctor_id, queue_date, queue_status)
                   VALUES (%s, %s, %s, 'Waiting')""",
                (token_id, doctor_id, appt_date))

            conn.commit()
            flash(f'Appointment booked successfully! Hospital Token #{token_num} generated.', 'success')
            return redirect(url_for('appointment_confirmation',
                                    appointment_id=appointment_id))

        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'Booking failed: {str(e)}', 'danger')
            return redirect(url_for('book_appointment'))
        finally:
            db.close_connection(conn)

    # GET — load form data
    try:
        conn = db.get_connection()
        sel_hosp_id = request.args.get('hospital_id', '').strip()
        sel_dept_id = request.args.get('department_id', '').strip()
        preselect_doctor_id = request.args.get('doctor_id', '').strip()
        preselect_date = request.args.get('appointment_date') or date.today().isoformat()

        hospitals_list = db.execute_query(conn,
            "SELECT hospital_id, name, city FROM hospital ORDER BY name", fetchall=True)

        # Department list filtered if hospital selected
        dept_sql = """SELECT dep.department_id, dep.hospital_id, dep.name, h.name AS hospital_name
                      FROM department dep
                      JOIN hospital h ON dep.hospital_id = h.hospital_id"""
        dept_params = []
        if sel_hosp_id:
            dept_sql += " WHERE dep.hospital_id = %s"
            dept_params.append(sel_hosp_id)
        dept_sql += " ORDER BY h.name, dep.name"
        departments_list = db.execute_query(conn, dept_sql, dept_params, fetchall=True)

        # Doctor list filtered by hospital and/or department
        doc_sql = """SELECT d.doctor_id, d.hospital_id, d.department_id, d.name, d.specialization,
                            d.availability, d.is_available, d.consultation_start, d.consultation_end,
                            d.slot_duration, h.name AS hospital_name, dep.name AS dept_name
                     FROM doctor d
                     JOIN hospital h    ON d.hospital_id    = h.hospital_id
                     JOIN department dep ON d.department_id = dep.department_id
                     WHERE 1=1"""
        doc_params = []
        if sel_hosp_id:
            doc_sql += " AND d.hospital_id = %s"
            doc_params.append(sel_hosp_id)
        if sel_dept_id:
            doc_sql += " AND d.department_id = %s"
            doc_params.append(sel_dept_id)
        doc_sql += " ORDER BY d.name"
        doctors_list = db.execute_query(conn, doc_sql, doc_params, fetchall=True)

        selected_doctor = None
        detailed_slots = []
        available_slots = []

        if preselect_doctor_id:
            selected_doctor = db.execute_query(conn,
                """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
                   FROM doctor d
                   JOIN hospital h ON d.hospital_id = h.hospital_id
                   JOIN department dep ON d.department_id = dep.department_id
                   WHERE d.doctor_id = %s""",
                (preselect_doctor_id,), fetchone=True)
            if selected_doctor:
                detailed_slots = get_slots_detail(conn, selected_doctor, preselect_date)
                available_slots = [s['time'] for s in detailed_slots if s['is_available']]
                if not sel_hosp_id:
                    sel_hosp_id = str(selected_doctor['hospital_id'])
                if not sel_dept_id:
                    sel_dept_id = str(selected_doctor['department_id'])

    except Exception as e:
        hospitals_list, departments_list, doctors_list = [], [], []
        selected_doctor, detailed_slots, available_slots = None, [], []
        sel_hosp_id, sel_dept_id = '', ''
        flash(f'Error loading form: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)

    today = date.today().isoformat()
    return render_template('book_appointment.html',
                           hospitals=hospitals_list,
                           departments=departments_list,
                           doctors=doctors_list,
                           selected_doctor=selected_doctor,
                           slots=available_slots,
                           detailed_slots=detailed_slots,
                           sel_hospital_id=sel_hosp_id,
                           sel_department_id=sel_dept_id,
                           sel_doctor_id=preselect_doctor_id,
                           sel_date=preselect_date,
                           today=today)


@app.route('/book/slots')
@login_required
def get_slots():
    """Return available and full slots for a doctor on a date (form-based refresh)."""
    doctor_id = request.args.get('doctor_id')
    appt_date = request.args.get('appointment_date') or date.today().isoformat()
    conn = None
    detailed_slots, available_slots, doctor = [], [], None
    try:
        conn = db.get_connection()
        doctor = db.execute_query(conn,
            """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
               FROM doctor d
               JOIN hospital h ON d.hospital_id = h.hospital_id
               JOIN department dep ON d.department_id = dep.department_id
               WHERE d.doctor_id = %s""", (doctor_id,), fetchone=True)

        if doctor and appt_date:
            detailed_slots = get_slots_detail(conn, doctor, appt_date)
            available_slots = [s['time'] for s in detailed_slots if s['is_available']]

        hospitals_list = db.execute_query(conn,
            "SELECT hospital_id, name, city FROM hospital ORDER BY name", fetchall=True)
        departments_list = db.execute_query(conn,
            """SELECT dep.department_id, dep.hospital_id, dep.name, h.name AS hospital_name
               FROM department dep
               JOIN hospital h ON dep.hospital_id = h.hospital_id
               ORDER BY h.name, dep.name""", fetchall=True)
        doctors_list = db.execute_query(conn,
            """SELECT d.doctor_id, d.hospital_id, d.department_id, d.name, d.specialization,
                      d.availability, d.is_available, d.consultation_start, d.consultation_end,
                      d.slot_duration, h.name AS hospital_name, dep.name AS dept_name
               FROM doctor d
               JOIN hospital h    ON d.hospital_id    = h.hospital_id
               JOIN department dep ON d.department_id = dep.department_id
               ORDER BY d.name""",
            fetchall=True)
    except Exception as e:
        flash(f'Error loading slots: {str(e)}', 'danger')
        hospitals_list, departments_list, doctors_list = [], [], []
    finally:
        db.close_connection(conn)

    today = date.today().isoformat()
    return render_template('book_appointment.html',
                           hospitals=hospitals_list,
                           departments=departments_list,
                           doctors=doctors_list,
                           selected_doctor=doctor,
                           slots=available_slots,
                           detailed_slots=detailed_slots,
                           sel_doctor_id=doctor_id,
                           sel_date=appt_date,
                           today=today)


@app.route('/api/doctor-slots')
@login_required
def api_doctor_slots():
    """API endpoint for dynamic cascading slot fetching."""
    doctor_id = request.args.get('doctor_id')
    appt_date = request.args.get('appointment_date') or date.today().isoformat()
    if not doctor_id:
        return jsonify({'success': False, 'error': 'doctor_id is required'}), 400

    conn = None
    try:
        conn = db.get_connection()
        doctor = db.execute_query(conn,
            """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
               FROM doctor d
               JOIN hospital h ON d.hospital_id = h.hospital_id
               JOIN department dep ON d.department_id = dep.department_id
               WHERE d.doctor_id = %s""", (doctor_id,), fetchone=True)
        if not doctor:
            return jsonify({'success': False, 'error': 'Doctor not found'}), 404

        detailed_slots = get_slots_detail(conn, doctor, appt_date)
        return jsonify({
            'success': True,
            'doctor': {
                'doctor_id': doctor['doctor_id'],
                'name': doctor['name'],
                'specialization': doctor['specialization'],
                'hospital_name': doctor['hospital_name'],
                'dept_name': doctor['dept_name'],
                'availability': doctor['availability'],
                'is_available': bool(doctor.get('is_available', 1)),
                'consultation_start': str(doctor['consultation_start']),
                'consultation_end': str(doctor['consultation_end']),
                'slot_duration': doctor['slot_duration']
            },
            'slots': detailed_slots
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        db.close_connection(conn)

    today = date.today().isoformat()
    return render_template('book_appointment.html',
                           hospitals=hospitals_list,
                           doctors=doctors_list,
                           selected_doctor=doctor,
                           slots=slots,
                           sel_doctor_id=doctor_id,
                           sel_date=appt_date,
                           today=today)


@app.route('/appointment/<int:appointment_id>/confirmation')
@login_required
def appointment_confirmation(appointment_id):
    pid = session['patient_id']
    conn = None
    try:
        conn = db.get_connection()
        appt = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      d.specialization, t.token_number, t.status AS token_status
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               JOIN token t    ON t.appointment_id = a.appointment_id
               WHERE a.appointment_id = %s AND a.patient_id = %s""",
            (appointment_id, pid), fetchone=True)
        if not appt:
            flash('Appointment not found.', 'danger')
            return redirect(url_for('appointments'))
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('appointments'))
    finally:
        db.close_connection(conn)
    return render_template('appointment_confirmation.html', appointment=appt)


# ---------------------------------------------------------------------------
# APPOINTMENTS (Patient)
# ---------------------------------------------------------------------------

@app.route('/appointments')
@login_required
def appointments():
    pid = session['patient_id']
    conn = None
    try:
        conn = db.get_connection()
        appt_list = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      t.token_number, t.status AS token_status
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               LEFT JOIN token t ON t.appointment_id = a.appointment_id
               WHERE a.patient_id = %s
                 AND a.status = 'Scheduled'
                 AND a.appointment_date >= CURDATE()
               ORDER BY a.appointment_date, a.appointment_time""",
            (pid,), fetchall=True)
    except Exception as e:
        appt_list = []
        flash(f'Error loading appointments: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('appointments.html', appointments=appt_list)


@app.route('/appointments/history')
@login_required
def appointment_history():
    pid = session['patient_id']
    conn = None
    try:
        conn = db.get_connection()
        history = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      t.token_number, t.status AS token_status,
                      f.feedback_id
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               LEFT JOIN token    t ON t.appointment_id = a.appointment_id
               LEFT JOIN feedback f ON f.appointment_id = a.appointment_id
               WHERE a.patient_id = %s
               ORDER BY a.appointment_date DESC, a.appointment_time DESC""",
            (pid,), fetchall=True)
    except Exception as e:
        history = []
        flash(f'Error loading history: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('appointment_history.html', appointments=history)


@app.route('/appointments/<int:appointment_id>/cancel', methods=['GET', 'POST'])
@login_required
def cancel_appointment(appointment_id):
    pid = session['patient_id']
    conn = None

    if request.method == 'GET':
        try:
            conn = db.get_connection()
            appt = db.execute_query(conn,
                """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name, t.token_number
                   FROM appointment a
                   JOIN hospital h ON a.hospital_id = h.hospital_id
                   JOIN doctor d   ON a.doctor_id   = d.doctor_id
                   LEFT JOIN token t ON t.appointment_id = a.appointment_id
                   WHERE a.appointment_id = %s AND a.patient_id = %s""",
                (appointment_id, pid), fetchone=True)
            if not appt:
                flash('Appointment not found.', 'danger')
                return redirect(url_for('appointments'))
            if appt['status'] != 'Scheduled':
                flash('Only scheduled appointments can be cancelled.', 'warning')
                return redirect(url_for('appointments'))
            if appt['appointment_date'] < date.today():
                flash('Cannot cancel a past appointment.', 'warning')
                return redirect(url_for('appointments'))
            return render_template('confirm_cancel.html', appt=appt)
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
            return redirect(url_for('appointments'))
        finally:
            db.close_connection(conn)

    # POST — perform cancellation
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('appointments'))

    try:
        conn = db.get_connection()
        appt = db.execute_query(conn,
            """SELECT * FROM appointment
               WHERE appointment_id = %s AND patient_id = %s""",
            (appointment_id, pid), fetchone=True)

        if not appt:
            flash('Appointment not found.', 'danger')
            return redirect(url_for('appointments'))

        if appt['status'] != 'Scheduled':
            flash('Only scheduled appointments can be cancelled.', 'warning')
            return redirect(url_for('appointments'))

        if appt['appointment_date'] < date.today():
            flash('Cannot cancel a past appointment.', 'warning')
            return redirect(url_for('appointments'))

        # Cancel appointment
        db.execute_query(conn,
            "UPDATE appointment SET status='Cancelled' WHERE appointment_id=%s",
            (appointment_id,))

        # Cancel token and queue consistently
        db.execute_query(conn,
            """UPDATE token SET status='Cancelled'
               WHERE appointment_id=%s""", (appointment_id,))
        db.execute_query(conn,
            """UPDATE queue q
               JOIN token t ON q.token_id = t.token_id
               SET q.queue_status='Cancelled'
               WHERE t.appointment_id=%s""", (appointment_id,))

        conn.commit()
        flash('Appointment cancelled successfully.', 'success')
    except Exception as e:
        if conn:
            conn.rollback()
        flash(f'Cancellation failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('appointments'))


# ---------------------------------------------------------------------------
# TOKEN & QUEUE (Patient)
# ---------------------------------------------------------------------------

@app.route('/token/<int:appointment_id>')
@login_required
def token(appointment_id):
    pid = session['patient_id']
    conn = None
    try:
        conn = db.get_connection()
        info = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      d.specialization, t.token_id, t.token_number, t.status AS token_status
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               JOIN token t    ON t.appointment_id = a.appointment_id
               WHERE a.appointment_id = %s AND a.patient_id = %s""",
            (appointment_id, pid), fetchone=True)
        if not info:
            flash('Token not found.', 'danger')
            return redirect(url_for('appointments'))
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('appointments'))
    finally:
        db.close_connection(conn)
    return render_template('token.html', info=info)


@app.route('/queue/<int:appointment_id>')
@login_required
def queue(appointment_id):
    pid = session['patient_id']
    conn = None
    try:
        conn = db.get_connection()
        # Get patient's appointment and token info
        info = db.execute_query(conn,
            """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name,
                      t.token_id, t.token_number, t.token_date,
                      t.status AS token_status,
                      q.queue_id, q.queue_status
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               JOIN token t    ON t.appointment_id = a.appointment_id
               JOIN queue  q   ON q.token_id = t.token_id
               WHERE a.appointment_id = %s AND a.patient_id = %s""",
            (appointment_id, pid), fetchone=True)

        if not info:
            flash('Queue information not found.', 'danger')
            return redirect(url_for('appointments'))

        hosp_id = info['hospital_id']
        token_date = info['token_date']

        # Get current token being served for this hospital on this date (hospital-wise!)
        serving = db.execute_query(conn,
            """SELECT t.token_number
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
                 AND q.queue_status = 'Serving'
               ORDER BY t.token_number ASC LIMIT 1""",
            (hosp_id, token_date), fetchone=True)

        # Count tokens ahead in this hospital queue (Waiting with lower token number)
        ahead_row = db.execute_query(conn,
            """SELECT COUNT(*) AS ahead
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
                 AND q.queue_status = 'Waiting'
                 AND t.token_number < %s""",
            (hosp_id, token_date, info['token_number']),
            fetchone=True)

        ahead = ahead_row['ahead'] if ahead_row else 0

        # Estimate wait time (slot_duration minutes per patient ahead)
        slot_dur = db.execute_query(conn,
            "SELECT slot_duration FROM doctor WHERE doctor_id = %s",
            (info['doctor_id'],), fetchone=True)
        slot_minutes = slot_dur['slot_duration'] if slot_dur else 20
        estimated_wait = ahead * slot_minutes

        current_token = serving['token_number'] if serving else 0

        # Fetch all hospital tokens for this date for initial table rendering
        rows = db.execute_query(conn,
            """SELECT t.token_number, q.queue_status, a.patient_id
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
               ORDER BY t.token_number ASC""",
            (hosp_id, token_date), fetchall=True)

        first_waiting_token = None
        for r in rows:
            if r['queue_status'] == 'Waiting':
                first_waiting_token = r['token_number']
                break

        hospital_queue = []
        for r in rows:
            t_num = r['token_number']
            st = r['queue_status']
            is_mine = (r['patient_id'] == pid)

            if st == 'Serving':
                desc = "Currently consulting"
            elif st == 'Waiting':
                desc = "Next in queue" if t_num == first_waiting_token else "Waiting for turn"
            elif st == 'Completed':
                desc = "Completed"
            else:
                desc = "Cancelled"

            if is_mine:
                desc = "Your token"

            hospital_queue.append({
                'token_number': t_num,
                'status': st,
                'description': desc,
                'is_mine': is_mine
            })

    except Exception as e:
        flash(f'Error loading queue: {str(e)}', 'danger')
        return redirect(url_for('appointments'))
    finally:
        db.close_connection(conn)

    date_str = info['token_date'].isoformat() if hasattr(info['token_date'], 'isoformat') else str(info['token_date'])
    return render_template('queue.html',
                           info=info,
                           current_token=current_token,
                           ahead=ahead,
                           estimated_wait=estimated_wait,
                           hospital_queue=hospital_queue,
                           date_str=date_str)


@app.route('/api/queue/live/<int:hospital_id>/<date_str>')
@login_required
def live_queue_api(hospital_id, date_str):
    """
    Hospital-wise Common Live Queue API endpoint for 5-second AJAX polling.
    Shared across all doctors in the hospital on the selected date.
    Strictly protects privacy: returns only token numbers, statuses, and descriptions.
    """
    pid = session.get('patient_id')
    conn = None
    try:
        conn = db.get_connection()
        hosp = db.execute_query(conn, "SELECT name FROM hospital WHERE hospital_id = %s",
                                (hospital_id,), fetchone=True)
        hospital_name = hosp['name'] if hosp else "Hospital"

        rows = db.execute_query(conn,
            """SELECT t.token_number, q.queue_status, a.patient_id
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
               ORDER BY t.token_number ASC""",
            (hospital_id, date_str), fetchall=True)

        first_waiting_token = None
        for r in rows:
            if r['queue_status'] == 'Waiting':
                first_waiting_token = r['token_number']
                break

        tokens = []
        serving_token = None
        for r in rows:
            t_num = r['token_number']
            st = r['queue_status']
            is_mine = (r['patient_id'] == pid)

            if st == 'Serving':
                desc = "Currently consulting"
                serving_token = t_num
            elif st == 'Waiting':
                desc = "Next in queue" if t_num == first_waiting_token else "Waiting for turn"
            elif st == 'Completed':
                desc = "Completed"
            else:
                desc = "Cancelled"

            if is_mine:
                desc = "Your token"

            tokens.append({
                'token_number': t_num,
                'token_label': f"Token {t_num}",
                'status': st,
                'description': desc,
                'is_mine': is_mine
            })

        return jsonify({
            'success': True,
            'hospital_id': hospital_id,
            'hospital_name': hospital_name,
            'date': date_str,
            'serving_token': serving_token,
            'tokens': tokens,
            'count': len(tokens)
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        db.close_connection(conn)


# ---------------------------------------------------------------------------
# FEEDBACK (Patient)
# ---------------------------------------------------------------------------

@app.route('/feedback', methods=['GET', 'POST'])
@app.route('/feedback/<int:appointment_id>', methods=['GET', 'POST'])
@login_required
def feedback(appointment_id=None):
    pid = session['patient_id']
    conn = None

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('feedback', appointment_id=appointment_id) if appointment_id else url_for('feedback'))

        target_appt_id = appointment_id or request.form.get('appointment_id', '').strip()
        rating   = request.form.get('rating', '').strip()
        comments = request.form.get('comments', '').strip()

        if not target_appt_id:
            flash('Please select an appointment to review.', 'danger')
            return redirect(url_for('feedback'))

        try:
            target_appt_id = int(target_appt_id)
        except ValueError:
            flash('Invalid appointment selected.', 'danger')
            return redirect(url_for('feedback'))

        try:
            rating_int = int(rating)
            if not (1 <= rating_int <= 5):
                raise ValueError
        except (ValueError, TypeError):
            flash('Please provide a valid rating between 1 and 5 stars.', 'danger')
            return redirect(url_for('feedback', appointment_id=target_appt_id))

        if not comments:
            flash('Please enter your feedback message.', 'danger')
            return redirect(url_for('feedback', appointment_id=target_appt_id))

        try:
            conn = db.get_connection()
            # Verify appointment exists and belongs to this patient
            appt = db.execute_query(conn,
                """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name
                   FROM appointment a
                   JOIN hospital h ON a.hospital_id = h.hospital_id
                   JOIN doctor d   ON a.doctor_id   = d.doctor_id
                   WHERE a.appointment_id=%s AND a.patient_id=%s""",
                (target_appt_id, pid), fetchone=True)

            if not appt:
                flash('Appointment not found or unauthorized.', 'danger')
                return redirect(url_for('feedback'))

            # Prevent duplicate feedback for the same appointment
            existing = db.execute_query(conn,
                "SELECT feedback_id FROM feedback WHERE appointment_id=%s",
                (target_appt_id,), fetchone=True)
            if existing:
                flash('You have already submitted feedback for this appointment.', 'warning')
                return redirect(url_for('feedback', appointment_id=target_appt_id))

            db.execute_query(conn,
                """INSERT INTO feedback (patient_id, hospital_id, appointment_id, rating, comments)
                   VALUES (%s, %s, %s, %s, %s)""",
                (pid, appt['hospital_id'], target_appt_id, rating_int, comments),
                commit=True)
            flash('Thank you! Your feedback has been submitted successfully.', 'success')
            return redirect(url_for('feedback'))

        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'Error submitting feedback: {str(e)}', 'danger')
            return redirect(url_for('feedback'))
        finally:
            db.close_connection(conn)

    # GET
    try:
        conn = db.get_connection()
        selected_appt = None
        existing_feedback = None

        if appointment_id:
            selected_appt = db.execute_query(conn,
                """SELECT a.*, h.name AS hospital_name, d.name AS doctor_name
                   FROM appointment a
                   JOIN hospital h ON a.hospital_id = h.hospital_id
                   JOIN doctor d   ON a.doctor_id   = d.doctor_id
                   WHERE a.appointment_id=%s AND a.patient_id=%s""",
                (appointment_id, pid), fetchone=True)
            if not selected_appt:
                flash('Appointment not found.', 'danger')
                return redirect(url_for('feedback'))

            existing_feedback = db.execute_query(conn,
                "SELECT * FROM feedback WHERE appointment_id=%s",
                (appointment_id,), fetchone=True)

        # Eligible appointments for feedback (Completed or unreviewed, not cancelled)
        eligible_appointments = db.execute_query(conn,
            """SELECT a.appointment_id, a.appointment_date, a.appointment_time, a.status,
                      h.name AS hospital_name, d.name AS doctor_name
               FROM appointment a
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor d   ON a.doctor_id   = d.doctor_id
               LEFT JOIN feedback f ON a.appointment_id = f.appointment_id
               WHERE a.patient_id = %s
                 AND a.status != 'Cancelled'
                 AND f.feedback_id IS NULL
               ORDER BY (a.status = 'Completed') DESC, a.appointment_date DESC, a.appointment_time DESC""",
            (pid,), fetchall=True)

        # Previously submitted feedback by this patient
        my_feedbacks = db.execute_query(conn,
            """SELECT f.*, h.name AS hospital_name, d.name AS doctor_name,
                      a.appointment_date, a.appointment_time
               FROM feedback f
               JOIN hospital h ON f.hospital_id = h.hospital_id
               JOIN appointment a ON f.appointment_id = a.appointment_id
               JOIN doctor d ON a.doctor_id = d.doctor_id
               WHERE f.patient_id = %s
               ORDER BY f.created_at DESC""",
            (pid,), fetchall=True)

    except Exception as e:
        flash(f'Error loading feedback: {str(e)}', 'danger')
        eligible_appointments = []
        my_feedbacks = []
    finally:
        db.close_connection(conn)

    return render_template('feedback.html',
                           appointment=selected_appt,
                           existing_feedback=existing_feedback,
                           eligible_appointments=eligible_appointments,
                           my_feedbacks=my_feedbacks)



# ===========================================================================
# ADMIN ROUTES
# ===========================================================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if 'admin_id' in session:
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('admin_login'))

        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        conn = None
        try:
            conn = db.get_connection()
            admin = db.execute_query(conn,
                "SELECT * FROM admin WHERE username = %s", (username,), fetchone=True)
            if admin and check_password_hash(admin['password'], password):
                session['admin_id']   = admin['admin_id']
                session['admin_name'] = admin['username']
                flash(f"Welcome, {admin['username']}!", 'success')
                return redirect(url_for('admin_dashboard'))
            else:
                flash('Invalid admin credentials.', 'danger')
        except Exception as e:
            flash(f'Login error: {str(e)}', 'danger')
        finally:
            db.close_connection(conn)

    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_id', None)
    session.pop('admin_name', None)
    flash('Admin logged out.', 'info')
    return redirect(url_for('admin_login'))


@app.route('/admin')
@admin_required
def admin_dashboard():
    conn = None
    stats = {}
    recent_feedback = []
    try:
        conn = db.get_connection()
        stats['patients']    = db.execute_query(conn, "SELECT COUNT(*) AS c FROM patient", fetchone=True)['c']
        stats['hospitals']   = db.execute_query(conn, "SELECT COUNT(*) AS c FROM hospital", fetchone=True)['c']
        stats['doctors']     = db.execute_query(conn, "SELECT COUNT(*) AS c FROM doctor", fetchone=True)['c']
        stats['appointments']= db.execute_query(conn, "SELECT COUNT(*) AS c FROM appointment", fetchone=True)['c']
        stats['waiting']     = db.execute_query(conn,
            "SELECT COUNT(*) AS c FROM queue WHERE queue_status='Waiting'", fetchone=True)['c']
        recent_feedback = db.execute_query(conn,
            """SELECT f.*, p.name AS patient_name, h.name AS hospital_name
               FROM feedback f
               JOIN patient  p ON f.patient_id  = p.patient_id
               JOIN hospital h ON f.hospital_id = h.hospital_id
               ORDER BY f.created_at DESC LIMIT 5""", fetchall=True)
    except Exception as e:
        flash(f'Error loading dashboard: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('admin_dashboard.html',
                           stats=stats, recent_feedback=recent_feedback)


# ----- Manage Hospitals -----

@app.route('/admin/hospitals')
@admin_required
def manage_hospitals():
    conn = None
    try:
        conn = db.get_connection()
        hospital_list = db.execute_query(conn,
            "SELECT * FROM hospital ORDER BY name", fetchall=True)
    except Exception as e:
        hospital_list = []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_hospitals.html', hospitals=hospital_list)


@app.route('/admin/hospitals/add', methods=['POST'])
@admin_required
def add_hospital():
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_hospitals'))

    name  = request.form.get('name', '').strip()
    addr  = request.form.get('address', '').strip()
    city  = request.form.get('city', '').strip()
    phone = request.form.get('phone', '').strip()
    email = request.form.get('email', '').strip()
    desc  = request.form.get('description', '').strip()

    if not name or not addr or not city:
        flash('Name, address, and city are required.', 'danger')
        return redirect(url_for('manage_hospitals'))

    conn = None
    try:
        conn = db.get_connection()
        db.execute_query(conn,
            """INSERT INTO hospital (name, address, city, phone, email, description)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (name, addr, city, phone or None, email or None, desc or None),
            commit=True)
        flash('Hospital added successfully.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_hospitals'))


@app.route('/admin/hospitals/<int:hospital_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_hospital(hospital_id):
    conn = None
    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('manage_hospitals'))

        name  = request.form.get('name', '').strip()
        addr  = request.form.get('address', '').strip()
        city  = request.form.get('city', '').strip()
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        desc  = request.form.get('description', '').strip()

        if not name or not addr or not city:
            flash('Name, address, and city are required.', 'danger')
        else:
            try:
                conn = db.get_connection()
                db.execute_query(conn,
                    """UPDATE hospital SET name=%s, address=%s, city=%s,
                       phone=%s, email=%s, description=%s
                       WHERE hospital_id=%s""",
                    (name, addr, city, phone or None, email or None, desc or None, hospital_id),
                    commit=True)
                flash('Hospital updated.', 'success')
                return redirect(url_for('manage_hospitals'))
            except Exception as e:
                if conn: conn.rollback()
                flash(f'Update failed: {str(e)}', 'danger')
            finally:
                db.close_connection(conn)

    try:
        conn = db.get_connection()
        hospital = db.execute_query(conn,
            "SELECT * FROM hospital WHERE hospital_id=%s", (hospital_id,), fetchone=True)
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('manage_hospitals'))
    finally:
        db.close_connection(conn)
    if not hospital:
        flash('Hospital not found.', 'danger')
        return redirect(url_for('manage_hospitals'))
    return render_template('edit_hospital.html', hospital=hospital)


@app.route('/admin/hospitals/<int:hospital_id>/delete', methods=['GET', 'POST'])
@admin_required
def delete_hospital(hospital_id):
    conn = None
    if request.method == 'GET':
        try:
            conn = db.get_connection()
            hospital = db.execute_query(conn,
                "SELECT * FROM hospital WHERE hospital_id=%s", (hospital_id,), fetchone=True)
            if not hospital:
                flash('Hospital not found.', 'danger')
                return redirect(url_for('manage_hospitals'))
            return render_template('admin_confirm_delete.html',
                                   item_type='Hospital',
                                   item_name=hospital['name'],
                                   extra_info=f"City: {hospital['city']}",
                                   confirm_url=url_for('delete_hospital', hospital_id=hospital_id),
                                   cancel_url=url_for('manage_hospitals'))
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
            return redirect(url_for('manage_hospitals'))
        finally:
            db.close_connection(conn)

    # POST — perform deletion
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_hospitals'))

    try:
        conn = db.get_connection()
        # Check dependencies
        deps = db.execute_query(conn,
            "SELECT COUNT(*) AS c FROM appointment WHERE hospital_id=%s", (hospital_id,), fetchone=True)
        if deps['c'] > 0:
            flash('Cannot delete hospital with existing appointments. Deactivation is recommended.', 'warning')
            return redirect(url_for('manage_hospitals'))
        db.execute_query(conn,
            "DELETE FROM hospital WHERE hospital_id=%s", (hospital_id,), commit=True)
        flash('Hospital deleted.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Delete failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_hospitals'))


# ----- Manage Departments -----

@app.route('/admin/departments')
@admin_required
def manage_departments():
    conn = None
    try:
        conn = db.get_connection()
        dept_list = db.execute_query(conn,
            """SELECT dep.*, h.name AS hospital_name
               FROM department dep
               JOIN hospital h ON dep.hospital_id = h.hospital_id
               ORDER BY h.name, dep.name""", fetchall=True)
        hospital_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)
    except Exception as e:
        dept_list, hospital_list = [], []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_departments.html',
                           departments=dept_list, hospitals=hospital_list)


@app.route('/admin/departments/add', methods=['POST'])
@admin_required
def add_department():
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_departments'))

    hospital_id = request.form.get('hospital_id', '').strip()
    name        = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()

    if not hospital_id or not name:
        flash('Hospital and department name are required.', 'danger')
        return redirect(url_for('manage_departments'))

    conn = None
    try:
        conn = db.get_connection()
        db.execute_query(conn,
            "INSERT INTO department (hospital_id, name, description) VALUES (%s, %s, %s)",
            (hospital_id, name, description or None), commit=True)
        flash('Department added.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_departments'))


@app.route('/admin/departments/<int:dept_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_department(dept_id):
    conn = None
    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('manage_departments'))

        hospital_id = request.form.get('hospital_id', '').strip()
        name        = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()

        if not name:
            flash('Department name is required.', 'danger')
        else:
            try:
                conn = db.get_connection()
                db.execute_query(conn,
                    "UPDATE department SET hospital_id=%s, name=%s, description=%s WHERE department_id=%s",
                    (hospital_id, name, description or None, dept_id), commit=True)
                flash('Department updated.', 'success')
                return redirect(url_for('manage_departments'))
            except Exception as e:
                if conn: conn.rollback()
                flash(f'Update failed: {str(e)}', 'danger')
            finally:
                db.close_connection(conn)

    try:
        conn = db.get_connection()
        dept = db.execute_query(conn,
            "SELECT * FROM department WHERE department_id=%s", (dept_id,), fetchone=True)
        hospital_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('manage_departments'))
    finally:
        db.close_connection(conn)
    if not dept:
        flash('Department not found.', 'danger')
        return redirect(url_for('manage_departments'))
    return render_template('edit_department.html', dept=dept, hospitals=hospital_list)


@app.route('/admin/departments/<int:dept_id>/delete', methods=['GET', 'POST'])
@admin_required
def delete_department(dept_id):
    conn = None
    if request.method == 'GET':
        try:
            conn = db.get_connection()
            dept = db.execute_query(conn,
                """SELECT dep.*, h.name AS hospital_name
                   FROM department dep
                   JOIN hospital h ON dep.hospital_id = h.hospital_id
                   WHERE dep.department_id=%s""", (dept_id,), fetchone=True)
            if not dept:
                flash('Department not found.', 'danger')
                return redirect(url_for('manage_departments'))
            return render_template('admin_confirm_delete.html',
                                   item_type='Department',
                                   item_name=dept['name'],
                                   extra_info=f"Hospital: {dept['hospital_name']}",
                                   confirm_url=url_for('delete_department', dept_id=dept_id),
                                   cancel_url=url_for('manage_departments'))
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
            return redirect(url_for('manage_departments'))
        finally:
            db.close_connection(conn)

    # POST — perform deletion
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_departments'))

    try:
        conn = db.get_connection()
        deps = db.execute_query(conn,
            "SELECT COUNT(*) AS c FROM doctor WHERE department_id=%s", (dept_id,), fetchone=True)
        if deps['c'] > 0:
            flash('Cannot delete department with associated doctors.', 'warning')
            return redirect(url_for('manage_departments'))
        db.execute_query(conn,
            "DELETE FROM department WHERE department_id=%s", (dept_id,), commit=True)
        flash('Department deleted.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Delete failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_departments'))


# ----- Manage Doctors -----

@app.route('/admin/doctors')
@admin_required
def manage_doctors():
    conn = None
    try:
        conn = db.get_connection()
        doctor_list = db.execute_query(conn,
            """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
               FROM doctor d
               JOIN hospital h    ON d.hospital_id    = h.hospital_id
               JOIN department dep ON d.department_id = dep.department_id
               ORDER BY d.name""", fetchall=True)
        hospital_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)
        dept_list = db.execute_query(conn,
            """SELECT dep.department_id, dep.name, h.name AS hospital_name
               FROM department dep JOIN hospital h ON dep.hospital_id=h.hospital_id
               ORDER BY h.name, dep.name""", fetchall=True)
    except Exception as e:
        doctor_list, hospital_list, dept_list = [], [], []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_doctors.html',
                           doctors=doctor_list,
                           hospitals=hospital_list,
                           departments=dept_list)


@app.route('/admin/doctors/add', methods=['POST'])
@admin_required
def add_doctor():
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_doctors'))

    hospital_id    = request.form.get('hospital_id', '').strip()
    department_id  = request.form.get('department_id', '').strip()
    name           = request.form.get('name', '').strip()
    specialization = request.form.get('specialization', '').strip()
    phone          = request.form.get('phone', '').strip()
    availability   = request.form.get('availability', '').strip()
    is_available   = int(request.form.get('is_available', 1))
    c_start        = request.form.get('consultation_start', '').strip()
    c_end          = request.form.get('consultation_end', '').strip()
    slot_dur       = request.form.get('slot_duration', '20').strip()

    if not all([hospital_id, department_id, name, specialization, c_start, c_end]):
        flash('All required fields must be filled.', 'danger')
        return redirect(url_for('manage_doctors'))

    conn = None
    try:
        conn = db.get_connection()
        db.execute_query(conn,
            """INSERT INTO doctor
               (hospital_id, department_id, name, specialization, phone,
                availability, is_available, consultation_start, consultation_end, slot_duration)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (hospital_id, department_id, name, specialization,
             phone or None, availability or None, is_available, c_start, c_end, int(slot_dur)),
            commit=True)
        flash('Doctor added successfully.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_doctors'))


@app.route('/admin/doctors/<int:doctor_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_doctor(doctor_id):
    conn = None
    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('manage_doctors'))

        hospital_id    = request.form.get('hospital_id', '').strip()
        department_id  = request.form.get('department_id', '').strip()
        name           = request.form.get('name', '').strip()
        specialization = request.form.get('specialization', '').strip()
        phone          = request.form.get('phone', '').strip()
        availability   = request.form.get('availability', '').strip()
        is_available   = int(request.form.get('is_available', 1))
        c_start        = request.form.get('consultation_start', '').strip()
        c_end          = request.form.get('consultation_end', '').strip()
        slot_dur       = request.form.get('slot_duration', '20').strip()

        if not all([name, specialization, c_start, c_end]):
            flash('Required fields missing.', 'danger')
        else:
            try:
                conn = db.get_connection()
                db.execute_query(conn,
                    """UPDATE doctor SET hospital_id=%s, department_id=%s, name=%s,
                       specialization=%s, phone=%s, availability=%s, is_available=%s,
                       consultation_start=%s, consultation_end=%s, slot_duration=%s
                       WHERE doctor_id=%s""",
                    (hospital_id, department_id, name, specialization,
                     phone or None, availability or None, is_available, c_start, c_end,
                     int(slot_dur), doctor_id),
                    commit=True)
                flash('Doctor updated successfully.', 'success')
                return redirect(url_for('manage_doctors'))
            except Exception as e:
                if conn: conn.rollback()
                flash(f'Update failed: {str(e)}', 'danger')
            finally:
                db.close_connection(conn)

    try:
        conn = db.get_connection()
        doctor = db.execute_query(conn,
            "SELECT * FROM doctor WHERE doctor_id=%s", (doctor_id,), fetchone=True)
        hospital_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)
        dept_list = db.execute_query(conn,
            """SELECT dep.department_id, dep.name, h.name AS hospital_name
               FROM department dep JOIN hospital h ON dep.hospital_id=h.hospital_id
               ORDER BY h.name, dep.name""", fetchall=True)
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('manage_doctors'))
    finally:
        db.close_connection(conn)
    if not doctor:
        flash('Doctor not found.', 'danger')
        return redirect(url_for('manage_doctors'))
    return render_template('edit_doctor.html',
                           doctor=doctor,
                           hospitals=hospital_list,
                           departments=dept_list)


@app.route('/admin/doctors/<int:doctor_id>/toggle-status', methods=['POST'])
@admin_required
def toggle_doctor_status(doctor_id):
    """Toggle doctor availability between Available (1) and Unavailable (0). Does not cancel existing appointments."""
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_doctors'))

    conn = None
    try:
        conn = db.get_connection()
        doc = db.execute_query(conn, "SELECT name, is_available FROM doctor WHERE doctor_id=%s",
                               (doctor_id,), fetchone=True)
        if not doc:
            flash('Doctor not found.', 'danger')
            return redirect(url_for('manage_doctors'))

        new_status = 0 if doc.get('is_available', 1) else 1
        db.execute_query(conn, "UPDATE doctor SET is_available=%s WHERE doctor_id=%s",
                         (new_status, doctor_id), commit=True)
        status_label = "Available" if new_status == 1 else "Unavailable"
        flash(f"Dr. {doc['name']} is now marked as {status_label}.", 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f"Status update failed: {str(e)}", 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_doctors'))


@app.route('/admin/doctors/<int:doctor_id>/delete', methods=['GET', 'POST'])
@admin_required
def delete_doctor(doctor_id):
    conn = None
    if request.method == 'GET':
        try:
            conn = db.get_connection()
            doc = db.execute_query(conn,
                """SELECT d.*, h.name AS hospital_name, dep.name AS dept_name
                   FROM doctor d
                   JOIN hospital h ON d.hospital_id = h.hospital_id
                   JOIN department dep ON d.department_id = dep.department_id
                   WHERE d.doctor_id=%s""", (doctor_id,), fetchone=True)
            if not doc:
                flash('Doctor not found.', 'danger')
                return redirect(url_for('manage_doctors'))
            return render_template('admin_confirm_delete.html',
                                   item_type='Doctor',
                                   item_name=doc['name'],
                                   extra_info=f"{doc['specialization']} • {doc['dept_name']} • {doc['hospital_name']}",
                                   confirm_url=url_for('delete_doctor', doctor_id=doctor_id),
                                   cancel_url=url_for('manage_doctors'))
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
            return redirect(url_for('manage_doctors'))
        finally:
            db.close_connection(conn)

    # POST — perform deletion
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_doctors'))

    try:
        conn = db.get_connection()
        deps = db.execute_query(conn,
            "SELECT COUNT(*) AS c FROM appointment WHERE doctor_id=%s", (doctor_id,), fetchone=True)
        if deps['c'] > 0:
            flash('Cannot delete doctor with existing appointments.', 'warning')
            return redirect(url_for('manage_doctors'))
        db.execute_query(conn,
            "DELETE FROM doctor WHERE doctor_id=%s", (doctor_id,), commit=True)
        flash('Doctor deleted.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Delete failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_doctors'))


# ----- Manage Appointments -----

@app.route('/admin/appointments')
@admin_required
def manage_appointments():
    conn = None
    try:
        conn = db.get_connection()
        appt_list = db.execute_query(conn,
            """SELECT a.*, p.name AS patient_name, h.name AS hospital_name,
                      d.name AS doctor_name, t.token_number
               FROM appointment a
               JOIN patient  p ON a.patient_id  = p.patient_id
               JOIN hospital h ON a.hospital_id = h.hospital_id
               JOIN doctor   d ON a.doctor_id   = d.doctor_id
               LEFT JOIN token t ON t.appointment_id = a.appointment_id
               ORDER BY a.appointment_date DESC, a.appointment_time DESC""",
            fetchall=True)
    except Exception as e:
        appt_list = []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_appointments.html', appointments=appt_list)


@app.route('/admin/appointments/<int:appointment_id>/status', methods=['POST'])
@admin_required
def update_appointment_status(appointment_id):
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_appointments'))

    new_status = request.form.get('status', '').strip()
    if new_status not in ('Scheduled', 'Completed', 'Cancelled'):
        flash('Invalid status.', 'danger')
        return redirect(url_for('manage_appointments'))

    conn = None
    try:
        conn = db.get_connection()
        db.execute_query(conn,
            "UPDATE appointment SET status=%s WHERE appointment_id=%s",
            (new_status, appointment_id))

        if new_status in ('Completed', 'Cancelled'):
            token_status = 'Completed' if new_status == 'Completed' else 'Cancelled'
            db.execute_query(conn,
                "UPDATE token SET status=%s WHERE appointment_id=%s",
                (token_status, appointment_id))
            db.execute_query(conn,
                """UPDATE queue q JOIN token t ON q.token_id=t.token_id
                   SET q.queue_status=%s WHERE t.appointment_id=%s""",
                (token_status, appointment_id))

        conn.commit()
        flash('Appointment status updated.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Update failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_appointments'))


# ----- Manage Queue -----

@app.route('/admin/queue')
@admin_required
def manage_queue():
    sel_hospital = request.args.get('hospital_id', '').strip()
    sel_date = request.args.get('queue_date', '').strip()

    conn = None
    try:
        conn = db.get_connection()
        hospitals_list = db.execute_query(conn,
            "SELECT hospital_id, name FROM hospital ORDER BY name", fetchall=True)

        query = """SELECT q.*, t.token_number, t.status AS token_status,
                          a.appointment_date, a.appointment_time, a.hospital_id,
                          p.name AS patient_name, d.name AS doctor_name,
                          h.name AS hospital_name
                   FROM queue q
                   JOIN token       t ON q.token_id      = t.token_id
                   JOIN appointment a ON t.appointment_id = a.appointment_id
                   JOIN patient     p ON a.patient_id     = p.patient_id
                   JOIN doctor      d ON q.doctor_id      = d.doctor_id
                   JOIN hospital    h ON a.hospital_id    = h.hospital_id
                   WHERE 1=1"""
        params = []
        if sel_hospital:
            query += " AND a.hospital_id = %s"
            params.append(sel_hospital)
        if sel_date:
            query += " AND q.queue_date = %s"
            params.append(sel_date)

        query += " ORDER BY q.queue_date DESC, a.hospital_id ASC, t.token_number ASC"
        queue_list = db.execute_query(conn, query, params, fetchall=True)
    except Exception as e:
        queue_list = []
        hospitals_list = []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_queue.html',
                           queue=queue_list,
                           hospitals=hospitals_list,
                           sel_hospital=sel_hospital,
                           sel_date=sel_date)


@app.route('/admin/queue/<int:queue_id>/start-serving', methods=['POST'])
@admin_required
def queue_start_serving(queue_id):
    """Start serving an eligible waiting token. Enforces only one Serving token per hospital per date."""
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_queue'))

    conn = None
    try:
        conn = db.get_connection()
        q_row = db.execute_query(conn,
            """SELECT q.*, t.token_number, t.token_id, a.hospital_id, h.name AS hospital_name
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               JOIN hospital h ON a.hospital_id = h.hospital_id
               WHERE q.queue_id = %s""",
            (queue_id,), fetchone=True)

        if not q_row:
            flash('Queue entry not found.', 'danger')
            return redirect(url_for('manage_queue'))

        hosp_id = q_row['hospital_id']
        q_date = q_row['queue_date']

        # Rule 3: Allow only one Serving token per hospital per date
        active_serving = db.execute_query(conn,
            """SELECT q.queue_id, t.token_number
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
                 AND q.queue_status = 'Serving' AND q.queue_id != %s
               FOR UPDATE""",
            (hosp_id, q_date, queue_id), fetchone=True)

        if active_serving:
            flash(f"Cannot start serving Token #{q_row['token_number']}. Token #{active_serving['token_number']} is currently being served for {q_row['hospital_name']} today. Only one serving token allowed per hospital per date.", 'warning')
            return redirect(url_for('manage_queue'))

        db.execute_query(conn, "UPDATE queue SET queue_status='Serving' WHERE queue_id=%s", (queue_id,))
        db.execute_query(conn, "UPDATE token SET status='Serving' WHERE token_id=%s", (q_row['token_id'],))
        conn.commit()
        flash(f"Token #{q_row['token_number']} is now Serving for {q_row['hospital_name']}.", 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f"Error starting service: {str(e)}", 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_queue'))


@app.route('/admin/queue/<int:queue_id>/complete', methods=['POST'])
@admin_required
def queue_complete(queue_id):
    """
    Complete the currently serving token.
    Automatically advances the next eligible waiting token to Serving for the same hospital on the same date.
    """
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_queue'))

    conn = None
    try:
        conn = db.get_connection()
        q_row = db.execute_query(conn,
            """SELECT q.*, t.token_number, t.token_id, a.appointment_id,
                      a.hospital_id, h.name AS hospital_name
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               JOIN hospital h ON a.hospital_id = h.hospital_id
               WHERE q.queue_id = %s""",
            (queue_id,), fetchone=True)

        if not q_row:
            flash('Queue entry not found.', 'danger')
            return redirect(url_for('manage_queue'))

        hosp_id = q_row['hospital_id']
        q_date = q_row['queue_date']
        cur_num = q_row['token_number']

        # Complete current token and appointment
        db.execute_query(conn, "UPDATE queue SET queue_status='Completed' WHERE queue_id=%s", (queue_id,))
        db.execute_query(conn, "UPDATE token SET status='Completed' WHERE token_id=%s", (q_row['token_id'],))
        db.execute_query(conn, "UPDATE appointment SET status='Completed' WHERE appointment_id=%s", (q_row['appointment_id'],))

        # Rule: Automatically set the next eligible waiting token to Serving
        next_waiting = db.execute_query(conn,
            """SELECT q.queue_id, t.token_id, t.token_number
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               WHERE a.hospital_id = %s AND q.queue_date = %s
                 AND q.queue_status = 'Waiting'
               ORDER BY t.token_number ASC
               LIMIT 1
               FOR UPDATE""",
            (hosp_id, q_date), fetchone=True)

        if next_waiting:
            db.execute_query(conn, "UPDATE queue SET queue_status='Serving' WHERE queue_id=%s", (next_waiting['queue_id'],))
            db.execute_query(conn, "UPDATE token SET status='Serving' WHERE token_id=%s", (next_waiting['token_id'],))
            conn.commit()
            flash(f"Token #{cur_num} Completed. Next in queue (Token #{next_waiting['token_number']}) is now Serving!", 'success')
        else:
            conn.commit()
            flash(f"Token #{cur_num} Completed. All waiting tokens for {q_row['hospital_name']} today have been served!", 'info')

    except Exception as e:
        if conn: conn.rollback()
        flash(f"Error completing token: {str(e)}", 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_queue'))


@app.route('/admin/queue/<int:queue_id>/status', methods=['POST'])
@admin_required
def update_queue_status(queue_id):
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_queue'))

    new_status = request.form.get('queue_status', '').strip()
    if new_status not in ('Waiting', 'Serving', 'Completed', 'Cancelled'):
        flash('Invalid queue status.', 'danger')
        return redirect(url_for('manage_queue'))

    conn = None
    try:
        conn = db.get_connection()
        q_row = db.execute_query(conn,
            """SELECT q.*, t.token_id, t.token_number, a.hospital_id, h.name AS hospital_name
               FROM queue q
               JOIN token t ON q.token_id = t.token_id
               JOIN appointment a ON t.appointment_id = a.appointment_id
               JOIN hospital h ON a.hospital_id = h.hospital_id
               WHERE q.queue_id = %s""",
            (queue_id,), fetchone=True)

        if not q_row:
            flash('Queue entry not found.', 'danger')
            return redirect(url_for('manage_queue'))

        hosp_id = q_row['hospital_id']
        q_date = q_row['queue_date']

        # If setting to Serving — enforce max 1 serving token per hospital per date
        if new_status == 'Serving':
            active_serving = db.execute_query(conn,
                """SELECT q.queue_id, t.token_number
                   FROM queue q
                   JOIN token t ON q.token_id = t.token_id
                   JOIN appointment a ON t.appointment_id = a.appointment_id
                   WHERE a.hospital_id = %s AND q.queue_date = %s
                     AND q.queue_status = 'Serving' AND q.queue_id != %s
                   FOR UPDATE""",
                (hosp_id, q_date, queue_id), fetchone=True)
            if active_serving:
                flash(f"Cannot set Token #{q_row['token_number']} to Serving. Token #{active_serving['token_number']} is already Serving for {q_row['hospital_name']}.", 'warning')
                return redirect(url_for('manage_queue'))

        db.execute_query(conn, "UPDATE queue SET queue_status=%s WHERE queue_id=%s", (new_status, queue_id))
        db.execute_query(conn, "UPDATE token SET status=%s WHERE token_id=%s", (new_status, q_row['token_id']))

        # If completed via dropdown, auto-advance next waiting token
        if new_status == 'Completed':
            next_waiting = db.execute_query(conn,
                """SELECT q.queue_id, t.token_id, t.token_number
                   FROM queue q
                   JOIN token t ON q.token_id = t.token_id
                   JOIN appointment a ON t.appointment_id = a.appointment_id
                   WHERE a.hospital_id = %s AND q.queue_date = %s
                     AND q.queue_status = 'Waiting'
                   ORDER BY t.token_number ASC
                   LIMIT 1
                   FOR UPDATE""",
                (hosp_id, q_date), fetchone=True)
            if next_waiting:
                db.execute_query(conn, "UPDATE queue SET queue_status='Serving' WHERE queue_id=%s", (next_waiting['queue_id'],))
                db.execute_query(conn, "UPDATE token SET status='Serving' WHERE token_id=%s", (next_waiting['token_id'],))
                conn.commit()
                flash(f"Queue updated to Completed. Token #{next_waiting['token_number']} automatically set to Serving!", 'success')
                return redirect(url_for('manage_queue'))

        conn.commit()
        flash('Queue status updated.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Update failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_queue'))


# ----- Manage Feedback -----

@app.route('/admin/feedback')
@admin_required
def manage_feedback():
    conn = None
    try:
        conn = db.get_connection()
        feedback_list = db.execute_query(conn,
            """SELECT f.*, p.name AS patient_name, h.name AS hospital_name
               FROM feedback f
               JOIN patient  p ON f.patient_id  = p.patient_id
               JOIN hospital h ON f.hospital_id = h.hospital_id
               ORDER BY f.created_at DESC""", fetchall=True)
    except Exception as e:
        feedback_list = []
        flash(f'Error: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return render_template('manage_feedback.html', feedback=feedback_list)


@app.route('/admin/feedback/<int:feedback_id>/delete', methods=['GET', 'POST'])
@admin_required
def delete_feedback(feedback_id):
    conn = None
    if request.method == 'GET':
        try:
            conn = db.get_connection()
            fb = db.execute_query(conn,
                """SELECT f.*, p.name AS patient_name, h.name AS hospital_name
                   FROM feedback f
                   JOIN patient p ON f.patient_id = p.patient_id
                   JOIN hospital h ON f.hospital_id = h.hospital_id
                   WHERE f.feedback_id=%s""", (feedback_id,), fetchone=True)
            if not fb:
                flash('Feedback not found.', 'danger')
                return redirect(url_for('manage_feedback'))
            return render_template('admin_confirm_delete.html',
                                   item_type='Patient Feedback',
                                   item_name=f"Rating: {fb['rating']}/5 by {fb['patient_name']}",
                                   extra_info=f"Hospital: {fb['hospital_name']} • Comments: {fb['comments'] or 'No comments'}",
                                   confirm_url=url_for('delete_feedback', feedback_id=feedback_id),
                                   cancel_url=url_for('manage_feedback'))
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
            return redirect(url_for('manage_feedback'))
        finally:
            db.close_connection(conn)

    # POST — perform deletion
    if not validate_csrf(request.form.get('_csrf_token')):
        flash('Invalid form submission.', 'danger')
        return redirect(url_for('manage_feedback'))

    try:
        conn = db.get_connection()
        db.execute_query(conn,
            "DELETE FROM feedback WHERE feedback_id=%s", (feedback_id,), commit=True)
        flash('Feedback deleted.', 'success')
    except Exception as e:
        if conn: conn.rollback()
        flash(f'Delete failed: {str(e)}', 'danger')
    finally:
        db.close_connection(conn)
    return redirect(url_for('manage_feedback'))


# ---------------------------------------------------------------------------
# FORGOT / RESET PASSWORD
# ---------------------------------------------------------------------------

def send_reset_email(to_email, patient_name, reset_url):
    """
    Attempt to send a password reset email via standard SMTP if configured.
    Returns (success: bool, status_message: str).
    """
    if not getattr(config, 'MAIL_SERVER', None) or not getattr(config, 'MAIL_USERNAME', None):
        return False, 'not_configured'

    try:
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart

        msg = MIMEMultipart('alternative')
        msg['Subject'] = 'SmartCare – Password Reset Request'
        msg['From'] = getattr(config, 'MAIL_DEFAULT_SENDER', 'noreply@smartcare.local')
        msg['To'] = to_email

        body_text = f"""Hello {patient_name},

We received a request to reset your password for your SmartCare account.

Click the link below or paste it into your browser to choose a new password (valid for 1 hour):
{reset_url}

If you did not request this password reset, please ignore this email. Your account remains secure.

Best regards,
SmartCare Team
"""
        msg.attach(MIMEText(body_text, 'plain'))

        port = getattr(config, 'MAIL_PORT', 587)
        with smtplib.SMTP(config.MAIL_SERVER, port, timeout=10) as server:
            if getattr(config, 'MAIL_USE_TLS', True):
                server.starttls()
            if getattr(config, 'MAIL_PASSWORD', None):
                server.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
            server.send_message(msg)
        return True, 'sent'
    except Exception as e:
        return False, str(e)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if 'patient_id' in session:
        return redirect(url_for('patient_dashboard'))

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return redirect(url_for('forgot_password'))

        email = request.form.get('email', '').strip().lower()
        if not email:
            flash('Please enter your registered email address.', 'danger')
            return redirect(url_for('forgot_password'))

        conn = None
        try:
            conn = db.get_connection()
            patient = db.execute_query(conn,
                "SELECT patient_id, name, email FROM patient WHERE LOWER(email)=%s",
                (email,), fetchone=True)

            if not patient:
                flash('No patient account found with that email address. Please check your spelling or register.', 'danger')
                return redirect(url_for('forgot_password'))

            # Generate secure random token valid for 1 hour
            token = secrets.token_urlsafe(32)
            expiry = datetime.now() + timedelta(hours=1)

            db.execute_query(conn,
                """UPDATE patient
                   SET reset_token = %s, reset_token_expiry = %s
                   WHERE patient_id = %s""",
                (token, expiry, patient['patient_id']), commit=True)

            reset_url = url_for('reset_password', token=token, _external=True)

            email_sent, status = send_reset_email(patient['email'], patient['name'], reset_url)
            if email_sent:
                flash(f"A password reset link has been sent to {patient['email']}. Please check your inbox.", 'success')
                return render_template('forgot_password.html', email_sent=True, recipient_email=patient['email'])
            else:
                # Outgoing email not configured in .env; provide safe development/testing workflow
                print(f"[SmartCare Auth] Safe Reset Link for {patient['email']}: {reset_url}")
                flash("Password reset link generated successfully.", 'info')
                return render_template('forgot_password.html',
                                       reset_url=reset_url,
                                       email_not_configured=True,
                                       recipient_email=patient['email'])

        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'An error occurred: {str(e)}', 'danger')
            return redirect(url_for('forgot_password'))
        finally:
            db.close_connection(conn)

    return render_template('forgot_password.html')


@app.route('/reset-password', methods=['GET', 'POST'])
@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token=None):
    if 'patient_id' in session:
        return redirect(url_for('patient_dashboard'))

    # Extract token from route parameter, form data, or query string
    active_token = token or request.form.get('token', '').strip() or request.args.get('token', '').strip()

    if not active_token:
        flash('Password reset token is missing. Please request a new reset link.', 'danger')
        return redirect(url_for('forgot_password'))

    conn = None
    patient = None
    try:
        conn = db.get_connection()
        patient = db.execute_query(conn,
            """SELECT patient_id, name, email, reset_token_expiry
               FROM patient WHERE reset_token = %s""",
            (active_token,), fetchone=True)
    except Exception as e:
        flash(f'Database error: {str(e)}', 'danger')
        return redirect(url_for('forgot_password'))
    finally:
        db.close_connection(conn)

    if not patient:
        flash('Invalid or already used password reset link. Please request a new one.', 'danger')
        return redirect(url_for('forgot_password'))

    # Validate token expiry
    now = datetime.now()
    if patient['reset_token_expiry'] and now > patient['reset_token_expiry']:
        try:
            conn = db.get_connection()
            db.execute_query(conn,
                "UPDATE patient SET reset_token = NULL, reset_token_expiry = NULL WHERE patient_id = %s",
                (patient['patient_id'],), commit=True)
        finally:
            db.close_connection(conn)
        flash('This password reset link has expired. Please request a new one.', 'warning')
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        if not validate_csrf(request.form.get('_csrf_token')):
            flash('Invalid form submission.', 'danger')
            return render_template('reset_password.html', token=active_token, patient_name=patient['name'])

        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not password or not confirm_password:
            flash('Please enter and confirm your new password.', 'danger')
            return render_template('reset_password.html', token=active_token, patient_name=patient['name'])

        if len(password) < 6:
            flash('Password must be at least 6 characters long.', 'danger')
            return render_template('reset_password.html', token=active_token, patient_name=patient['name'])

        if password != confirm_password:
            flash('Passwords do not match. Please re-enter the same password in both fields.', 'danger')
            return render_template('reset_password.html', token=active_token, patient_name=patient['name'])

        # Securely hash and save new password; invalidate reset token so it cannot be reused
        try:
            conn = db.get_connection()
            new_hash = generate_password_hash(password)
            db.execute_query(conn,
                """UPDATE patient
                   SET password = %s, reset_token = NULL, reset_token_expiry = NULL
                   WHERE patient_id = %s""",
                (new_hash, patient['patient_id']), commit=True)

            flash('Your password has been successfully reset! You can now log in with your new password.', 'success')
            return redirect(url_for('login'))

        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'Password reset failed: {str(e)}', 'danger')
            return render_template('reset_password.html', token=active_token, patient_name=patient['name'])
        finally:
            db.close_connection(conn)

    # GET request
    return render_template('reset_password.html', token=active_token, patient_name=patient['name'])



# ---------------------------------------------------------------------------
# ERROR HANDLERS
# ---------------------------------------------------------------------------

@app.errorhandler(404)
def not_found(e):
    return render_template('404.html'), 404


@app.errorhandler(500)
def server_error(e):
    return render_template('500.html'), 500


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    app.run(debug=config.DEBUG, host='127.0.0.1', port=5000)
