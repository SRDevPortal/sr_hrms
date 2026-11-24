"""Read-only daily attendance and company holiday calendar endpoints."""

import calendar

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import add_days, getdate, today, flt

from sr_hrms.access.policies import get_employee_company, get_user_company
from sr_hrms.services.attendance.processor import (
    _approved_attendance_request,
    _approved_leave,
    _effective_assignment,
    _is_holiday,
    _schedule_day,
)


def allowed_company(company=None, employee_access=False):
    from sr_hrms.single_company import resolve_company
    company = resolve_company(company)
    if frappe.session.user == "Administrator":
        return company
    roles = set(effective_roles())
    if roles & {"HR Manager HRO", "HR User HRO"}:
        allowed = get_user_company()
    elif employee_access and "Employee HRO" in roles:
        allowed = get_employee_company()
    else:
        frappe.throw(_("You are not permitted to view this page."), frappe.PermissionError)
    if not allowed or (company and company != allowed):
        frappe.throw(_("You can only view your assigned company."), frappe.PermissionError)
    return allowed


@frappe.whitelist()
def get_holidays(month=None, company=None):
    from sr_hrms.services.holiday_display import holiday_label
    company = allowed_company(company, employee_access=True)
    start = getdate(month or today()).replace(day=1)
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    filters = {"disabled": 0, "from_date": ["<=", end], "to_date": [">=", start]}
    if company:
        filters["company"] = company
    lists = employee_gateway.get_all("Holiday List", filters=filters,
                          fields=["name", "holiday_list_name", "company"])
    holidays = []
    for item in lists:
        for row in employee_gateway.get_all("Holiday", filters={
            "parent": item.name, "parenttype": "Holiday List", "parentfield": "holidays",
            "holiday_date": ["between", [start, end]],
        }, fields=["holiday_date", "description", "holiday_type"], order_by="holiday_date asc"):
            holidays.append(dict(row, description=holiday_label(row.description),
                                 company=item.company, holiday_list=item.holiday_list_name))
    return {"company": company, "month": start, "holidays": holidays}


def historical_day_complete(day, shift=None):
    from frappe.utils import now_datetime
    from sr_hrms.services.attendance.processor import _shift_window
    if not day or getdate(day) >= getdate(today()):
        return False
    return not shift or now_datetime() > _shift_window(getdate(day), shift)[3]


def display_status(record, checkin, request=None, leave=None, off_day=None, scheduled=True, completed=False):
    if record and record.get('custom_sr_pending_status'):
        return 'Needs Review'
    # Rest-day classification stays on Attendance for benefits/payroll. This
    # dashboard reports presence separately when there is evidence of work.
    if record and record.attendance_status in {"Weekly Off", "Holiday HRO"}:
        if flt(record.working_hours) > 0:
            return "Present"
        if checkin:
            return "Checked In"
        return record.attendance_status
    # Protected/manual decisions take precedence over provisional punch evidence.
    if record and (record.source != "Automatic" or record.processing_status in {"Locked", "Manual Override"}):
        return record.attendance_status
    if request:
        return "Half Day" if request.half_day else ("Holiday HRO" if request.request_type == "NH" else "Present" if request.request_type in {"Party", "DH"} else request.request_type)
    if leave:
        return "Half Day" if leave.half_day else "On Leave"
    if off_day:
        return "Checked In" if checkin else off_day
    if record and record.processing_status == "Processed" and record.attendance_status != "Absent":
        return record.attendance_status
    if checkin:
        return "Checked In"
    if record and record.processing_status == "Processed":
        return record.attendance_status
    if record and record.processing_status == "Exception":
        return "Needs Review"
    if scheduled and completed:
        return "Absent"
    return "Not Yet Checked In" if scheduled else "Schedule Missing"


def effective_times(record, checkin, checkout, correction=None):
    """Shared presentation of approved times; raw punches remain unchanged."""
    effective_in, effective_out = checkin, checkout
    time_source = "Recorded punches"
    if (record and record.source == "Regularization" and correction
            and correction.status == "Applied" and correction.employee == record.employee
            and correction.applied_attendance == record.name):
        effective_in = correction.requested_in_time or effective_in
        effective_out = correction.requested_out_time or effective_out
        time_source = "HR HRO corrected"
    elif record and record.source == "Manual" and (record.manual_in_time or record.manual_out_time):
        effective_in = record.manual_in_time or effective_in
        effective_out = record.manual_out_time or effective_out
        time_source = "HR HRO manual times"
    return effective_in, effective_out, time_source


@frappe.whitelist()
def get_attendance(company=None, date=None):
    company = allowed_company(company)
    day = getdate(date or today())
    filters = {"status": ["in", ["Active", "On Leave"]], "current_company_joining_date": ["<=", day]}
    if company:
        filters["company"] = company
    employees = employee_gateway.get_all("Employee HRO", filters=filters,
        fields=["name", "full_name", "employee_code", "company", "department", "last_working_date"], order_by="full_name asc")
    department_ids = sorted({employee.department for employee in employees if employee.department})
    departments = {
        row.name: row.department_name
        for row in employee_gateway.get_all("Department", filters={"name": ["in", department_ids]},
                                  fields=["name", "department_name"])
    } if department_ids else {}
    scoped = {"company": company} if company else {}
    records = {r.employee: r for r in employee_gateway.get_all("Attendance",
        filters=dict(scoped, attendance_date=day),
        fields=["name", "employee", "attendance_status", "source", "processing_status", "working_hours", "shift_type", "regularization_request", "manual_in_time", "manual_out_time", "custom_sr_pending_status"])}
    punches = employee_gateway.get_all("Employee Checkin", filters=dict(scoped,
        time=["between", [str(day), str(add_days(day, 1))]]),
        fields=["employee", "time", "log_type"], order_by="time asc")
    first_punch = {}
    last_out = {}
    for punch in punches:
        if getdate(punch.time) == day:
            if punch.log_type == "IN":
                first_punch.setdefault(punch.employee, punch.time)
            elif punch.log_type == "OUT":
                last_out[punch.employee] = punch.time
    corrections = {r.name: r for r in employee_gateway.get_all("Attendance Regularization",
        filters=dict(scoped, attendance_date=day, status="Applied"),
        fields=["name", "employee", "status", "applied_attendance", "requested_in_time", "requested_out_time"])}
    rows = []
    schedules = {}
    shifts = {}
    for employee in employees:
        if employee.last_working_date and getdate(employee.last_working_date) < day:
            continue
        assignment = _effective_assignment("Work Schedule Assignment", employee.name, employee.company, day)
        off_day, schedule_day = None, None
        if assignment:
            if assignment.work_schedule not in schedules:
                schedules[assignment.work_schedule] = employee_gateway.get_doc("Work Schedule", assignment.work_schedule)
            schedule = schedules[assignment.work_schedule]
            schedule_day = _schedule_day(schedule, assignment.from_date, day)
            if _is_holiday(schedule.holiday_list, day):
                off_day = "Holiday HRO"
            elif schedule_day and not schedule_day.is_working_day:
                off_day = "Weekly Off"
        record = records.get(employee.name)
        shift_assignment = _effective_assignment("Shift Assignment", employee.name, employee.company, day)
        shift_name = (shift_assignment.shift_type if shift_assignment else None) or (record.shift_type if record else None) or (schedule_day.shift_type if schedule_day else None) or (schedule.default_shift_type if assignment else None)
        if shift_name and shift_name not in shifts:
            shifts[shift_name] = employee_gateway.get_value("Shift Type", shift_name, ["shift_name", "start_time", "end_time", "is_overnight_shift", "begin_check_in_before_shift_start_time", "allow_check_out_after_shift_end_time"], as_dict=True)
        shift = shifts.get(shift_name)
        checkin = first_punch.get(employee.name)
        status = display_status(record, checkin or last_out.get(employee.name),
            _approved_attendance_request(employee.name, day), _approved_leave(employee.name, day),
            off_day, bool(schedule_day), historical_day_complete(day, shift))
        correction = corrections.get(record.regularization_request) if record else None
        effective_in, effective_out, time_source = effective_times(record, checkin, last_out.get(employee.name), correction)
        rows.append({"employee": employee.name, "employee_name": employee.full_name,
                     "company": employee.company, "department": departments.get(employee.department, ""),
                     "status": status, "first_checkin": effective_in, "last_checkout": effective_out,
                     "time_source": time_source, "day_type": off_day, "original_checkin": checkin,
                     "original_checkout": last_out.get(employee.name),
                     "employee_code": employee.employee_code,
                     "shift": shift.shift_name if shift else None,
                     "working_hours": record.working_hours if record else None,
                     "attendance": record.name if record else None})
    return {"date": day, "company": company, "employees": rows}


@frappe.whitelist()
def get_workspace_overview():
    """Manager-only dashboard; all counts are restricted to the allowed company."""
    company = allowed_company()
    attendance = get_attendance(company)
    pending = get_pending_tasks(company)
    holidays = get_holidays(company=company)["holidays"]
    return {"attendance": attendance, "pending": pending,
            "holidays": [h for h in holidays if getdate(h["holiday_date"]) >= getdate(today())]}


def get_pending_tasks(company):
    """Use the same permission-aware filters for the count and its destination list."""
    approval = {"status": "Pending Approval"}
    definitions = [
        ("Leave Application", "Leave requests", "Approvals", "Review and approve employee leave", approval),
        ("Attendance Regularization", "Attendance corrections", "Approvals", "Review missed or incorrect punches", approval),
        ("Attendance Request", "Work arrangements", "Approvals", "Review work from home and on-duty requests", approval),
        ("Holiday Work Request", "Comp-off / holiday work", "Approvals", "Review extra-work benefit requests", approval),
        ("Employee Profile Change Request", "Profile changes", "Approvals", "Review employee detail changes", {"status": "Pending Review"}),
        ("Salary Structure Assignment", "Salary setup to complete", "Follow-up work", "Review and save employee salary setup", {"status": ["in", ["Draft", "Rejected", "Pending Approval"]]}),
        ("Additional Salary", "Salary adjustments", "Follow-up work", "Activate additional earnings or deductions", {"status": ["in", ["Draft", "Rejected", "Pending Approval"]]}),
        ("Payroll Tax Declaration", "Tax declarations", "Approvals", "Review employee tax declarations", approval),
        ("Payroll Rule", "Payroll rules", "Follow-up work", "Activate payroll calculation rules", {"status": ["in", ["Draft", "Rejected", "Pending Approval"]]}),
        ("Employee Profile Change Request", "Apply approved profile changes", "Follow-up work", "Update employee details and mark the request Applied", {"status": "Approved"}),
        ("Attendance Regularization", "Apply approved corrections", "Follow-up work", "Complete approved attendance corrections", {"status": "Approved"}),
        ("Attendance Request", "Apply approved work arrangements", "Follow-up work", "Complete approved attendance requests", {"status": "Approved"}),
        ("Leave Balance Adjustment", "Leave balance corrections", "Follow-up work", "Review draft balance adjustments", {"status": "Draft"}),
        ("Attendance", "Attendance issues", "Follow-up work", "Resolve daily attendance exceptions", {"processing_status": "Exception"}),
        ("Attendance Period", "Attendance periods to close", "Follow-up work", "Process and close completed attendance periods", {"status": ["in", ["Open", "Reopened"]], "to_date": ["<", today()]}),
        ("Employee Separation", "Employee HRO exits & settlement", "Follow-up work", "Complete clearance, settlement and payment", {"status": ["in", ["Draft", "Clearance In Progress", "Cleared", "Settlement Approved"]]}),
        ("Payroll Entry", "Payroll to complete", "Follow-up work", "Continue payroll review, submission or payment", {"status": ["in", ["Draft", "Calculated", "Generated", "Reviewed", "Approved", "Submitted"]]}),
    ]
    tasks = []
    for doctype, label, group, hint, filters in definitions:
        if not employee_gateway.has_permission(doctype, "read"):
            continue
        filters = dict(filters, company=company, docstatus=["<", 2])
        result = employee_gateway.get_list(doctype, filters=filters, fields=["count(name) as total"])
        tasks.append({"doctype": doctype, "label": label, "group": group, "hint": hint,
                      "count": int(result[0].total) if result else 0, "filters": filters})
    tasks.extend(_pending_employee_setup(company))
    return tasks


def _pending_employee_setup(company):
    if not employee_gateway.has_permission("Employee HRO", "read"):
        return []
    people = employee_gateway.get_list("Employee HRO", filters={"company": company, "status": ["in", ["Active", "On Leave"]]},
                             fields=["name", "current_company_joining_date", "last_working_date"], limit_page_length=0)
    people = [person for person in people if not person.last_working_date or getdate(person.last_working_date) >= getdate(today())]
    tasks = []
    for doctype, label, start, end, statuses in [
        ("Work Schedule Assignment", "Missing working days", "from_date", "to_date", ["Active"]),
        ("Shift Assignment", "Missing shift timings", "from_date", "to_date", ["Active"]),
        ("Leave Policy Assignment", "Missing leave policy", "from_date", "to_date", ["Active"]),
        ("Salary Structure Assignment", "Missing salary setup", "from_date", "to_date", ["Approved", "Active"]),
        ("Employee Payroll Profile", "Missing payment setup", "effective_from", "effective_to", ["Active"]),
    ]:
        if not employee_gateway.has_permission(doctype, "read"):
            continue
        assignments = employee_gateway.get_list(doctype, filters={"company": company, "status": ["in", statuses], "docstatus": 1 if doctype == "Shift Assignment" else ["<", 2]},
                                      fields=["employee", start, end], limit_page_length=0)
        by_employee = {}
        for row in assignments:
            by_employee.setdefault(row.employee, []).append(row)
        missing = []
        for person in people:
            day = max(getdate(today()), getdate(person.current_company_joining_date))
            if not any(row.get(start) and getdate(row[start]) <= day and (not row.get(end) or getdate(row[end]) >= day)
                       for row in by_employee.get(person.name, [])):
                missing.append(person.name)
        tasks.append({"doctype": "Employee", "label": label, "group": "Employee HRO setup", "count": len(missing),
                      "hint": "Open employees who need this assignment; checked for today or their joining date",
                      "filters": {"company": company, "name": ["in", missing or [""]]}})
    return tasks


@frappe.whitelist()
def get_onboarding_overview(employee):
    company = allowed_company()
    person = employee_gateway.get_doc("Employee HRO", employee)
    person.check_permission("read")
    if person.company != company:
        frappe.throw(_("You can only view your assigned company."), frappe.PermissionError)
    day = max(getdate(today()), getdate(person.current_company_joining_date))
    steps = []
    for doctype, label, start_field, end_field, statuses in [
        ("Work Schedule Assignment", "Working days", "from_date", "to_date", ["Active"]),
        ("Shift Assignment", "Shift timings", "from_date", "to_date", ["Active"]),
        ("Leave Policy Assignment", "Leave policy", "from_date", "to_date", ["Active"]),
        ("Salary Structure Assignment", "Salary setup", "from_date", "to_date", ["Approved", "Active"]),
        ("Employee Payroll Profile", "Payment & deductions", "effective_from", "effective_to", ["Active"]),
    ]:
        records = employee_gateway.get_all(doctype, filters={"employee": employee, "company": company,
            "status": ["in", statuses], start_field: ["<=", day],
            **({"docstatus": 1} if doctype == "Shift Assignment" else {})}, fields=["name", end_field])
        complete = any(not row.get(end_field) or getdate(row.get(end_field)) >= day for row in records)
        steps.append({"doctype": doctype, "label": label, "complete": complete})
    return {"steps": steps, "date": day}
