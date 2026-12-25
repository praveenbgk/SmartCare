"""
SmartCare Comprehensive Test Suite:
1. Patient Feedback Module (Submission, Validation, Storage, Duplicate Prevention, Admin View)
2. Forgot & Reset Password Module (Token Generation, Expiry, Single-use, Password Hash Update, Auth)
"""

from datetime import date, datetime, timedelta
import secrets
from werkzeug.security import generate_password_hash, check_password_hash
from app import app
import database as db

def run_tests():
    print("=" * 75)
    print("SMARTCARE: PATIENT FEEDBACK & FORGOT PASSWORD TEST SUITE")
    print("=" * 75)

    client = app.test_client()
    conn = db.get_connection()
    conn.autocommit = True
    cursor = conn.cursor(dictionary=True)

    test_patient_id = None
    test_email = f"test_fb_user_{int(datetime.now().timestamp())}@smartcare.test"
    original_pass = "OriginalPass123!"
    new_pass = "NewResetPass456!"
    appt_id = None

    try:
        # -------------------------------------------------------------
        # SETUP TEST DATA
        # -------------------------------------------------------------
        print("\n[SETUP] Creating test patient, hospital appointment, and token...")
        hashed = generate_password_hash(original_pass)
        cursor.execute("""
            INSERT INTO patient (name, email, phone, password, address, dob, gender)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, ("Test Patient Alpha", test_email, "9876540001", hashed, "123 Test St", "1995-05-10", "Male"))
        test_patient_id = cursor.lastrowid
        print(f"  -> Created Patient ID={test_patient_id}, Email={test_email}")

        # Pick doctor 1 and hospital 1
        cursor.execute("SELECT doctor_id, hospital_id FROM doctor LIMIT 1")
        doc = cursor.fetchone()
        test_doc_id = doc['doctor_id']
        test_hosp_id = doc['hospital_id']

        # Create a completed appointment
        past_date = (date.today() - timedelta(days=2)).isoformat()
        cursor.execute("""
            INSERT INTO appointment (patient_id, hospital_id, doctor_id, appointment_date, appointment_time, reason, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'Completed')
        """, (test_patient_id, test_hosp_id, test_doc_id, past_date, "10:00:00", "General Consultation"))
        appt_id = cursor.lastrowid

        # Insert token and queue
        cursor.execute("""
            INSERT INTO token (appointment_id, token_number, token_date, status)
            VALUES (%s, 1, %s, 'Completed')
        """, (appt_id, past_date))
        tok_id = cursor.lastrowid

        cursor.execute("""
            INSERT INTO queue (token_id, doctor_id, queue_date, queue_status)
            VALUES (%s, %s, %s, 'Completed')
        """, (tok_id, test_doc_id, past_date))
        print(f"  -> Created Completed Appointment ID={appt_id} on {past_date}")

        # -------------------------------------------------------------
        # PART 1: PATIENT FEEDBACK MODULE
        # -------------------------------------------------------------
        print("\n" + "=" * 50)
        print("PART 1: PATIENT FEEDBACK MODULE TESTS")
        print("=" * 50)

        # 1.1: Unauthorized access check
        print("\n[TEST 1.1] Testing Unauthorized Access Protection...")
        res_unauth = client.get('/feedback')
        assert res_unauth.status_code == 302
        assert '/login' in res_unauth.headers.get('Location', '')
        print("  -> Unauthorized GET /feedback redirects to /login: PASS")

        res_unauth_post = client.post('/feedback', data={'rating': '5', 'comments': 'Hacked'})
        assert res_unauth_post.status_code == 302
        assert '/login' in res_unauth_post.headers.get('Location', '')
        print("  -> Unauthorized POST /feedback redirects to /login: PASS")

        # 1.2: Logged-in Patient can access Feedback page
        print("\n[TEST 1.2] Testing Logged-in Patient Access & Navigation...")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patient_id
            sess['patient_name'] = "Test Patient Alpha"
            csrf = sess['_csrf_token'] = 'csrf-feedback-test'

        res_fb_page = client.get('/feedback')
        assert res_fb_page.status_code == 200
        fb_html = res_fb_page.get_data(as_text=True)
        assert 'Patient Feedback' in fb_html
        assert 'Rating' in fb_html
        assert 'Feedback Message' in fb_html
        assert str(appt_id) in fb_html or 'Choose a doctor visit' in fb_html
        print("  -> Logged-in patient loads /feedback page with appointment options: PASS")

        # 1.3: Navigation bar & dashboard links
        res_dash = client.get('/dashboard')
        assert res_dash.status_code == 200
        dash_html = res_dash.get_data(as_text=True)
        assert 'href="/feedback"' in dash_html
        print("  -> Navigation bar and patient dashboard contain /feedback link: PASS")

        # 1.4: Validation - Invalid rating & empty comments
        print("\n[TEST 1.3] Testing Form Validation...")
        res_invalid_rating = client.post('/feedback', data={
            '_csrf_token': csrf,
            'appointment_id': str(appt_id),
            'rating': '10',  # Invalid rating > 5
            'comments': 'Great visit!'
        }, follow_redirects=True)
        assert 'Please provide a valid rating between 1 and 5 stars' in res_invalid_rating.get_data(as_text=True)
        print("  -> Invalid rating (>5) strictly rejected: PASS")

        res_missing_msg = client.post('/feedback', data={
            '_csrf_token': csrf,
            'appointment_id': str(appt_id),
            'rating': '5',
            'comments': ''  # Empty comments
        }, follow_redirects=True)
        assert 'Please enter your feedback message' in res_missing_msg.get_data(as_text=True)
        print("  -> Empty feedback message strictly rejected: PASS")

        # 1.5: Valid Feedback Submission
        print("\n[TEST 1.4] Testing Valid Feedback Submission...")
        test_comment = "Excellent healthcare service! The doctor was very attentive and the live queue was smooth."
        res_submit = client.post('/feedback', data={
            '_csrf_token': csrf,
            'appointment_id': str(appt_id),
            'rating': '5',
            'comments': test_comment
        }, follow_redirects=True)
        submit_html = res_submit.get_data(as_text=True)
        assert res_submit.status_code == 200
        assert 'Your feedback has been submitted successfully' in submit_html
        print("  -> Feedback submitted successfully & success message displayed: PASS")

        # 1.6: Verify Feedback record in MySQL database
        print("\n[TEST 1.5] Verifying MySQL feedback table record...")
        cursor.execute("SELECT * FROM feedback WHERE appointment_id = %s", (appt_id,))
        fb_row = cursor.fetchone()
        assert fb_row is not None
        assert fb_row['patient_id'] == test_patient_id
        assert fb_row['hospital_id'] == test_hosp_id
        assert fb_row['rating'] == 5
        assert fb_row['comments'] == test_comment
        print(f"  -> MySQL record verified: feedback_id={fb_row['feedback_id']}, rating={fb_row['rating']}, hospital_id={fb_row['hospital_id']}: PASS")

        # 1.7: Duplicate Feedback Prevention
        print("\n[TEST 1.6] Testing Duplicate Feedback Prevention for same appointment...")
        res_duplicate = client.post('/feedback', data={
            '_csrf_token': csrf,
            'appointment_id': str(appt_id),
            'rating': '4',
            'comments': 'Trying duplicate submission'
        }, follow_redirects=True)
        dup_html = res_duplicate.get_data(as_text=True)
        assert 'You have already submitted feedback for this appointment' in dup_html
        print("  -> Duplicate feedback for same appointment strictly prevented: PASS")

        # 1.8: Patient feedback history view
        res_fb_view = client.get('/feedback')
        view_html = res_fb_view.get_data(as_text=True)
        assert 'My Submitted Reviews' in view_html
        assert test_comment[:40] in view_html
        print("  -> Patient can see their submitted feedback history: PASS")

        # 1.9: Admin Dashboard & Manage Feedback View
        print("\n[TEST 1.7] Testing Admin View of Submitted Feedback...")
        with client.session_transaction() as sess:
            sess['admin_id'] = 1
            sess['admin_name'] = 'admin'

        res_admin_dash = client.get('/admin')
        assert res_admin_dash.status_code == 200
        admin_dash_html = res_admin_dash.get_data(as_text=True)
        assert 'Test Patient Alpha' in admin_dash_html
        assert test_comment[:30] in admin_dash_html
        print("  -> Admin Dashboard displays submitted feedback with patient name, rating, hospital & comments: PASS")

        res_admin_fb = client.get('/admin/feedback')
        assert res_admin_fb.status_code == 200
        admin_fb_html = res_admin_fb.get_data(as_text=True)
        assert 'Test Patient Alpha' in admin_fb_html
        assert test_comment[:30] in admin_fb_html
        print("  -> Admin Manage Feedback page displays full feedback records: PASS")

        # -------------------------------------------------------------
        # PART 2: FORGOT & RESET PASSWORD MODULE
        # -------------------------------------------------------------
        print("\n" + "=" * 50)
        print("PART 2: FORGOT & RESET PASSWORD MODULE TESTS")
        print("=" * 50)

        # Clear session to act as anonymous user
        client = app.test_client()

        # 2.1: Login page contains Forgot Password link
        print("\n[TEST 2.1] Testing Forgot Password Link on Login Page...")
        res_login_page = client.get('/login')
        assert res_login_page.status_code == 200
        login_html = res_login_page.get_data(as_text=True)
        assert 'href="/forgot-password"' in login_html
        assert 'Forgot Password?' in login_html
        print("  -> Login page has visible 'Forgot Password?' link: PASS")

        # 2.2: Forgot Password page opens
        print("\n[TEST 2.2] Testing Forgot Password Page Load...")
        res_forgot_page = client.get('/forgot-password')
        assert res_forgot_page.status_code == 200
        forgot_html = res_forgot_page.get_data(as_text=True)
        assert 'Forgot Password' in forgot_html
        assert 'Registered Email Address' in forgot_html
        print("  -> Forgot Password page loads cleanly: PASS")

        # 2.3: Unregistered email handling
        print("\n[TEST 2.3] Testing Unregistered Email Rejection...")
        with client.session_transaction() as sess:
            csrf_fp = sess['_csrf_token'] = 'csrf-forgot-pass'

        res_unregistered = client.post('/forgot-password', data={
            '_csrf_token': csrf_fp,
            'email': 'nonexistent_user_999@smartcare.test'
        }, follow_redirects=True)
        assert 'No patient account found' in res_unregistered.get_data(as_text=True)
        print("  -> Unregistered email correctly identified and rejected: PASS")

        # 2.4: Registered email reset workflow
        print("\n[TEST 2.4] Testing Registered Email Token Generation...")
        with client.session_transaction() as sess:
            csrf_fp = sess['_csrf_token'] = 'csrf-forgot-pass-2'

        res_fp_success = client.post('/forgot-password', data={
            '_csrf_token': csrf_fp,
            'email': test_email
        }, follow_redirects=True)
        fp_succ_html = res_fp_success.get_data(as_text=True)
        assert res_fp_success.status_code == 200
        assert ('Password reset link generated' in fp_succ_html or 'A password reset link has been sent' in fp_succ_html)
        print("  -> Password reset request processed successfully: PASS")

        # Check DB for generated token & expiry
        cursor.execute("SELECT reset_token, reset_token_expiry FROM patient WHERE patient_id = %s", (test_patient_id,))
        token_row = cursor.fetchone()
        assert token_row is not None
        valid_token = token_row['reset_token']
        token_expiry = token_row['reset_token_expiry']
        assert valid_token is not None and len(valid_token) > 20
        assert token_expiry is not None
        assert token_expiry > datetime.now()
        print(f"  -> Generated Secure Token={valid_token[:10]}..., Expiry={token_expiry}: PASS")

        # 2.5: Missing / Invalid token rejection
        print("\n[TEST 2.5] Testing Missing & Invalid Token Rejection...")
        res_no_tok = client.get('/reset-password', follow_redirects=True)
        assert 'Password reset token is missing' in res_no_tok.get_data(as_text=True)
        print("  -> Missing token rejected: PASS")

        res_bad_tok = client.get('/reset-password?token=completely_fake_invalid_token', follow_redirects=True)
        assert 'Invalid or already used password reset link' in res_bad_tok.get_data(as_text=True)
        print("  -> Invalid token rejected: PASS")

        # 2.6: Expired token rejection
        print("\n[TEST 2.6] Testing Expired Token Rejection...")
        # Artificially expire the token in database
        past_expiry = datetime.now() - timedelta(minutes=10)
        cursor.execute("UPDATE patient SET reset_token_expiry = %s WHERE patient_id = %s", (past_expiry, test_patient_id))
        
        res_expired = client.get(f'/reset-password?token={valid_token}', follow_redirects=True)
        assert 'This password reset link has expired' in res_expired.get_data(as_text=True)
        
        # Verify token was cleared from DB upon expiration detection
        cursor.execute("SELECT reset_token FROM patient WHERE patient_id = %s", (test_patient_id,))
        assert cursor.fetchone()['reset_token'] is None
        print("  -> Expired token rejected & cleared: PASS")

        # 2.7: Generate fresh token for successful reset test
        print("\n[TEST 2.7] Testing Password Reset Form & Validation...")
        new_active_token = secrets.token_urlsafe(32)
        fresh_expiry = datetime.now() + timedelta(hours=1)
        cursor.execute("""
            UPDATE patient SET reset_token = %s, reset_token_expiry = %s WHERE patient_id = %s
        """, (new_active_token, fresh_expiry, test_patient_id))

        # Open reset page with valid token
        res_reset_get = client.get(f'/reset-password?token={new_active_token}')
        assert res_reset_get.status_code == 200
        assert 'Create New Password' in res_reset_get.get_data(as_text=True)
        assert 'Test Patient Alpha' in res_reset_get.get_data(as_text=True)
        print("  -> Reset Password page opens with valid token & displays patient name: PASS")

        # Test password mismatch
        with client.session_transaction() as sess:
            csrf_rp = sess['_csrf_token'] = 'csrf-reset-pass'

        res_mismatch = client.post('/reset-password', data={
            '_csrf_token': csrf_rp,
            'token': new_active_token,
            'password': 'FirstPassword123',
            'confirm_password': 'DifferentPassword456'
        })
        assert 'Passwords do not match' in res_mismatch.get_data(as_text=True)
        print("  -> Password mismatch rejected: PASS")

        # Test password too short (< 6 chars)
        res_short = client.post('/reset-password', data={
            '_csrf_token': csrf_rp,
            'token': new_active_token,
            'password': '123',
            'confirm_password': '123'
        })
        assert 'Password must be at least 6 characters long' in res_short.get_data(as_text=True)
        print("  -> Short password (<6 chars) rejected: PASS")

        # 2.8: Successfully reset password
        print("\n[TEST 2.8] Executing Password Reset...")
        res_reset_success = client.post('/reset-password', data={
            '_csrf_token': csrf_rp,
            'token': new_active_token,
            'password': new_pass,
            'confirm_password': new_pass
        }, follow_redirects=True)
        reset_succ_html = res_reset_success.get_data(as_text=True)
        assert res_reset_success.status_code == 200
        assert 'Your password has been successfully reset' in reset_succ_html
        print("  -> Password reset successful & success flash shown: PASS")

        # 2.9: Reset token cannot be reused
        print("\n[TEST 2.9] Testing Reset Token Non-reusability...")
        cursor.execute("SELECT reset_token, reset_token_expiry FROM patient WHERE patient_id = %s", (test_patient_id,))
        cleared_row = cursor.fetchone()
        assert cleared_row['reset_token'] is None
        assert cleared_row['reset_token_expiry'] is None
        print("  -> Token cleared from DB: PASS")

        res_reuse = client.get(f'/reset-password?token={new_active_token}', follow_redirects=True)
        assert 'Invalid or already used password reset link' in res_reuse.get_data(as_text=True)
        print("  -> Re-using the same token is strictly rejected: PASS")

        # 2.10: Old password no longer works
        print("\n[TEST 2.10] Verifying Old Password is Invalidated...")
        with client.session_transaction() as sess:
            csrf_log1 = sess['_csrf_token'] = 'csrf-login-old'

        res_old_login = client.post('/login', data={
            '_csrf_token': csrf_log1,
            'email': test_email,
            'password': original_pass
        }, follow_redirects=True)
        assert 'Invalid email or password' in res_old_login.get_data(as_text=True)
        print("  -> Login with OLD password rejected: PASS")

        # 2.11: New password works
        print("\n[TEST 2.11] Verifying New Password Login...")
        with client.session_transaction() as sess:
            csrf_log2 = sess['_csrf_token'] = 'csrf-login-new'

        res_new_login = client.post('/login', data={
            '_csrf_token': csrf_log2,
            'email': test_email,
            'password': new_pass
        }, follow_redirects=True)
        new_log_html = res_new_login.get_data(as_text=True)
        assert res_new_login.status_code == 200
        assert 'Welcome back' in new_log_html or 'My Dashboard' in new_log_html
        print("  -> Login with NEW password succeeded: PASS")

        print("\n" + "=" * 75)
        print("ALL PATIENT FEEDBACK & FORGOT PASSWORD TESTS PASSED WITH 100% SUCCESS!")
        print("=" * 75)

    finally:
        # Cleanup test records
        print("\nCleaning up test records from database...")
        if appt_id:
            cursor.execute("DELETE FROM feedback WHERE appointment_id = %s", (appt_id,))
            cursor.execute("""
                DELETE q FROM queue q
                JOIN token t ON q.token_id = t.token_id
                WHERE t.appointment_id = %s
            """, (appt_id,))
            cursor.execute("DELETE FROM token WHERE appointment_id = %s", (appt_id,))
            cursor.execute("DELETE FROM appointment WHERE appointment_id = %s", (appt_id,))
        if test_patient_id:
            cursor.execute("DELETE FROM feedback WHERE patient_id = %s", (test_patient_id,))
            cursor.execute("DELETE FROM patient WHERE patient_id = %s", (test_patient_id,))
        cursor.close()
        db.close_connection(conn)
        print("Database cleanup completed successfully.")

if __name__ == '__main__':
    run_tests()
