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
        FOR UPDATE''', (company, start))
    from sr_hrms.services.attendance.period_scope import applies
    if any(applies(row[0], employee) for row in periods for employee in employees):
        frappe.throw('A closed or closing attendance period overlaps the requested initial setup.')
    checks = (
        ('Attendance Permission Request', 'attendance_date'),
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


def activation_override(company, enabled, reason):
    """Explicit, per-activation choice; never changes another site's defaults."""
    from frappe.utils import cint
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    if not cint(enabled):
        return None
    require_company_hr_manager(company)
    reason = str(reason or '').strip()
    if not reason:
        frappe.throw('Enter a reason for flexible-date activation.')
    if len(reason) > 1000:
        frappe.throw('Activation reason must be 1000 characters or fewer.')
    return reason


def record_activation_override(doc, start, reason):
    from html import escape
    doc.add_comment('Info', 'Admin/HR flexible-date activation from ' + str(start)
        + '. Reason: ' + escape(reason) + '. Existing transactions were not recalculated.')
