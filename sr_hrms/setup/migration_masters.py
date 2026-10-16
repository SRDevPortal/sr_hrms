"""Seed required Gender values in independent, retryable transactions.

This deliberately uses a separate connection: rolling back a deadlock/timeout
must never roll back employee mapping or earlier schema-patch writes. Gender is
a simple Frappe master (name == gender); no onboarding or application hooks run.
Successfully seeded master values are harmless if the later migration fails.
"""
import time


def ensure_employee_genders():
    import frappe

    labels = frappe.get_all("Employee HRO", pluck="gender", distinct=True)
    seed_genders(labels, frappe.db.get_connection)


def seed_genders(labels, connect, *, attempts=3, lock_seconds=5, sleep=time.sleep):
    labels = sorted({label for label in labels if label})
    if not labels:
        return
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION innodb_lock_wait_timeout = %s", (lock_seconds,))
            cursor.execute("SET SESSION lock_wait_timeout = %s", (lock_seconds,))
            for label in labels:
                for attempt in range(attempts):
                    try:
                        # A rollback starts a fresh snapshot, so a concurrently
                        # committed Gender becomes visible on the next attempt.
                        cursor.execute("SELECT name FROM `tabGender` WHERE name = %s", (label,))
                        if not cursor.fetchone():
                            cursor.execute(
                                "INSERT INTO `tabGender` "
                                "(name, gender, creation, modified, owner, modified_by, docstatus, idx) "
                                "VALUES (%s, %s, NOW(6), NOW(6), 'Administrator', 'Administrator', 0, 0)",
                                (label, label),
                            )
                        connection.commit()
                        break
                    except Exception as error:
                        connection.rollback()
                        code = error.args[0] if error.args else None
                        if code not in (1062, 1205, 1213):
                            raise
                        if attempt + 1 == attempts:
                            if code == 1062:
                                raise RuntimeError(
                                    "Gender identity conflict: review existing Gender names and gender values. "
                                    "No existing master was overwritten."
                                ) from error
                            raise RuntimeError(
                                "Required Gender master could not be prepared after bounded retries. "
                                "Keep maintenance enabled and drain existing backend/worker database "
                                "transactions before rerunning deployment. No employee data was deleted."
                            ) from error
                        print("Gender master contention; retrying an isolated transaction.", flush=True)
                        sleep(0.5)
    finally:
        connection.close()
