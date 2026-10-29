"""Retire unsent joining-date reminders without affecting login/OTP emails."""
import frappe


def install():
    if not frappe.db.exists('DocType', 'HR Message'):
        return
    for row in frappe.get_all('HR Message', filters={
            'subject': 'Joining today', 'reference_doctype': ['in', ['Employee', 'Employee HRO']],
            'email_status': ['!=', 'Skipped']}, fields=['name', 'email_status']):
        suppressed = False
        for name in frappe.get_all('Email Queue', filters={
                'reference_doctype': 'HR Message', 'reference_name': row.name,
                'status': 'Not Sent'}, pluck='name'):
            queue = frappe.get_doc('Email Queue', name, for_update=True)
            if queue.status != 'Not Sent':
                continue  # A worker already claimed/sent it; never rewrite delivery history.
            queue.db_set({'status': 'Error', 'retry': 3,
                          'error': 'Intentionally suppressed: joining-date notices are in-app only. Do not retry.'})
            suppressed = True
        if suppressed or row.email_status in ('Awaiting email setup', 'Failed'):
            frappe.db.set_value('HR Message', row.name, {
                'email_status': 'Skipped', 'email_error': 'Joining-date notices are in-app only.'})
