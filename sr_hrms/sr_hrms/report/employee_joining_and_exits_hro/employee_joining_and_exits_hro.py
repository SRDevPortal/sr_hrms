"""Actual joiners and completed exits, dated by employment dates, not record creation."""
import frappe
from frappe import _
from frappe.utils import getdate, today

from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from sr_hrms.sr_hrms.report.payroll_readiness_hro.payroll_readiness_hro import _allowed_company


def execute(filters=None):
    filters = frappe._dict(filters or {})
    if frappe.session.user != 'Administrator' and not {'HR Manager HRO', 'HR User HRO'}.intersection(effective_roles()):
        frappe.throw(_('You are not permitted to view this report.'), frappe.PermissionError)
    company = _allowed_company(filters.company)
    if not filters.from_date or not filters.to_date:
        frappe.throw(_('From Date and To Date are required.'))
    start, end = getdate(filters.from_date), getdate(filters.to_date)
    if start > end:
        frappe.throw(_('From Date cannot be after To Date.'))
    if filters.event not in (None, '', 'All', 'Joined', 'Exited'):
        frappe.throw(_('Choose All, Joined or Exited.'))
    conditions = {'company': company} if company else {}
    if filters.department:
        conditions['department'] = filters.department
    employees = employee_gateway.get_list(
        'Employee HRO', filters=conditions,
        or_filters=[['current_company_joining_date', 'between', [start, end]],
                    ['relieving_date', 'between', [start, end]]],
        fields=['name', 'full_name', 'company', 'department', 'designation', 'status',
                'current_company_joining_date', 'relieving_date'],
        limit_page_length=0,
    )
    data = employment_events(employees, start, end, getdate(today()))
    if filters.event in ('Joined', 'Exited'):
        data = [row for row in data if row['event'] == filters.event]
    joined = sum(row['event'] == 'Joined' for row in data)
    exited = sum(row['event'] == 'Exited' for row in data)
    summary = [
        {'label': _('Joined'), 'value': joined, 'datatype': 'Int', 'indicator': 'Green'},
        {'label': _('Exited'), 'value': exited, 'datatype': 'Int', 'indicator': 'Red'},
    ]
    message = _('Counts use joining and relieving dates up to today. Pending onboarding and incomplete exits are excluded. An employee who joined and exited in this period appears once in each count. Department and designation show the current employee record; this is not a rehire history report.')
    return columns(), data, message, None, summary


def employment_events(employees, start, end, as_of):
    end = min(end, as_of)
    result, seen = [], set()
    for employee in employees:
        for event, field, eligible in (
            ('Joined', 'current_company_joining_date', employee.status in ('Active', 'On Leave', 'Suspended', 'Exited')),
            ('Exited', 'relieving_date', employee.status == 'Exited'),
        ):
            date = employee.get(field)
            key = (employee.name, event)
            if eligible and date and start <= getdate(date) <= end and key not in seen:
                seen.add(key)
                result.append(dict(employee=employee.name, employee_name=employee.full_name,
                                   company=employee.company, department=employee.department,
                                   designation=employee.designation, event=event,
                                   event_date=getdate(date), current_status=employee.status))
    return sorted(result, key=lambda row: (row['event_date'], row['employee'], row['event']))


def columns():
    return [
        {'fieldname': 'event', 'label': _('Event'), 'fieldtype': 'Data', 'width': 100},
        {'fieldname': 'event_date', 'label': _('Date'), 'fieldtype': 'Date', 'width': 110},
        {'fieldname': 'employee', 'label': _('Employee'), 'fieldtype': 'Link', 'options': 'Employee', 'width': 150},
        {'fieldname': 'employee_name', 'label': _('Employee Name'), 'fieldtype': 'Data', 'width': 180},
        {'fieldname': 'department', 'label': _('Department'), 'fieldtype': 'Link', 'options': 'Department', 'width': 150},
        {'fieldname': 'designation', 'label': _('Designation'), 'fieldtype': 'Link', 'options': 'Designation', 'width': 150},
        {'fieldname': 'current_status', 'label': _('Current Status'), 'fieldtype': 'Data', 'width': 140},
    ]
