from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import add_years, today
from unittest.mock import patch


def create_company(label="Company"):
    # Attendance/permission fixtures do not exercise accounting. Use ERPNext's
    # supported flag to avoid generating a full chart for every isolated test.
    # Native payroll integration tests retain the real accounting company.
    previous = frappe.flags.ignore_chart_of_accounts
    previous_country_change = frappe.flags.country_change
    frappe.flags.ignore_chart_of_accounts = True
    frappe.flags.country_change = False
    try:
        # Each test creates its own explicit department hierarchy below.
        with patch("erpnext.setup.doctype.company.company.Company.create_default_departments"):
            return _create_company(label)
    finally:
        frappe.flags.ignore_chart_of_accounts = previous
        frappe.flags.country_change = previous_country_change


def _create_company(label):
    token = frappe.generate_hash(length=6).upper()
    return employee_gateway.get_doc(
        {
            "doctype": "Company",
            "company_name": f"Test {label} {token}",
            "legal_name": f"Test {label} {token} Private Limited",
            "abbr": f"T{token}"[:10],
            "country": "India",
            "default_currency": "INR",
            # Historical fixtures explicitly exercise calendar-day policy.
            # Working-day rules have their own dated-schedule regressions.
            "leave_counting_basis": "Calendar Days",
        }
    ).insert(ignore_permissions=True)


def create_company_masters(company):
    token = frappe.generate_hash(length=5)
    department = employee_gateway.get_doc(
        {
            "doctype": "Department",
            "department_name": f"Engineering {token}",
            "company": company.name,
            "is_group": 0,
        }
    ).insert(ignore_permissions=True)
    designation = employee_gateway.get_doc(
        {
            "doctype": "Designation",
            "designation_name": f"Engineer {token}",
            "company": company.name,
        }
    ).insert(ignore_permissions=True)
    employment_type = employee_gateway.get_doc(
        {
            "doctype": "Employment Type",
            "employee_type_name": f"Full Time {token}",
            "company": company.name,
        }
    ).insert(ignore_permissions=True)
    location = employee_gateway.get_doc(
        {
            "doctype": "Branch",
            "branch": f"Office {token}",
            "location_type": "Office",
            "company": company.name,
        }
    ).insert(ignore_permissions=True)
    grade = employee_gateway.get_doc(
        {
            "doctype": "Employee Grade",
            "grade_name": f"G-{token}",
            "company": company.name,
            "rank": 1,
        }
    ).insert(ignore_permissions=True)
    return frappe._dict(
        department=department,
        designation=designation,
        employment_type=employment_type,
        location=location,
        grade=grade,
    )


def create_employee(company, masters, employee_code=None, user_id=None, **values):
    token = frappe.generate_hash(length=6).upper()
    data = {
        "doctype": "Employee HRO",
        "employee_code": employee_code or f"E-{token}",
        "company": company.name,
        "status": "Active",
        "first_name": values.pop("first_name", "Test"),
        "last_name": values.pop("last_name", f"Employee HRO {token}"),
        "date_of_birth": add_years(today(), -25),
        "gender": "Prefer not to say",
        "user_id": user_id,
        "department": masters.department.name,
        "designation": masters.designation.name,
        "work_location": masters.location.name,
        "employee_grade": masters.grade.name,
        "employment_type": masters.employment_type.name,
        "original_joining_date": add_years(today(), -2),
        "current_company_joining_date": add_years(today(), -2),
    }
    data.update(values)
    return employee_gateway.get_doc(data).insert(ignore_permissions=True)


def create_user(role):
    token = frappe.generate_hash(length=8).lower()
    email = f"hrms-{token}@example.com"
    user = employee_gateway.get_doc(
        {
            "doctype": "User",
            "email": email,
            "first_name": "SR HRMS Test",
            "enabled": 1,
            "send_welcome_email": 0,
            "user_type": "System User",
        }
    ).insert(ignore_permissions=True)
    user.add_roles(role)
    return user


def assign_company(user, company):
    return employee_gateway.get_doc(
        {
            "doctype": "User Permission",
            "user": user.name,
            "allow": "Company",
            "for_value": company.name,
            "apply_to_all_doctypes": 1,
        }
    ).insert(ignore_permissions=True)


def create_comp_off_schedule(employee, work_date=None):
    day = work_date or today()
    from frappe.utils import getdate
    working_day = 'Tuesday' if getdate(day).strftime('%A') == 'Monday' else 'Monday'
    if employee_gateway.exists('Work Schedule Assignment', {'employee': employee.name, 'status': 'Active'}):
        return
    schedule = employee_gateway.get_doc(dict(doctype='Work Schedule', company=employee.company,
        schedule_name=frappe.generate_hash(length=10), schedule_type='Weekly', cycle_length_weeks=1,
        schedule_days=[dict(cycle_week_number=1, day_of_week=name, is_working_day=int(name == working_day),
                            expected_working_hours=8 if name == working_day else 0)
                       for name in ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')])).insert(ignore_permissions=True)
    employee_gateway.get_doc(dict(doctype='Work Schedule Assignment', company=employee.company,
        employee=employee.name, work_schedule=schedule.name, from_date=day, status='Active')).insert(ignore_permissions=True)


def create_comp_off_attendance(employee, work_date=None, hours=8):
    create_comp_off_schedule(employee, work_date)
    policy = employee_gateway.get_doc(dict(doctype="Attendance Policy", company=employee.company,
        policy_name=frappe.generate_hash(length=10), minimum_hours_present=8,
        minimum_hours_half_day=4)).insert(ignore_permissions=True)
    shift = employee_gateway.get_doc(dict(doctype="Shift Type", company=employee.company,
        shift_name=frappe.generate_hash(length=10), attendance_policy=policy.name,
        start_time="09:00:00", end_time="18:00:00")).insert(ignore_permissions=True)
    return employee_gateway.get_doc(dict(doctype="Attendance", employee=employee.name,
        attendance_date=work_date or today(), shift_type=shift.name,
        attendance_status="Weekly Off", working_hours=hours,
        source="Manual", processing_status="Manual Override")).insert(ignore_permissions=True)


def close_attendance_period(period):
    """Drain real period workers inline; tests never enqueue production jobs."""
    from unittest.mock import patch
    from sr_hrms.services.attendance.period_processing import process_day
    with patch('frappe.enqueue'):
        period.close_period()
        while period.status == 'Processing':
            process_day(period.name, period.processing_run, str(period.next_processing_date))
            period.reload()
    if period.processing_state == 'Failed':
        frappe.throw(period.processing_error)
