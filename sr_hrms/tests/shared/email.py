"""Rollback-safe outgoing account fixture; test transports must be mocked."""
import frappe


def outgoing_account():
    if not frappe.flags.in_test:
        raise RuntimeError('Synthetic email setup is only for tests.')
    if frappe.db.exists('Email Account', {'enable_outgoing': 1, 'default_outgoing': 1}):
        return
    # No SMTP validation/network request and no credentials. The enclosing test
    # rolls this row back and replaces sendmail; no real delivery is possible.
    frappe.get_doc(dict(doctype='Email Account', name='Synthetic QA Outgoing',
        email_account_name='Synthetic QA Outgoing', email_id='qa@example.invalid',
        enable_outgoing=1, default_outgoing=1, enable_incoming=0,
        smtp_server='smtp.example.invalid', smtp_port='587')).db_insert()
