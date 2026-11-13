"""Explicit backdated setup for employees without affected transaction history."""
import frappe
from frappe.utils import getdate


def validate_initial_assignment(company, employees, start):
    start = getdate(start)
    if start.day != 1:
        frappe.throw('Initial policy assignments must start on the first of a month.')
    periods = frappe.db.sql('''SELECT name FROM `tabAttendance Period`
        WHERE company=%s AND to_date >= %s
          AND (status='Closed' OR (status='Processing' AND close_requested=1))
        LIMIT 1 FOR UPDATE''', (company, start))
    if periods:
        frappe.throw('A closed or closing attendance period overlaps the requested initial setup.')
    checks = (
        ('Attendance', 'attendance_date'), ('Employee Checkin', 'time'),
        ('Salary Slip', 'end_date'), ('Leave Application', 'to_date'),
        ('Leave Ledger Entry', 'posting_date'), ('Short Leave Request', 'attendance_date'),
        ('Holiday Work Request', 'work_date'), ('Early Departure Request', 'attendance_date'),
        ('Attendance Regularization', 'attendance_date'), ('Attendance Request', 'to_date'),
        ('Overtime Approval', 'attendance_date'), ('Comp Off Ledger Entry', 'posting_date'),
        ('Leave Monthly Settlement', 'month'), ('Additional Salary', 'payroll_date'),
    )
    for employee in employees:
        frappe.get_doc('Employee', employee, for_update=True)
        for doctype, field in checks:
            if frappe.db.exists(doctype, {'employee': employee, field: ['>=', start]}):
                frappe.throw(f'Initial backdated setup is unavailable for {employee}: {doctype} history exists in the affected period.')
