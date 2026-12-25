"""
Test Suite for Appointment Booking Validation:
1. Same doctor + same date + different time -> allowed
2. Same doctor + same date + same time -> prevented
3. Different doctor + same date + same time -> allowed
"""

from datetime import date, timedelta
from app import app
import database as db

def test_booking_scenarios():
    print("=" * 70)
    print("SMARTCARE APPOINTMENT BOOKING VALIDATION TEST SUITE")
    print("=" * 70)

    client = app.test_client()
    target_date = (date.today() + timedelta(days=20)).isoformat()

    conn = db.get_connection()
    conn.autocommit = True
    cursor = conn.cursor(dictionary=True)

    test_patient_id = None
    created_appt_ids = []

    try:
        # 1. Print MySQL appointment schema
        cursor.execute("SHOW CREATE TABLE appointment")
        create_stmt = cursor.fetchone()
        print("\n[MySQL Schema Inspection]")
        print(create_stmt.get('Create Table', ''))

        # Fetch 2 doctors from hospital 1
        cursor.execute("""
            SELECT doctor_id, name, hospital_id, slot_duration, consultation_start, consultation_end
            FROM doctor WHERE hospital_id = 1 AND is_available = 1 LIMIT 2
        """)
        docs = cursor.fetchall()
        assert len(docs) >= 2, "Need at least 2 doctors for testing"
        doc1 = docs[0]
        doc2 = docs[1]

        print(f"\nUsing Doctor 1: ID={doc1['doctor_id']}, Name={doc1['name']}, Slot={doc1['slot_duration']}m")
        print(f"Using Doctor 2: ID={doc2['doctor_id']}, Name={doc2['name']}, Slot={doc2['slot_duration']}m")
        print(f"Target Date: {target_date}")

        # Fetch or create a test patient
        cursor.execute("SELECT patient_id, name FROM patient LIMIT 1")
        patient = cursor.fetchone()
        test_patient_id = patient['patient_id']
        patient_name = patient['name']
        print(f"Using Patient: ID={test_patient_id}, Name={patient_name}")

        # Clean any preexisting test appointments on target_date
        cursor.execute("""
            DELETE q FROM queue q
            JOIN token t ON q.token_id = t.token_id
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.appointment_date = %s
        """, (target_date,))
        cursor.execute("""
            DELETE t FROM token t
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.appointment_date = %s
        """, (target_date,))
        cursor.execute("DELETE FROM appointment WHERE appointment_date = %s", (target_date,))

        # -------------------------------------------------------------
        # STEP 1: Patient books Doctor 1 at 10:00 -> should be allowed
        # -------------------------------------------------------------
        print("\n--- STEP 1: Initial Booking ---")
        print(f"Patient {test_patient_id} booking Doc {doc1['doctor_id']} on {target_date} at 10:00")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patient_id
            sess['patient_name'] = patient_name
            csrf = sess['_csrf_token'] = 'csrf-test-1'

        res1 = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc1['doctor_id']),
            'appointment_date': target_date,
            'appointment_time': '10:00',
            'reason': 'Initial slot checkup'
        }, follow_redirects=True)
        res1_text = res1.get_data(as_text=True)
        assert res1.status_code == 200
        assert 'Appointment booked successfully' in res1_text, f"Step 1 failed: {res1_text[:200]}"
        print("RESULT: Initial booking at 10:00 -> SUCCESS (Allowed)")

        # Verify in DB
        cursor.execute("""
            SELECT appointment_id, patient_id, doctor_id, appointment_date, appointment_time, status
            FROM appointment
            WHERE patient_id = %s AND doctor_id = %s AND appointment_date = %s AND appointment_time = '10:00:00'
        """, (test_patient_id, doc1['doctor_id'], target_date))
        appt1 = cursor.fetchone()
        assert appt1 is not None, "Appointment 1 should exist in DB"
        created_appt_ids.append(appt1['appointment_id'])
        print(f"DB Record confirmed: Appointment #{appt1['appointment_id']} at {appt1['appointment_time']}")

        # -------------------------------------------------------------
        # TEST CASE A: Same doctor + same date + DIFFERENT time (10:20)
        # Required: Should be allowed!
        # -------------------------------------------------------------
        print("\n--- TEST CASE A: Same doctor + same date + DIFFERENT time ---")
        print(f"Patient {test_patient_id} booking Doc {doc1['doctor_id']} on {target_date} at 10:20")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patient_id
            sess['patient_name'] = patient_name
            csrf = sess['_csrf_token'] = 'csrf-test-2'

        res2 = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc1['doctor_id']),
            'appointment_date': target_date,
            'appointment_time': '10:20',
            'reason': 'Second consultation same date'
        }, follow_redirects=True)
        res2_text = res2.get_data(as_text=True)
        assert res2.status_code == 200
        assert 'Appointment booked successfully' in res2_text, f"Case A failed: {res2_text[:300]}"
        print("RESULT: Same doctor + same date + different time (10:20) -> SUCCESS (Allowed)")

        cursor.execute("""
            SELECT appointment_id, patient_id, doctor_id, appointment_date, appointment_time, status
            FROM appointment
            WHERE patient_id = %s AND doctor_id = %s AND appointment_date = %s AND appointment_time = '10:20:00'
        """, (test_patient_id, doc1['doctor_id'], target_date))
        appt2 = cursor.fetchone()
        assert appt2 is not None, "Appointment 2 should exist in DB"
        created_appt_ids.append(appt2['appointment_id'])
        print(f"DB Record confirmed: Appointment #{appt2['appointment_id']} at {appt2['appointment_time']}")

        # -------------------------------------------------------------
        # TEST CASE B: Same doctor + same date + SAME time (10:00)
        # Required: Should be PREVENTED!
        # -------------------------------------------------------------
        print("\n--- TEST CASE B: Same doctor + same date + SAME time ---")
        print(f"Patient {test_patient_id} attempting to book Doc {doc1['doctor_id']} on {target_date} at 10:00 again")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patient_id
            sess['patient_name'] = patient_name
            csrf = sess['_csrf_token'] = 'csrf-test-3'

        res3 = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc1['doctor_id']),
            'appointment_date': target_date,
            'appointment_time': '10:00',
            'reason': 'Duplicate slot attempt'
        }, follow_redirects=True)
        res3_text = res3.get_data(as_text=True)
        assert res3.status_code == 200
        assert ('You already have a scheduled appointment with this doctor at this exact time slot' in res3_text or
                'This slot is already booked' in res3_text), f"Case B failed to prevent duplicate: {res3_text[:300]}"
        assert 'Appointment booked successfully' not in res3_text
        print("RESULT: Same doctor + same date + same time (10:00) -> PREVENTED (Flash validation caught duplicate)")

        # Also test if another patient tries to book the same doctor, same date, same time (10:00)
        cursor.execute("SELECT patient_id, name FROM patient WHERE patient_id != %s LIMIT 1", (test_patient_id,))
        other_patient = cursor.fetchone()
        if other_patient:
            print(f"Other Patient {other_patient['patient_id']} attempting to book same Doc {doc1['doctor_id']} on {target_date} at 10:00")
            with client.session_transaction() as sess:
                sess['patient_id'] = other_patient['patient_id']
                sess['patient_name'] = other_patient['name']
                csrf = sess['_csrf_token'] = 'csrf-test-3b'

            res3b = client.post('/book', data={
                '_csrf_token': csrf,
                'doctor_id': str(doc1['doctor_id']),
                'appointment_date': target_date,
                'appointment_time': '10:00',
                'reason': 'Other patient colliding slot'
            }, follow_redirects=True)
            res3b_text = res3b.get_data(as_text=True)
            assert 'This slot is already booked' in res3b_text
            assert 'Appointment booked successfully' not in res3b_text
            print("RESULT: Another patient on same doctor + date + same time (10:00) -> PREVENTED (Collision protection)")

        # -------------------------------------------------------------
        # TEST CASE C: Different doctor + same date + SAME time (10:00)
        # Required: Should be allowed!
        # -------------------------------------------------------------
        print("\n--- TEST CASE C: Different doctor + same date + SAME time ---")
        print(f"Patient {test_patient_id} booking Doc {doc2['doctor_id']} on {target_date} at 10:00")
        with client.session_transaction() as sess:
            sess['patient_id'] = test_patient_id
            sess['patient_name'] = patient_name
            csrf = sess['_csrf_token'] = 'csrf-test-4'

        res4 = client.post('/book', data={
            '_csrf_token': csrf,
            'doctor_id': str(doc2['doctor_id']),
            'appointment_date': target_date,
            'appointment_time': '10:00',
            'reason': 'Booking different doctor at same time'
        }, follow_redirects=True)
        res4_text = res4.get_data(as_text=True)
        assert res4.status_code == 200
        assert 'Appointment booked successfully' in res4_text, f"Case C failed: {res4_text[:300]}"
        print("RESULT: Different doctor + same date + same time (10:00) -> SUCCESS (Allowed)")

        cursor.execute("""
            SELECT appointment_id, patient_id, doctor_id, appointment_date, appointment_time, status
            FROM appointment
            WHERE patient_id = %s AND doctor_id = %s AND appointment_date = %s AND appointment_time = '10:00:00'
        """, (test_patient_id, doc2['doctor_id'], target_date))
        appt3 = cursor.fetchone()
        assert appt3 is not None, "Appointment 3 should exist in DB"
        created_appt_ids.append(appt3['appointment_id'])
        print(f"DB Record confirmed: Appointment #{appt3['appointment_id']} for Doctor {appt3['doctor_id']} at {appt3['appointment_time']}")

        print("\n" + "=" * 70)
        print("ALL 3 TEST SCENARIOS PASSED WITH 100% SUCCESS!")
        print("=" * 70)

    finally:
        # Cleanup test records
        print("\nCleaning up test records from database...")
        cursor.execute("""
            DELETE q FROM queue q
            JOIN token t ON q.token_id = t.token_id
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.appointment_date = %s
        """, (target_date,))
        cursor.execute("""
            DELETE t FROM token t
            JOIN appointment a ON t.appointment_id = a.appointment_id
            WHERE a.appointment_date = %s
        """, (target_date,))
        cursor.execute("DELETE FROM appointment WHERE appointment_date = %s", (target_date,))
        cursor.close()
        db.close_connection(conn)
        print("Database cleanup completed successfully.")

if __name__ == '__main__':
    test_booking_scenarios()
