"""
SmartCare Comprehensive Test Suite (Pure HTML/CSS, Python Flask, MySQL)
Verifies all 14 required features and ensures zero JavaScript dependencies.
"""

from datetime import date, datetime, timedelta
from app import app
import database as db
from werkzeug.security import generate_password_hash

def run_tests():
    print("=" * 70)
    print("SMARTCARE FULL SYSTEM VERIFICATION SUITE")
    print("Stack: HTML5, CSS3 | Python (Flask) | MySQL")
    print("=" * 70)

    client = app.test_client()
    test_date = (date.today() + timedelta(days=10)).isoformat()
    cap_date = (date.today() + timedelta(days=12)).isoformat()
    avail_date = (date.today() + timedelta(days=15)).isoformat()

    conn = db.get_connection()
    cursor = conn.cursor(dictionary=True)

    test_patients = []
    created_patient_ids = []

    try:
        # ---------------------------------------------------------
        # TEST 1: Patient Registration and Login
        # ---------------------------------------------------------
        print("\n[TEST 1] Testing Patient Registration and Login...")
        reg_email = f"test_reg_{int(datetime.now().timestamp())}@smartcare.test"
        
        # Get CSRF token for registration
        with client.session_transaction() as sess:
            reg_csrf = sess['_csrf_token'] = 'reg-csrf-token'

        res_reg = client.post('/register', data={
            '_csrf_token': reg_csrf,
            'name': 'Praveen Tester',
            'email': reg_email,
            'phone': '9876543210',
            'password': 'SecurePassword123!',
            'confirm_password': 'SecurePassword123!',
            'address': 'Bengaluru, Karnataka',
            'dob': '2000-01-15',
            'gender': 'Male'
        }, follow_redirects=True)
        assert res_reg.status_code == 200
        assert 'Registration successful' in res_reg.get_data(as_text=True)

        cursor.execute("SELECT patient_id, name, email FROM patient WHERE email = %s", (reg_email,))
        reg_patient = cursor.fetchone()
        assert reg_patient is not None
        created_patient_ids.append(reg_patient['patient_id'])

        # Test Login
        with client.session_transaction() as sess:
            login_csrf = sess['_csrf_token'] = 'login-csrf-token'

        res_login = client.post('/login', data={
            '_csrf_token': login_csrf,
            'email': reg_email,
            'password': 'SecurePassword123!'
        }, follow_redirects=True)
        assert res_login.status_code == 200
        assert 'Welcome back' in res_login.get_data(as_text=True) or 'Dashboard' in res_login.get_data(as_text=True)
        print("  -> Patient Registration & Password Hash Login: PASS")

        # ---------------------------------------------------------
        # TEST 2: Patient Dashboard and Profile
        # ---------------------------------------------------------
        print("\n[TEST 2] Testing Patient Dashboard and Profile...")
        with client.session_transaction() as sess:
            sess['patient_id'] = reg_patient['patient_id']
            sess['patient_name'] = reg_patient['name']

        res_dash = client.get('/dashboard')
        assert res_dash.status_code == 200
        assert 'My Dashboard' in res_dash.get_data(as_text=True)

        res_prof = client.get('/profile')
        assert res_prof.status_code == 200
        assert 'My Profile' in res_prof.get_data(as_text=True)
        print("  -> Patient Dashboard & Profile Viewing: PASS")

        # ---------------------------------------------------------
        # TEST 3: Hospital & Doctor Selection (Server-side HTML form)
        # ---------------------------------------------------------
        print("\n[TEST 3] Testing Hospital and Doctor Selection & Filtering...")
        res_hosp = client.get('/hospitals')
        assert res_hosp.status_code == 200
        assert 'Hospitals' in res_hosp.get_data(as_text=True)

        res_doc = client.get('/doctors?q=Ramesh')
        assert res_doc.status_code == 200
        assert 'Dr. Ramesh Kumar' in res_doc.get_data(as_text=True)

        # Test server-side HTML booking filter
        res_filter = client.get('/book?hospital_id=1&appointment_date=' + test_date)
        assert res_filter.status_code == 200
        assert 'Select Doctor' in res_filter.get_data(as_text=True)
        print("  -> Hospital and Doctor Search & Pure HTML Filtering: PASS")

        # ---------------------------------------------------------
        # Setup 6 test patients for queue & capacity testing
        # ---------------------------------------------------------
        for i in range(1, 7):
            email = f"test_p_{i}_{int(datetime.now().timestamp())}@smartcare.test"
            cursor.execute("""
                INSERT INTO patient (name, email, phone, password)
                VALUES (%s, %s, %s, %s)
            """, (f"Queue Patient {i}", email, f"98765430{i}0", generate_password_hash("pass123")))
            conn.commit()
            p_id = cursor.lastrowid
            created_patient_ids.append(p_id)
            test_patients.append({'id': p_id, 'name': f"Queue Patient {i}", 'email': email})

        # Fetch Doctors for Hospital 1
        cursor.execute("SELECT doctor_id, name, hospital_id FROM doctor WHERE hospital_id = 1 LIMIT 2")
        docs = cursor.fetchall()
        doc1 = docs[0]
        doc2 = docs[1]
        hosp_id = doc1['hospital_id']

        # ---------------------------------------------------------
        # TEST 4 & 5: Doctor Availability & Appointment Booking
        # ---------------------------------------------------------
        print("\n[TEST 4 & 5] Testing Doctor Availability & Appointment Booking...")
        # Verify doctor is available
        cursor.execute("SELECT is_available, consultation_start, consultation_end FROM doctor WHERE doctor_id = %s", (doc1['doctor_id'],))
        d_info = cursor.fetchone()
        assert d_info['is_available'] == 1

        with client.session_transaction() as sess:
            sess['patient_id'] = test_patients[0]['id']
            sess['patient_name'] = test_patients[0]['name']
            csrf = sess['_csrf_token'] = 'p1-csrf'

        # Book Appointment
        res_book = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc1['doctor_id']),
            'appointment_date': test_date,
            'appointment_time': '09:00',
            'reason': 'Health Check'
        }, follow_redirects=True)
        assert res_book.status_code == 200
        assert 'Appointment booked successfully' in res_book.get_data(as_text=True)
        print("  -> Doctor Availability verified & Appointment successfully booked: PASS")

        # ---------------------------------------------------------
        # TEST 6: Maximum 5 Appointments Per Hour
        # ---------------------------------------------------------
        print("\n[TEST 6] Testing Maximum 5 Appointments Per Hour Enforcement...")
        # Temporarily use doc with 10 min slots for testing capacity in hour 09
        cursor.execute("SELECT * FROM doctor WHERE name LIKE '%Meena Pillai%' LIMIT 1")
        doc_cap = cursor.fetchone() or doc1
        cursor.execute("UPDATE doctor SET slot_duration = 10, consultation_start = '09:00:00', consultation_end = '17:00:00' WHERE doctor_id = %s", (doc_cap['doctor_id'],))
        conn.commit()

        # Insert 5 appointments in hour 09:00 on cap_date
        cap_slots = ['09:00', '09:10', '09:20', '09:30', '09:40']
        for idx, s_time in enumerate(cap_slots):
            p = test_patients[idx]
            cursor.execute("""
                INSERT INTO appointment (patient_id, hospital_id, doctor_id, appointment_date, appointment_time, status)
                VALUES (%s, %s, %s, %s, %s, 'Scheduled')
            """, (p['id'], doc_cap['hospital_id'], doc_cap['doctor_id'], cap_date, s_time))
            conn.commit()

        # Try to book 6th appointment in the same hour
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patients[5]['id']
            sess['patient_name'] = test_patients[5]['name']
            csrf = sess['_csrf_token'] = 'p6-csrf'

        res_cap = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc_cap['doctor_id']),
            'appointment_date': cap_date,
            'appointment_time': '09:50',
            'reason': 'Exceeding 5 per hour'
        }, follow_redirects=True)
        res_cap_html = res_cap.get_data(as_text=True)
        assert 'Maximum capacity of 5 appointments per hour reached' in res_cap_html
        print("  -> 6th booking in same hour strictly rejected by Flask backend: PASS")

        # ---------------------------------------------------------
        # TEST 7 & 8: Token Generation & Hospital-wise Common Queue
        # ---------------------------------------------------------
        print("\n[TEST 7 & 8] Testing Common Token Generation & Hospital-wise Queue...")
        # Patient 1 already has Token 1 from earlier booking
        # Book Patients 2 to 5 across Doctor 1 and Doctor 2
        remaining_plan = [
            (test_patients[1], doc2['doctor_id'], '10:00'),
            (test_patients[2], doc1['doctor_id'], '09:20'),
            (test_patients[3], doc2['doctor_id'], '10:30'),
            (test_patients[4], doc1['doctor_id'], '09:40')
        ]
        for p, d_id, s_time in remaining_plan:
            with client.session_transaction() as sess:
                sess['patient_id'] = p['id']
                sess['patient_name'] = p['name']
                csrf = sess['_csrf_token'] = f'p-csrf-{p["id"]}'
            res = client.post('/book', data={
                '_csrf_token': csrf,
                'doctor_id': str(d_id),
                'appointment_date': test_date,
                'appointment_time': s_time,
                'reason': 'Multi doctor test'
            }, follow_redirects=True)
            assert res.status_code == 200

        conn.commit()
        cursor.execute("""
            SELECT t.token_number, a.patient_id, a.doctor_id
            FROM token t
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.hospital_id = %s AND t.token_date = %s
            ORDER BY t.token_number ASC
        """, (hosp_id, test_date))
        hosp_tokens = cursor.fetchall()
        t_numbers = [r['token_number'] for r in hosp_tokens]
        print(f"  -> Generated Hospital-wide Tokens: {t_numbers}")
        assert t_numbers == [1, 2, 3, 4, 5], f"Expected [1, 2, 3, 4, 5], got {t_numbers}"
        print("  -> Shared hospital-wide sequential tokens 1 to 5 across different doctors: PASS")

        # ---------------------------------------------------------
        # TEST 9: Live Queue Refresh with HTML Meta (Every 5s, Zero JS)
        # ---------------------------------------------------------
        print("\n[TEST 9] Testing Live Queue HTML Page & Meta Refresh (Zero JS)...")
        # Get patient 1's appointment_id
        cursor.execute("""
            SELECT appointment_id FROM appointment WHERE patient_id = %s AND appointment_date = %s
        """, (test_patients[0]['id'], test_date))
        p1_appt_id = cursor.fetchone()['appointment_id']

        with client.session_transaction() as sess:
            sess['patient_id'] = test_patients[0]['id']
            sess['patient_name'] = test_patients[0]['name']

        res_queue = client.get(f'/queue/{p1_appt_id}')
        assert res_queue.status_code == 200
        q_html = res_queue.get_data(as_text=True)

        # Check for HTML meta refresh
        assert '<meta http-equiv="refresh" content="5"' in q_html
        # Check that there is ZERO JavaScript in the template
        assert '<script' not in q_html
        assert 'fetch(' not in q_html
        assert 'onclick' not in q_html
        # Check table contents
        assert 'Token 1' in q_html
        assert 'Token 2' in q_html
        assert 'Your Token' in q_html
        print("  -> Queue HTML contains <meta http-equiv=\"refresh\" content=\"5\"> & ZERO JavaScript: PASS")

        # ---------------------------------------------------------
        # TEST 10 & 11: Admin Start Serving, 1-Serving Limit & Auto-Advance
        # ---------------------------------------------------------
        print("\n[TEST 10 & 11] Testing Admin Serving, 1-Serving Limit & Auto-Advance...")
        cursor.execute("SELECT admin_id FROM admin LIMIT 1")
        admin = cursor.fetchone()
        admin_id = admin['admin_id'] if admin else 1

        with client.session_transaction() as sess:
            sess['admin_id'] = admin_id
            sess['admin_user'] = 'admin'
            csrf = sess['_csrf_token'] = 'admin-csrf'

        cursor.execute("""
            SELECT q.queue_id, t.token_number
            FROM queue q
            JOIN token t ON q.token_id = t.token_id
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.hospital_id = %s AND q.queue_date = %s
            ORDER BY t.token_number ASC
        """, (hosp_id, test_date))
        q_list = cursor.fetchall()
        q1_id = q_list[0]['queue_id']
        q2_id = q_list[1]['queue_id']

        # Action: Start Serving Token 1
        client.post(f'/admin/queue/{q1_id}/start-serving', data={'_csrf_token': csrf}, follow_redirects=True)
        conn.commit()
        cursor.execute("SELECT queue_status FROM queue WHERE queue_id = %s", (q1_id,))
        assert cursor.fetchone()['queue_status'] == 'Serving'
        print("  -> Admin started serving Token 1: PASS")

        # Enforce Limit: Try to start serving Token 2 simultaneously
        client.post(f'/admin/queue/{q2_id}/start-serving', data={'_csrf_token': csrf}, follow_redirects=True)
        conn.commit()
        cursor.execute("SELECT queue_status FROM queue WHERE queue_id = %s", (q2_id,))
        assert cursor.fetchone()['queue_status'] == 'Waiting'
        print("  -> Limit of ONLY ONE serving token per hospital per date enforced: PASS")

        # Auto-Advance: Complete Token 1 -> Token 2 should automatically become Serving
        client.post(f'/admin/queue/{q1_id}/complete', data={'_csrf_token': csrf}, follow_redirects=True)
        conn.commit()
        cursor.execute("SELECT queue_status FROM queue WHERE queue_id = %s", (q1_id,))
        assert cursor.fetchone()['queue_status'] == 'Completed'
        cursor.execute("SELECT queue_status FROM queue WHERE queue_id = %s", (q2_id,))
        assert cursor.fetchone()['queue_status'] == 'Serving'
        print("  -> Token 1 Completed & Token 2 AUTOMATICALLY advanced to Serving: PASS")

        # ---------------------------------------------------------
        # TEST 12: Appointment Cancellation (HTML Confirmation)
        # ---------------------------------------------------------
        print("\n[TEST 12] Testing Appointment Cancellation with HTML Confirmation...")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patients[4]['id']  # Patient 5
            sess['patient_name'] = test_patients[4]['name']
            csrf = sess['_csrf_token'] = 'cancel-csrf'

        cursor.execute("""
            SELECT appointment_id FROM appointment WHERE patient_id = %s AND appointment_date = %s
        """, (test_patients[4]['id'], test_date))
        p5_appt_id = cursor.fetchone()['appointment_id']

        # Step 12a: GET cancel route renders HTML confirmation page
        res_conf = client.get(f'/appointments/{p5_appt_id}/cancel')
        assert res_conf.status_code == 200
        conf_html = res_conf.get_data(as_text=True)
        assert 'Cancel Appointment Confirmation' in conf_html
        assert 'Yes, Cancel This Appointment' in conf_html
        assert '<script' not in conf_html
        print("  -> GET /appointments/<id>/cancel renders Pure HTML confirmation page: PASS")

        # Step 12b: POST cancel route executes cancellation
        res_cancel = client.post(f'/appointments/{p5_appt_id}/cancel', data={'_csrf_token': csrf}, follow_redirects=True)
        assert res_cancel.status_code == 200
        conn.commit()
        cursor.execute("SELECT status FROM appointment WHERE appointment_id = %s", (p5_appt_id,))
        assert cursor.fetchone()['status'] == 'Cancelled'
        cursor.execute("SELECT status FROM token WHERE appointment_id = %s", (p5_appt_id,))
        assert cursor.fetchone()['status'] == 'Cancelled'
        print("  -> POST /appointments/<id>/cancel cancels appointment & token: PASS")

        # ---------------------------------------------------------
        # TEST 13: Admin Management Features & Pure HTML Delete Confirmation
        # ---------------------------------------------------------
        print("\n[TEST 13] Testing Admin Management & Delete Confirmation Pages...")
        with client.session_transaction() as sess:
            sess['admin_id'] = admin_id
            sess['admin_user'] = 'admin'

        # Test admin pages loading
        for route in ['/admin', '/admin/hospitals', '/admin/departments', '/admin/doctors', '/admin/appointments', '/admin/queue', '/admin/feedback']:
            res = client.get(route)
            assert res.status_code == 200
            assert '<script' not in res.get_data(as_text=True)

        # Test GET on delete doctor renders admin_confirm_delete.html
        res_del_page = client.get(f'/admin/doctors/{doc1["doctor_id"]}/delete')
        assert res_del_page.status_code == 200
        del_html = res_del_page.get_data(as_text=True)
        assert 'Confirm Deletion' in del_html
        assert 'Yes, Delete Permanently' in del_html
        assert '<script' not in del_html
        print("  -> Admin management pages load & GET delete renders pure HTML confirmation: PASS")

        # ---------------------------------------------------------
        # TEST 14: Public routes and layout checks
        # ---------------------------------------------------------
        print("\n[TEST 14] Testing Public Pages & Layout...")
        with client.session_transaction() as sess:
            sess.clear()  # Clear auth session to test unauthenticated public pages

        for pub_route in ['/', '/hospitals', '/doctors', '/login', '/register', '/admin/login']:
            res = client.get(pub_route)
            assert res.status_code == 200, f"Failed on route {pub_route} with status {res.status_code}"
            assert '<script' not in res.get_data(as_text=True), f"Found JavaScript in public route {pub_route}!"
        print("  -> All public routes load with valid HTML & zero JavaScript: PASS")

        print("\n" + "=" * 70)
        print("ALL 14 REQUIRED FEATURE TESTS COMPLETED WITH 100% SUCCESS!")
        print("=" * 70)

    finally:
        # Cleanup test appointments, tokens, queue, and patients
        print("\nCleaning up test records from database...")
        cursor.execute("UPDATE doctor SET slot_duration = 20 WHERE name LIKE '%Meena Pillai%'")
        cursor.execute("DELETE FROM queue WHERE queue_date IN (%s, %s, %s)", (test_date, cap_date, avail_date))
        cursor.execute("DELETE FROM token WHERE token_date IN (%s, %s, %s)", (test_date, cap_date, avail_date))
        cursor.execute("DELETE FROM appointment WHERE appointment_date IN (%s, %s, %s)", (test_date, cap_date, avail_date))
        for pid in created_patient_ids:
            cursor.execute("DELETE FROM appointment WHERE patient_id = %s", (pid,))
            cursor.execute("DELETE FROM patient WHERE patient_id = %s", (pid,))
        conn.commit()
        conn.close()
        print("Database cleanup completed successfully.")

if __name__ == '__main__':
    run_tests()
