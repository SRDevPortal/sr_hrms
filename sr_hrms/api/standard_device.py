"""Device ingestion into native Employee Checkin using native permissions."""
import json
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone


@frappe.whitelist(methods=["POST"])
def ingest_punches(device, punches, sync_reference=None):
    if frappe.session.user == "Guest":
        frappe.throw("Authentication required", frappe.AuthenticationError)
    if not frappe.has_permission("Employee Checkin", "create"):
        frappe.throw("Employee Checkin create permission is required", frappe.PermissionError)
    if not isinstance(device, str) or not device.strip():
        frappe.throw("Device identifier is required")
    if isinstance(punches, str):
        punches = json.loads(punches)
    if not isinstance(punches, list) or not 1 <= len(punches) <= 1000:
        frappe.throw("Send between 1 and 1000 punches")
    if sync_reference:
        frappe.throw("Batch sync_reference is not supported by the standard endpoint; omit it. Punch retries are deduplicated.")
    result = {"imported_count": 0, "duplicate_count": 0, "checkins": []}
    for row in punches:
        if not isinstance(row, dict):
            frappe.throw("Every punch must be an object")
        kind = row.get("log_type") or row.get("punch_type")
        if kind not in {"IN", "OUT"}:
            frappe.throw("Punch type must be IN or OUT")
        raw_time = row.get("timestamp") or row.get("time")
        if not raw_time:
            frappe.throw("Punch timestamp is required")
        timestamp = get_datetime(raw_time)
        if timestamp.tzinfo:
            timestamp = timestamp.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
        filters = {"status": "Active"}
        if row.get("employee"):
            filters["name"] = row["employee"]
        elif row.get("biometric_user_id"):
            filters["attendance_device_id"] = str(row["biometric_user_id"])
        else:
            frappe.throw("Supply standard employee ID or biometric_user_id")
        employees = frappe.get_list("Employee", filters=filters, pluck="name", limit_page_length=2)
        if len(employees) != 1:
            frappe.throw("Punch must match exactly one accessible active Employee")
        employee = employees[0]
        employee_doc = frappe.get_doc("Employee", employee)
        employee_doc.check_permission("read")
        from sr_hrms.standard_company import validate
        validate(employee_doc)
        # Serialize concurrent retries for the same employee.
        frappe.db.sql("select name from `tabEmployee` where name=%s for update", employee)
        existing = frappe.db.get_value("Employee Checkin", {"employee": employee, "time": timestamp},
                                       ["name", "log_type"], as_dict=True)
        if existing:
            if existing.log_type != kind:
                frappe.throw("Conflicting punch type at the same employee timestamp")
            frappe.get_doc("Employee Checkin", existing.name).check_permission("read")
            result["duplicate_count"] += 1
            result["checkins"].append(existing.name)
            continue
        doc = frappe.get_doc(dict(doctype="Employee Checkin", employee=employee,
                                 time=timestamp, log_type=kind, device_id=device.strip())).insert()
        result["imported_count"] += 1
        result["checkins"].append(doc.name)
    return result
