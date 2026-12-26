from backend.app.db import get_connection


def create_user(email, password_hash, role, display_name=None):
    query = """
        INSERT INTO users (email, password_hash, role, display_name)
        VALUES (%s, %s, %s, %s)
    """
    with get_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(query, (email, password_hash, role, display_name))
        return cursor.lastrowid


def get_user_by_email(email):
    query = "SELECT id, email, password_hash, role, display_name FROM users WHERE email = %s"
    with get_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(query, (email,))
        return cursor.fetchone()


def get_user_by_id(user_id):
    query = "SELECT id, email, password_hash, role, display_name FROM users WHERE id = %s"
    with get_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(query, (user_id,))
        return cursor.fetchone()


def upgrade_guest_user(user_id, email, password_hash, display_name=None, guest_email_domain="guest.invalid"):
    """Turns a guest account into a real one *in place*: same users.id, so
    every row keyed on it (saved resume, job history, shortlists, comments,
    match usage) carries over without copying anything.

    The WHERE clause only matches a row that is still a guest, so a stale
    guest token can't re-run this against an already-upgraded account.
    Returns True if the row was upgraded. Lets the unique-email constraint's
    IntegrityError propagate for the caller to map to a 409.
    """
    query = """
        UPDATE users
        SET email = %s, password_hash = %s, display_name = %s
        WHERE id = %s AND email LIKE %s
    """
    with get_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(query, (email, password_hash, display_name, user_id, f"%@{guest_email_domain}"))
        return cursor.rowcount == 1
