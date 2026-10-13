from __future__ import annotations

import json
from datetime import datetime
from hashlib import sha256
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime

from sr_hrms.access.policies import get_user_company


@frappe.whitelist(methods=["POST"])
def ingest_punches(device, punches, sync_reference=None):
    """Import an idempotent batch of biometric punches using Frappe API authentication."""
    device_doc = frappe.get_doc("Attendance Device HRO", device, for_update=True)
    _authorize_device_request(device_doc)
    if device_doc.status != "Active":
        frappe.throw(_("Attendance Device HRO is not active."))

    punches = _parse_punches(punches)
    payload_hash = sha256(json.dumps(punches, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    sync_reference = (sync_reference or frappe.generate_hash(length=20)).strip()
    existing = frappe.db.get_value(
        "Device Sync Log HRO",
        {"attendance_device": device_doc.name, "sync_reference": sync_reference},
        "name",
        for_update=True,
    )
    if existing:
        previous = frappe.get_doc("Device Sync Log HRO", existing)
        if previous.payload_hash and previous.payload_hash != payload_hash:
            frappe.throw(_("Sync Reference was already used for a different payload."))
        return _sync_result(previous)

    sync_log = frappe.get_doc(
        {
            "doctype": "Device Sync Log HRO",
            "attendance_device": device_doc.name,
            "company": device_doc.company,
            "sync_reference": sync_reference,
            "payload_hash": payload_hash,
            "status": "Running",
            "started_on": now_datetime(),
            "total_received": len(punches),
        }
    ).insert(ignore_permissions=True)

    imported_dates = set()
    def chronological(row):
        try:
            return _normalize_punch_time(row.get("timestamp") or row.get("time"), device_doc.time_zone)
        except Exception:
            return datetime.max
    for row_number, raw_punch in enumerate(sorted(punches, key=chronological), start=1):
        savepoint = f"device_punch_{row_number}"
        frappe.db.savepoint(savepoint)
        try:
            result = _import_punch(device_doc, raw_punch)
            if result.duplicate:
                sync_log.duplicate_count = (sync_log.duplicate_count or 0) + 1
            else:
                sync_log.imported_count = (sync_log.imported_count or 0) + 1
                imported_dates.add(getdate(result.punch_time))
        except Exception as exc:
            frappe.db.rollback(save_point=savepoint)
            sync_log.failed_count = (sync_log.failed_count or 0) + 1
            sync_log.append("sync_errors", _sync_error(raw_punch, exc, device_doc.time_zone))

    sync_log.status = "Completed with Errors" if sync_log.failed_count else "Completed"
    sync_log.completed_on = now_datetime()
    sync_log.save(ignore_permissions=True)
    frappe.db.set_value(
        "Attendance Device HRO",
        device_doc.name,
        {"last_sync_on": sync_log.completed_on, "last_sync_status": sync_log.status},
        update_modified=False,
    )

    if imported_dates and device_doc.process_after_sync:
        frappe.enqueue(
            "sr_hrms.services.attendance.processor.run_attendance_processing",
            company=device_doc.company,
            from_date=add_days(min(imported_dates), -1),
            to_date=max(imported_dates),
            trigger_type="Import",
            queue="short",
            enqueue_after_commit=True,
            job_id=f"device-attendance::{sync_log.name}",
            deduplicate=True,
        )
    return _sync_result(sync_log)


def _authorize_device_request(device):
    user = frappe.session.user
    if user == "Guest":
        frappe.throw(_("Authentication is required."), frappe.AuthenticationError)
    if user == "Administrator" or user == device.integration_user:
        return
    roles = set(effective_roles(user))
    if roles & {"HR Manager HRO", "HR User HRO"} and get_user_company(user) == device.company:
        return
    frappe.throw(_("This user cannot submit punches for the device."), frappe.PermissionError)


def _parse_punches(punches):
    if isinstance(punches, str):
        try:
            punches = json.loads(punches)
        except json.JSONDecodeError:
            frappe.throw(_("Punches must be a valid JSON array."))
    if not isinstance(punches, list) or not punches:
        frappe.throw(_("Punches must be a non-empty array."))
    if len(punches) > 5000:
        frappe.throw(_("A device sync can contain at most 5000 punches."))
    return punches


def _import_punch(device, raw_punch):
    if not isinstance(raw_punch, dict):
        frappe.throw(_("Each punch must be an object."))
    transaction_id = str(raw_punch.get("transaction_id") or "").strip()
    biometric_user_id = str(raw_punch.get("biometric_user_id") or "").strip()
    raw_time = raw_punch.get("timestamp") or raw_punch.get("time")
    log_type = str(raw_punch.get("log_type") or "").strip().upper()
    if not transaction_id or not biometric_user_id or not raw_time:
        frappe.throw(_("Transaction ID, Biometric User ID, and Timestamp are required."))
    if log_type not in {"IN", "OUT"}:
        frappe.throw(_("Log Type must be IN or OUT."))

    punch_time = _normalize_punch_time(raw_time, device.time_zone)
    imported_record_id = "BIO-" + sha256(json.dumps([device.name, transaction_id]).encode()).hexdigest()
    legacy_record_id = f"{device.device_identifier}:{transaction_id}"
    if len(legacy_record_id) > 140:
        legacy_record_id = f"{device.device_identifier}:{sha256(transaction_id.encode()).hexdigest()}"
    previous = frappe.db.get_value(
        "Employee Checkin HRO",
        {"source": "Biometric", "company": device.company,
         "imported_record_id": ["in", [imported_record_id, legacy_record_id]]},
        ["name", "biometric_user_id", "time", "log_type"],
        as_dict=True,
        for_update=True,
    )
    if previous:
        if (previous.biometric_user_id != biometric_user_id
                or get_datetime(previous.time) != punch_time or previous.log_type != log_type):
            frappe.throw(_("Transaction ID was already imported with different punch details."))
        return frappe._dict(duplicate=True, punch_time=punch_time)

    mapping = _mapping_for_punch(device.name, biometric_user_id, getdate(punch_time))
    if not mapping:
        frappe.throw(_("No active biometric mapping exists for this punch."))
    frappe.get_doc(
        {
            "doctype": "Employee Checkin HRO",
            "employee": mapping.employee,
            "time": punch_time,
            "log_type": log_type,
            "source": "Biometric",
            "device_id": device.device_identifier,
            "biometric_user_id": biometric_user_id,
            "imported_record_id": imported_record_id,
            "latitude": raw_punch.get("latitude"),
            "longitude": raw_punch.get("longitude"),
            "location_description": raw_punch.get("location_description"),
        }
    ).insert(ignore_permissions=True)
    return frappe._dict(duplicate=False, punch_time=punch_time)


def _mapping_for_punch(device, biometric_user_id, punch_date):
    rows = frappe.get_all(
        "Employee Biometric Mapping HRO",
        filters={
            "attendance_device": device,
            "biometric_user_id": biometric_user_id,
            "status": "Active",
            "valid_from": ["<=", punch_date],
        },
        fields=["name", "employee", "company", "valid_to"],
        order_by="valid_from desc",
        limit_page_length=0,
    )
    for row in rows:
        if not row.valid_to or getdate(row.valid_to) >= punch_date:
            return row
    return None


def _normalize_punch_time(value, device_time_zone):
    try:
        parsed = get_datetime(value)
        device_zone = ZoneInfo(device_time_zone)
        system_zone = ZoneInfo(frappe.db.get_single_value("System Settings", "time_zone") or "UTC")
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        frappe.throw(_("Punch Timestamp or device time zone is invalid."))
    if not isinstance(parsed, datetime):
        frappe.throw(_("Punch Timestamp is invalid."))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=device_zone)
    return parsed.astimezone(system_zone).replace(tzinfo=None)


def _sync_error(raw_punch, exc, device_time_zone):
    raw_punch = raw_punch if isinstance(raw_punch, dict) else {}
    raw_time = raw_punch.get("timestamp") or raw_punch.get("time")
    try:
        punch_time = _normalize_punch_time(raw_time, device_time_zone) if raw_time else None
    except (TypeError, ValueError, frappe.ValidationError):
        punch_time = None
    return {
        "transaction_id": str(raw_punch.get("transaction_id") or "")[:140],
        "biometric_user_id": str(raw_punch.get("biometric_user_id") or "")[:140],
        "punch_time": punch_time,
        "error_type": "Validation Error" if isinstance(exc, frappe.ValidationError) else "Other",
        "error_message": str(exc)[:500],
    }


def _sync_result(sync_log):
    return {
        "sync_log": sync_log.name,
        "status": sync_log.status,
        "total_received": sync_log.total_received,
        "imported_count": sync_log.imported_count,
        "duplicate_count": sync_log.duplicate_count,
        "failed_count": sync_log.failed_count,
    }
