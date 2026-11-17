"""Frozen employee-to-attendance coverage for payroll across closed batches."""
import json
from datetime import timedelta
import frappe
from frappe.utils import getdate
from sr_hrms.services.attendance.period_scope import employees

FIELD = 'custom_sr_attendance_coverage'


def mapping(entry):
    raw = entry.get(FIELD)
    if not raw:
        return None
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                frappe.throw('Duplicate employee in attendance coverage.')
            result[key] = value
        return result
    try:
        data = json.loads(raw, object_pairs_hook=unique) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        frappe.throw('Invalid payroll attendance coverage.')
    if not isinstance(data, dict) or not data or any(not isinstance(k, str) or not k or
            not isinstance(v, list) or not v or not all(isinstance(n, str) and n for n in v) or len(v) != len(set(v))
            for k, v in data.items()):
        frappe.throw('Payroll attendance coverage needs employees and unique attendance batches.')
    return data


def scope(entry):
    data = mapping(entry)
    return set(data) if data else employees(entry.attendance_period) if entry.get('attendance_period') else None


def _covers(periods, start, end):
    cursor = getdate(start)
    for p in sorted(periods, key=lambda p: getdate(p.from_date)):
        if getdate(p.from_date) > cursor:
            return False
        cursor = max(cursor, getdate(p.to_date) + timedelta(days=1))
    return cursor > getdate(end)


def discover(company, start, end, names):
    periods = [frappe.get_doc('Attendance Period', name) for name in frappe.get_all('Attendance Period',
        filters={'company': company, 'status': 'Closed', 'from_date': ['<=', end], 'to_date': ['>=', start]}, pluck='name')]
    scopes = {p.name: employees(p) for p in periods}
    result = {}
    for name in names:
        found = [p for p in periods if scopes[p.name] is None or name in scopes[p.name]]
        if _covers(found, start, end):
            result[name] = sorted(p.name for p in found)
    return result


def validate(entry):
    data = mapping(entry)
    if not data:
        return
    from sr_hrms.services.payroll import require_company_payroll_manager
    require_company_payroll_manager(entry.company)
    if entry.get('attendance_period') or entry.get('employee') or entry.get('department'):
        frappe.throw('Combined payroll uses its saved employee selection; clear legacy attendance/department/employee filters.')
    people = frappe.get_all('Employee', filters={'company': entry.company, 'name': ['in', sorted(data)]}, pluck='name')
    if set(people) != set(data):
        frappe.throw('Payroll employees must belong to this company.', frappe.PermissionError)
    periods = {n: frappe.get_doc('Attendance Period', n, for_update=True) for n in sorted({n for ids in data.values() for n in ids})}
    for name, ids in data.items():
        for n in ids:
            p = periods[n]
            selected = employees(p)
            if p.company != entry.company or p.status != 'Closed' or (selected is not None and name not in selected):
                frappe.throw('Attendance coverage is no longer closed or does not include the selected employee. Review attendance again.')
        if not _covers([periods[n] for n in ids], entry.start_date, entry.end_date):
            frappe.throw('Closed attendance does not cover the full payroll month for every selected employee.')


def frozen(entry, old):
    if old and old.status != 'Draft' and mapping(old) != mapping(entry):
        frappe.throw('Payroll employee selection and attendance coverage cannot change after calculation.')
