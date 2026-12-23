"""Review and apply missing attendance only. Each ticket belongs to one user and company."""

import re
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_last_day, getdate, today

from sr_hrms.api import manual_attendance as manual
from sr_hrms.services.attendance.automation import financial_lock
from sr_hrms.services.attendance.processor import _shift_window

STATES = ("Present", "Half Day", "Absent")


@frappe.whitelist()
def roster(to_date):
    company, day = manual.scope(to_date)
    return frappe.get_all(
        "Employee",
        filters={"company": company, "date_of_joining": ["<=", day]},
        fields=["name", "employee_name", "employee_number", "department"],
        order_by="employee_name asc",
    )


@frappe.whitelist(methods=["POST"])
def monthly_register(month):
    """Return recorded attendance only. Empty cells still need a schedule and payroll review."""
    if not isinstance(month, str) or not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", month):
        frappe.throw("Choose a valid month.")
    company, first = manual.scope(month + "-01")
    last = get_last_day(first)
    cutoff = min(last, getdate(today()))
    people = frappe.get_all(
        "Employee",
        filters={"company": company, "date_of_joining": ["<=", cutoff]},
        fields=["name", "employee_name", "employee_number", "department", "date_of_joining",
                "status", "custom_sr_status", "relieving_date", "custom_sr_last_working_date"],
        order_by="employee_name asc, name asc",
    )
    staff = {}
    for person in people:
        status, end = manual.attendance_employment(person)
        if end and getdate(end) < first:
            continue
        staff[person.name] = dict(
            name=person.name, employee_name=person.employee_name, employee_number=person.employee_number,
            department=person.department, start=str(person.date_of_joining),
            end=str(min(getdate(end), cutoff) if end else cutoff),
            active=status in ("Active", "On Leave", "Exited"), records={},
        )
    if staff:
        rows = manual.employee_gateway.get_all(
            "Attendance",
            filters={"company": company, "attendance_date": ["between", [first, last]], "docstatus": ["!=", 2]},
            fields=["employee", "attendance_date", "attendance_status", "processing_status",
                    "working_hours", "custom_sr_pending_status"],
        )
        for row in rows:
            if row.employee not in staff:
                continue
            status = row.attendance_status or "Needs Review"
            if row.custom_sr_pending_status:
                status = "Needs Review"
            elif status in ("Holiday HRO", "Weekly Off") and (row.working_hours or 0) > 0:
                status = "Present"
            records = staff[row.employee]["records"]
            key = str(row.attendance_date)
            records[key] = dict(
                status="Needs Review" if key in records else status,
                locked=row.processing_status == "Locked",
                hours=row.working_hours,
            )
    return dict(employees=list(staff.values()), first=str(first), last=str(last), cutoff=str(cutoff))


def _change(row, day, employee, reason):
    status = row.get("status")
    if status not in STATES:
        frappe.throw("Select Present, Half Day or Absent.")
    change = dict(employee=employee, status=status, reason=reason)
    if status == "Absent":
        return change
    for field in ("manual_in", "manual_out"):
        value = row.get(field)
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            frappe.throw("Enter both IN and OUT in 24-hour time.")
        date = day + timedelta(days=int(field == "manual_out" and row.get("overnight") in (1, "1")))
        change[field] = f"{date} {value}:00"
    minutes = str(row.get("break_minutes") or 0)
    if not minutes.isdigit() or len(minutes) > 4 or int(minutes) >= 1440:
        frappe.throw("Use whole unpaid break minutes from 0 to 1439.")
    change["break_minutes"] = int(minutes)
    return change


def _check(company, employee, day, raw, reason):
    result = dict(employee=employee, date=str(day), state="Blocked", existing="Not marked")
    try:
        record = manual.employee_gateway.get_value(
            "Attendance",
            {"employee": employee, "attendance_date": day},
            ["attendance_status", "processing_status"],
            as_dict=True,
        )
        if record:
            result.update(existing=record.attendance_status, state="Skipped", message="Already marked")
            if record.processing_status == "Locked":
                result.update(state="Blocked", message="Attendance locked")
            return result
        manual.ensure_period_is_open(company, day, employee=employee)
        financial_lock(employee, day)
        _, schedule, pattern, shift, blocked = manual.context(employee, company, day)
        if blocked:
            return dict(result, message=blocked)
        result["shift"] = shift.name if shift else ""
        if manual._is_holiday(schedule.holiday_list, day) or not pattern.is_working_day:
            return dict(result, state="Skipped", message="Holiday or weekly off")
        if not shift:
            return dict(result, message="Missing shift")
        for dt in (
            "Short Leave Request",
            "Early Departure Request",
            "Attendance Regularization",
            "Attendance Permission Request",
        ):
            if frappe.db.exists(
                dt,
                {
                    "employee": employee,
                    "attendance_date": day,
                    "status": ["in", ["Pending Approval", "Approved"]],
                },
            ):
                return dict(result, message="Review " + dt)
        for dt in ("Leave Application", "Attendance Request"):
            if frappe.db.exists(
                dt,
                {
                    "employee": employee,
                    "from_date": ["<=", day],
                    "to_date": [">=", day],
                    "status": ["in", ["Pending Approval", "Open"]],
                },
            ):
                return dict(result, message="Review pending " + dt)
        change = _change(raw, day, employee, reason)
        _, _, start, end = _shift_window(day, shift)
        start = min(start, get_datetime(str(day)))
        end = max(end, get_datetime(str(day)) + timedelta(days=1, microseconds=-1))
        if change.get("manual_in"):
            if frappe.db.exists(
                "Attendance",
                {
                    "employee": employee,
                    "manual_in_time": ["<", change["manual_out"]],
                    "manual_out_time": [">", change["manual_in"]],
                    "docstatus": ["!=", 2],
                },
            ):
                return dict(result, message="Overlaps another manual attendance interval")
            start = min(start, manual.get_datetime(change["manual_in"]))
            end = max(end, manual.get_datetime(change["manual_out"]))
        if frappe.db.exists("Employee Checkin", {"employee": employee, "time": ["between", [start, end]]}):
            return dict(result, state="Skipped", message="Recorded punches require individual review")
        review = manual.review_changes(str(day), [change])
        if review["errors"]:
            return dict(result, message=review["errors"][0]["message"])
        new = review["preview"][0]["new"]
        return dict(result, state="Ready", proposed=new, quote=review["quote"], change=change)
    except frappe.ValidationError as exc:
        frappe.clear_last_message()
        return dict(result, message=str(exc))


def _rows(values):
    if not isinstance(values, dict):
        frappe.throw("Enter the attendance range.")
    start, end = values.get("from_date"), values.get("to_date")
    company, first = manual.scope(start)
    _, last = manual.scope(end)
    if not 0 <= (last - first).days < 31:
        frappe.throw("Choose one to 31 consecutive days in chronological order.")
    employees = values.get("employees")
    if (
        not isinstance(employees, list)
        or not employees
        or any(not isinstance(x, str) or not x for x in employees)
    ):
        frappe.throw("Select employees.")
    if len(set(employees)) != len(employees) or len(employees) * ((last - first).days + 1) > 62:
        frappe.throw("Choose distinct employees and up to 62 employee dates per preview request.")
    reason = str(values.get("reason") or "").strip()
    if not reason or len(reason) > 400:
        frappe.throw("Enter a reason up to 400 characters.")
    batch = values.get("batch") or frappe.generate_hash(length=12)
    if not isinstance(batch, str) or not re.fullmatch("[a-zA-Z0-9]{12}", batch):
        frappe.throw("Invalid attendance batch.")
    reason = f"{reason} [Batch {batch}]"
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    if "selected_dates" in values:
        requested = values["selected_dates"]
        available = {str(day) for day in days}
        if (not isinstance(requested, list) or not requested or len(requested) > len(days)
                or any(not isinstance(d, str) or d not in available for d in requested)
                or len(set(requested)) != len(requested)):
            frappe.throw("Choose distinct dates within the selected period.")
        days = [day for day in days if str(day) in requested]
    overrides = values.get("overrides") or {}
    if not isinstance(overrides, dict) or any(not isinstance(v, dict) for v in overrides.values()):
        frappe.throw("Invalid attendance adjustments.")
    rows = []
    for employee in sorted(employees):
        if frappe.db.get_value("Employee", employee, "company") != company:
            frappe.throw("Employee outside this company.", frappe.PermissionError)
        manual.employee_gateway.get_doc("Employee HRO", employee, for_update=True)
        for day in days:
            key = f"{employee}|{day}"
            raw = {**values, **overrides.get(key, {})}
            if raw.get("exclude"):
                rows.append(dict(employee=employee, date=str(day), state="Skipped", message="Excluded"))
            else:
                item = _check(company, employee, day, raw, reason)
                if item["state"] == "Ready" and rows and rows[-1]["employee"] == employee:
                    previous_end = rows[-1].get("change", {}).get("manual_out")
                    current_start = item["change"].get("manual_in")
                    if previous_end and current_start and previous_end > current_start:
                        item = dict(
                            employee=employee,
                            date=str(day),
                            state="Blocked",
                            message="Overlaps the previous overnight entry",
                        )
                rows.append(item)
    return company, batch, rows


@frappe.whitelist(methods=["POST"])
def preview(values):
    values = frappe.parse_json(values)
    company, batch, rows = _rows(values)
    ticket = frappe.generate_hash(length=32)
    frappe.cache.set_value(
        "attendance_range:" + ticket,
        (company, frappe.session.user, batch, [r for r in rows if r["state"] == "Ready"]),
        expires_in_sec=900,
    )
    return dict(ticket=ticket, batch=batch, rows=rows)


@frappe.whitelist(methods=["POST"])
def apply(ticket):
    cached = frappe.cache.get_value("attendance_range:" + str(ticket))
    if not cached or cached[1] != frappe.session.user:
        frappe.throw("Preview expired. Review this range again.")
    company, _, batch, reviewed = cached
    if not reviewed:
        frappe.throw("No reviewed entries to apply.")
    saved, skipped = 0, []
    for row in reviewed:
        current, day = manual.scope(row["date"])
        if current != company:
            frappe.throw("Company changed.", frappe.PermissionError)
        employee = row["employee"]
        manual.employee_gateway.get_doc("Employee HRO", employee, for_update=True)
        change = row["change"]
        raw = dict(status=change["status"], break_minutes=change.get("break_minutes"))
        if change.get("manual_in"):
            raw.update(
                manual_in=change["manual_in"][11:16],
                manual_out=change["manual_out"][11:16],
                overnight=int(change["manual_out"][:10] != row["date"]),
            )
        fresh = _check(company, employee, day, raw, change["reason"])
        if fresh != row:
            skipped.append(
                dict(employee=employee, date=str(day), message=fresh.get("message") or "Preview changed")
            )
            continue
        result = manual.review_changes(row["date"], [change], save=1, quote=row["quote"])
        if result["errors"]:
            frappe.throw("Attendance changed during save. Preview again.")
        saved += result["saved"]
    frappe.cache.delete_value("attendance_range:" + str(ticket))
    return dict(saved=saved, skipped=skipped, batch=batch)
