"""Administrator-only staging exercise through the real SR HRMS ingestion pipeline.

Run using bench execute. These helpers are intentionally not HTTP-whitelisted.
Every run creates a separate synthetic company and never edits existing employees.
The caller owns commit/rollback; bench execute commits successful invocations.
"""

import frappe
from frappe.utils import add_days, getdate, today

from sr_hrms.api.device import ingest_punches
from sr_hrms.services.attendance.processor import run_attendance_processing
from sr_hrms.setup.simulated_punches import SCENARIOS, build_batch


def _require_staging():
    if frappe.session.user != "Administrator":
        frappe.throw("Only Administrator can run attendance simulation.", frappe.PermissionError)
    if not frappe.conf.get("hrms_allow_simulation"):
        frappe.throw("Enable hrms_allow_simulation only on a dedicated staging site.")


def _insert(doctype, **values):
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def run_simulation(attendance_date=None, prepare_only=False):
    """Create isolated fixtures and report actual results, including retry checks."""
    _require_staging()
    day = getdate(attendance_date or add_days(today(), -2))
    if day >= getdate(today()):
        frappe.throw("Choose a past date so the overnight shift has finished.")
    token = frappe.generate_hash(length=8).upper()
    company = _insert(
        "Company HRO", company_name=f"SR HRMS Simulation {token}",
        legal_name=f"SR HRMS Simulation {token}", abbreviation=f"S{token}",
        country="India", default_currency="INR",
    )
    masters = {}
    for field, doctype, label_field in (
        ("department", "Department HRO", "department_name"),
        ("designation", "Designation HRO", "designation_name"),
        ("employment_type", "Employment Type HRO", "employment_type_name"),
        ("work_location", "Work Location HRO", "location_name"),
        ("employee_grade", "Employee Grade HRO", "grade_name"),
    ):
        extra = {"location_type": "Office"} if field == "work_location" else {}
        masters[field] = _insert(
            doctype, company=company.name, **{label_field: "Simulation"}, **extra,
        ).name
    zone = frappe.db.get_single_value("System Settings", "time_zone") or "UTC"
    device = _insert(
        "Attendance Device HRO", company=company.name,
        device_identifier=f"SIM-F22-{token}", device_name=f"SIMULATED F22 {token}",
        vendor="Simulation", model="F22 planned; synthetic data", connection_type="Push API",
        status="Active", time_zone=zone, process_after_sync=0,
    )
    policy = _insert(
        "Attendance Policy HRO", company=company.name, policy_name="Simulation",
        minimum_hours_present=8, minimum_hours_half_day=4,
        missing_punch_action="Exception", checkin_pairing_method="First IN / Last OUT",
    )
    report = {
        "simulation": True, "company": company.name, "device": device.name,
        "attendance_date": str(day), "time_zone": zone, "scenarios": {},
        "physical_device_verified": False,
    }
    for number, scenario in enumerate(SCENARIOS, start=1):
        night = scenario == "overnight"
        shift = _insert(
            "Shift Type HRO", company=company.name, shift_name=f"Simulation {scenario}",
            attendance_policy=policy.name, start_time="22:00:00" if night else "09:00:00",
            end_time="06:00:00" if night else "18:00:00",
        )
        schedule = _insert(
            "Work Schedule HRO", company=company.name, schedule_name=f"Simulation {scenario}",
            schedule_type="Weekly", cycle_length_weeks=1, default_shift_type=shift.name,
            schedule_days=[{
                "cycle_week_number": 1, "day_of_week": weekday, "is_working_day": 1,
                "expected_working_hours": 8, "shift_type": shift.name,
            } for weekday in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")],
        )
        employee = _insert(
            "Employee HRO", company=company.name, employee_code=f"SIM-{number:03}",
            first_name="Simulation", last_name=scenario, status="Active",
            date_of_birth="1990-01-01", gender="Prefer not to say",
            original_joining_date=add_days(day, -30), current_company_joining_date=add_days(day, -30),
            **masters,
        )
        _insert(
            "Work Schedule Assignment HRO", employee=employee.name, work_schedule=schedule.name,
            from_date=add_days(day, -30), status="Active",
        )
        biometric_id = f"{number:05}"
        _insert(
            "Employee Biometric Mapping HRO", employee=employee.name, attendance_device=device.name,
            biometric_user_id=biometric_id, valid_from=add_days(day, -30), status="Active",
        )
        batch = build_batch(device.name, biometric_id, str(day), scenario, zone)
        if prepare_only:
            report["scenarios"][scenario] = {
                "employee": employee.name, "biometric_user_id": biometric_id, "batch": batch,
            }
            continue
        imported = ingest_punches(**batch)
        retry = ingest_punches(**batch)
        replay = ingest_punches(**{**batch, "sync_reference": batch["sync_reference"] + "-REPLAY"})
        log_name = run_attendance_processing(
            company.name, day, day, employee=employee.name, trigger_type="Import",
        )
        attendance = frappe.db.get_value(
            "Attendance HRO", {"employee": employee.name, "attendance_date": day},
            ["name", "attendance_status", "working_hours", "processing_status"], as_dict=True,
        )
        report["scenarios"][scenario] = {
            "employee": employee.name, "biometric_user_id": biometric_id,
            "batch": batch, "import": imported, "retry": retry, "replay": replay,
            "processing_log": log_name, "attendance": attendance,
            "retry_reused_log": retry["sync_log"] == imported["sync_log"],
        }
    # An unmapped enrolment is an intentional failure, retained in Device Sync Log HRO.
    unknown = build_batch(device.name, "UNMAPPED", str(day), time_zone=zone)
    if prepare_only:
        report["unmapped_batch"] = unknown
        return report
    report["unmapped_import"] = ingest_punches(**unknown)
    report["review_note"] = (
        "Missing-OUT attendance and unmapped import errors are intentional. "
        "Review results before payroll; this exercise does not close periods or approve payroll."
    )
    return report
