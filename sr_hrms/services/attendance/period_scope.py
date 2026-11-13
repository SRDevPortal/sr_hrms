"""Optional frozen employee scope; an empty/default scope retains company-wide behavior."""
import frappe
from frappe.utils import getdate


def employees(period):
    doc = frappe.get_doc('Attendance Period', period) if isinstance(period, str) else period
    if doc.get('employee_scope') != 'Selected Employees':
        return None
    names = [r.employee for r in doc.get('scope_employees') or []]
    if not names or any(not name for name in names) or len(set(names)) != len(names):
        frappe.throw('Select at least one employee, without empty or duplicate rows.')
    return set(names)


def applies(period, employee=None):
    names = employees(period)
    return names is None or employee is None or employee in names


def intersects(left, right):
    return left is None or right is None or bool(left & right)


def employee_filter(names):
    return {'employee': ['in', sorted(names)]} if names is not None else {}


def validate(period, old=None):
    if period.get('employee_scope') not in (None, '', 'Company', 'Selected Employees'):
        frappe.throw('Choose Company or Selected Employees for attendance scope.')
    names = employees(period)
    if names is None and period.get('scope_employees'):
        frappe.throw('Clear selected employees before choosing company-wide processing.')
    for name in names or []:
        if frappe.db.get_value('Employee', name, 'company') != period.company:
            frappe.throw('Every selected employee must belong to this company.', frappe.PermissionError)
    if old and (old.get('processing_run') or old.status in ('Processing', 'Closed', 'Reopened')):
        if (employees(old) != names or any(str(old.get(k) or '') != str(period.get(k) or '')
                for k in ('company', 'from_date', 'to_date'))):
            frappe.throw('Attendance dates and employee scope are frozen after processing starts.')


def payroll_period(entry, closed=False):
    if not entry.get('attendance_period'):
        return None
    period = frappe.get_doc('Attendance Period', entry.attendance_period)
    if (period.company != entry.company or getdate(period.from_date) > getdate(entry.start_date)
            or getdate(period.to_date) < getdate(entry.end_date)):
        frappe.throw('Selected attendance period must cover this company and payroll dates.')
    if closed and period.status != 'Closed':
        frappe.throw('Close the selected attendance period before calculating payroll.')
    names = employees(period)
    if entry.employee and names is not None and entry.employee not in names:
        frappe.throw('Payroll employee is outside the selected attendance period.')
    return period
