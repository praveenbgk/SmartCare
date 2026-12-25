import mysql.connector
from mysql.connector import Error
import config


def get_connection():
    """Create and return a MySQL database connection."""
    try:
        conn = mysql.connector.connect(
            host=config.DB_HOST,
            port=config.DB_PORT,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            database=config.DB_NAME,
            autocommit=False
        )
        return conn
    except Error as e:
        print(f"[DB ERROR] Unable to connect to MySQL: {e}")
        raise


def close_connection(conn, cursor=None):
    """Safely close cursor and connection."""
    try:
        if cursor:
            cursor.close()
    except Exception:
        pass
    try:
        if conn and conn.is_connected():
            conn.close()
    except Exception:
        pass


def execute_query(conn, query, params=None, fetchone=False, fetchall=False, commit=False):
    """
    Execute a parameterized SQL query.
    Returns cursor for INSERT/UPDATE/DELETE (check .lastrowid / .rowcount),
    or fetched data when fetchone/fetchall is True.
    """
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(query, params or ())
        if fetchone:
            return cursor.fetchone()
        if fetchall:
            return cursor.fetchall()
        if commit:
            conn.commit()
        return cursor
    except Error as e:
        conn.rollback()
        raise e
