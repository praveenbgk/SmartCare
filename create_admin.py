"""
SmartCare – Admin Account Setup Script
Run this ONCE to create the first admin account with a hashed password.

Usage:
    python create_admin.py

This script will:
  1. Connect to the database
  2. Prompt for admin username and password (hidden input)
  3. Hash the password with Werkzeug
  4. Insert the admin record safely

NEVER hardcode admin passwords in any source file.
"""

import getpass
import sys
from werkzeug.security import generate_password_hash
import config
import database as db


def create_admin():
    print("=" * 50)
    print("  SmartCare — Admin Account Setup")
    print("=" * 50)

    username = input("Enter admin username: ").strip()
    if not username:
        print("[ERROR] Username cannot be empty.")
        sys.exit(1)

    password = getpass.getpass("Enter admin password (hidden): ")
    confirm  = getpass.getpass("Confirm admin password (hidden): ")

    if len(password) < 6:
        print("[ERROR] Password must be at least 6 characters.")
        sys.exit(1)

    if password != confirm:
        print("[ERROR] Passwords do not match.")
        sys.exit(1)

    hashed = generate_password_hash(password)
    conn = None
    try:
        conn = db.get_connection()

        # Check duplicate
        existing = db.execute_query(
            conn,
            "SELECT admin_id FROM admin WHERE username = %s",
            (username,), fetchone=True
        )
        if existing:
            print(f"[ERROR] Admin '{username}' already exists.")
            sys.exit(1)

        db.execute_query(
            conn,
            "INSERT INTO admin (username, password) VALUES (%s, %s)",
            (username, hashed),
            commit=True
        )
        print(f"\n[SUCCESS] Admin account '{username}' created successfully!")
        print("You can now log in at http://127.0.0.1:5000/admin/login")

    except Exception as e:
        print(f"[ERROR] {e}")
        sys.exit(1)
    finally:
        db.close_connection(conn)


if __name__ == '__main__':
    create_admin()
