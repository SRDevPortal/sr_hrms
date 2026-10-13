from unittest.mock import patch

import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, today

from sr_hrms.api.device import ingest_punches
from sr_hrms.services.attendance.processor import run_attendance_processing
from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestDeviceAttendance(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Device")
        self.masters = create_company_masters(self.company)
        self.employee = create_employee(self.company, self.masters)
        self.attendance_date = self._previous_weekday()
        self.policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Device Test Policy",
                "company": self.company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
                "checkin_pairing_method": "First IN / Last OUT",
            }
        ).insert(ignore_permissions=True)
        self.shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
                "shift_name": "Device Test Shift",
                "company": self.company.name,
                "attendance_policy": self.policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        self.schedule = self._schedule()
        frappe.get_doc(
            {
                "doctype": "Work Schedule Assignment HRO",
                "employee": self.employee.name,
                "work_schedule": self.schedule.name,
                "from_date": add_days(self.attendance_date, -30),
                "status": "Active",
            }
        ).insert(ignore_permissions=True)
        self.device = frappe.get_doc(
            {
                "doctype": "Attendance Device HRO",
                "device_name": "Test Entrance Device",
                "device_identifier": f"TEST-{frappe.generate_hash(length=6)}",
                "company": self.company.name,
                "connection_type": "Push API",
                "time_zone": frappe.db.get_single_value("System Settings", "time_zone") or "UTC",
                "process_after_sync": 0,
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Employee Biometric Mapping HRO",
                "employee": self.employee.name,
                "attendance_device": self.device.name,
                "biometric_user_id": "BIO-001",
                "valid_from": add_days(self.attendance_date, -30),
            }
        ).insert(ignore_permissions=True)

    def test_device_sync_is_idempotent_and_generates_attendance(self):
        punches = [
            {
                "transaction_id": "TX-IN",
                "biometric_user_id": "BIO-001",
                "timestamp": f"{self.attendance_date} 09:00:00",
                "log_type": "IN",
            },
            {
                "transaction_id": "TX-OUT",
                "biometric_user_id": "BIO-001",
                "timestamp": f"{self.attendance_date} 18:00:00",
                "log_type": "OUT",
            },
        ]
        first = ingest_punches(self.device.name, punches, "SYNC-001")
        second = ingest_punches(self.device.name, punches, "SYNC-002")
        self.assertEqual(first["imported_count"], 2)
        self.assertEqual(second["duplicate_count"], 2)

        log_name = run_attendance_processing(
            self.company.name,
            self.attendance_date,
            self.attendance_date,
            employee=self.employee.name,
            trigger_type="Import",
        )
        attendance = frappe.get_doc(
            "Attendance HRO",
            {"employee": self.employee.name, "attendance_date": self.attendance_date},
        )
        self.assertEqual(attendance.attendance_status, "Present")
        self.assertEqual(attendance.working_hours, 9)
        self.assertEqual(attendance.processing_log, log_name)

    def test_employee_can_punch_in_and_out_on_different_company_devices(self):
        second = frappe.get_doc(dict(doctype="Attendance Device HRO", company=self.company.name,
            device_name="Second entrance", device_identifier="SECOND-"+frappe.generate_hash(length=6),
            time_zone=self.device.time_zone, process_after_sync=0)).insert()
        frappe.get_doc(dict(doctype="Employee Biometric Mapping HRO", employee=self.employee.name,
            attendance_device=second.name, biometric_user_id="00042",
            valid_from=add_days(self.attendance_date, -1))).insert()
        incoming = dict(transaction_id="SAME-ID", biometric_user_id="BIO-001",
                        timestamp=f"{self.attendance_date} 09:00:00", log_type="IN")
        outgoing = dict(transaction_id="SAME-ID", biometric_user_id="00042",
                        timestamp=f"{self.attendance_date} 18:00:00", log_type="OUT")
        self.assertEqual(ingest_punches(self.device.name, [incoming], "CROSS-IN")["imported_count"], 1)
        self.assertEqual(ingest_punches(second.name, [outgoing], "CROSS-OUT")["imported_count"], 1)
        run_attendance_processing(self.company.name, self.attendance_date, self.attendance_date,
                                 employee=self.employee.name)
        row = frappe.db.get_value("Attendance HRO", {"employee": self.employee.name,
            "attendance_date": self.attendance_date}, ["attendance_status", "working_hours"], as_dict=True)
        self.assertEqual(row.attendance_status, "Present")
        self.assertEqual(row.working_hours, 9)
        self.assertEqual(ingest_punches(second.name, [outgoing], "RETRY-OUT")["duplicate_count"], 1)

    def test_transaction_id_cannot_change_punch_on_new_batch(self):
        punch = dict(transaction_id="CONFLICT-1", biometric_user_id="BIO-001",
                     timestamp=f"{self.attendance_date} 09:00:00", log_type="IN")
        first = ingest_punches(self.device.name, [punch], "ORIGINAL")
        self.assertEqual(first["imported_count"], 1)
        changed = dict(punch, timestamp=f"{self.attendance_date} 10:00:00")
        result = ingest_punches(self.device.name, [changed], "CHANGED")
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["duplicate_count"], 0)
        self.assertEqual(frappe.db.count("Employee Checkin HRO", {"employee": self.employee.name}), 1)

    def test_single_pair_reverse_download_and_extra_punches(self):
        def punch(identity, hour, kind):
            return dict(transaction_id=identity, biometric_user_id='BIO-001',
                        timestamp=f'{self.attendance_date} {hour}:00:00', log_type=kind)
        result = ingest_punches(self.device.name, [punch('orphan', '08', 'OUT')], 'ORPHAN')
        self.assertEqual(result['failed_count'], 1)
        result = ingest_punches(self.device.name, [punch('out','18','OUT'), punch('in','09','IN')], 'REVERSED')
        self.assertEqual(result['imported_count'], 2)
        result = ingest_punches(self.device.name, [punch('extra-in','19','IN'), punch('extra-out','20','OUT')], 'EXTRA')
        self.assertEqual(result['failed_count'], 2)
        self.assertEqual(frappe.db.count('Employee Checkin HRO', {'employee':self.employee.name}), 2)

    def test_changed_retry_payload_is_rejected(self):
        punch = {"transaction_id": "RETRY", "biometric_user_id": "BIO-001",
                 "timestamp": f"{self.attendance_date} 09:00:00", "log_type": "IN"}
        first = ingest_punches(self.device.name, [punch], "HASH-RETRY")
        self.assertEqual(ingest_punches(self.device.name, [punch], "HASH-RETRY"), first)
        with self.assertRaises(frappe.ValidationError):
            ingest_punches(self.device.name, [{**punch, "log_type": "OUT"}], "HASH-RETRY")

    def test_same_vendor_identifier_in_two_companies_does_not_drop_punches(self):
        company = create_company("Collision")
        employee = create_employee(company, create_company_masters(company))
        device = frappe.get_doc({"doctype": "Attendance Device HRO", "company": company.name,
                                "device_name": "Other entrance", "device_identifier": self.device.device_identifier,
                                "time_zone": self.device.time_zone, "process_after_sync": 0}).insert()
        frappe.get_doc({"doctype": "Employee Biometric Mapping HRO", "employee": employee.name,
                        "attendance_device": device.name, "biometric_user_id": "BIO-001",
                        "valid_from": add_days(self.attendance_date, -30)}).insert()
        punch = {"transaction_id": "COLLISION", "biometric_user_id": "BIO-001",
                 "timestamp": f"{self.attendance_date} 09:00:00", "log_type": "IN"}
        self.assertEqual(ingest_punches(self.device.name, [punch], "COLLISION")["imported_count"], 1)
        self.assertEqual(ingest_punches(device.name, [punch], "COLLISION")["imported_count"], 1)

    def test_unknown_biometric_user_is_recorded_as_sync_error(self):
        result = ingest_punches(
            self.device.name,
            [
                {
                    "transaction_id": "UNKNOWN-1",
                    "biometric_user_id": "UNKNOWN",
                    "timestamp": f"{self.attendance_date} 09:00:00",
                    "log_type": "IN",
                }
            ],
            "SYNC-UNKNOWN",
        )
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["status"], "Completed with Errors")

    def test_failed_row_rolls_back_its_writes_and_next_row_can_import(self):
        from sr_hrms.api import device as device_api

        real_import = device_api._import_punch

        def import_then_fail(device, punch):
            result = real_import(device, punch)
            if punch["transaction_id"] == "ROLLBACK-IN":
                raise frappe.ValidationError("Simulated failure after checkin insertion")
            return result

        punches = [
            {"transaction_id": "ROLLBACK-IN", "biometric_user_id": "BIO-001",
             "timestamp": f"{self.attendance_date} 09:00:00", "log_type": "IN"},
            {"transaction_id": "KEEP-OUT", "biometric_user_id": "BIO-001",
             "timestamp": f"{self.attendance_date} 18:00:00", "log_type": "OUT"},
        ]
        with patch.object(device_api, "_import_punch", side_effect=import_then_fail):
            result = ingest_punches(self.device.name, punches, "SYNC-ROLLBACK")
        self.assertEqual(result["failed_count"], 2)
        self.assertEqual(result["imported_count"], 0)
        rows = frappe.get_all("Employee Checkin HRO", filters={"employee": self.employee.name},
                              fields=["log_type"])
        self.assertEqual(rows, [])
        corrected = ingest_punches(self.device.name, punches, "SYNC-CORRECTED")
        self.assertEqual(corrected["imported_count"], 2)

    def test_rejected_offset_timestamp_is_stored_in_site_timezone(self):
        from sr_hrms.api.device import _normalize_punch_time

        stamp = f"{self.attendance_date}T09:00:00+05:30"
        result = ingest_punches(self.device.name, [{
            "transaction_id": "OFFSET-UNKNOWN", "biometric_user_id": "UNKNOWN",
            "timestamp": stamp, "log_type": "IN",
        }], "SYNC-OFFSET-ERROR")
        self.assertEqual(result["failed_count"], 1)
        log = frappe.get_doc("Device Sync Log HRO", result["sync_log"])
        self.assertEqual(log.sync_errors[0].punch_time, _normalize_punch_time(stamp, self.device.time_zone))

    def test_hr_can_filter_problem_logs_when_device_title_is_joined(self):
        result = ingest_punches(
            self.device.name,
            [
                {
                    "transaction_id": "UNKNOWN-LIST-1",
                    "biometric_user_id": "UNKNOWN-LIST",
                    "timestamp": f"{self.attendance_date} 09:00:00",
                    "log_type": "IN",
                }
            ],
            "SYNC-UNKNOWN-LIST",
        )
        hr_manager = create_user("HR Manager HRO")
        assign_company(hr_manager, self.company)
        frappe.clear_cache(user=hr_manager.name)
        frappe.set_user(hr_manager.name)

        rows = frappe.get_list(
            "Device Sync Log HRO",
            filters={"status": ["in", ["Failed", "Completed with Errors"]]},
            fields=[
                "`tabDevice Sync Log HRO`.`name`",
                "`tabDevice Sync Log HRO`.`company`",
                "attendance_device.device_name as attendance_device_device_name",
            ],
            limit_page_length=0,
        )

        self.assertIn(result["sync_log"], {row.name for row in rows})

    def test_guest_and_inactive_device_are_rejected(self):
        frappe.set_user("Guest")
        try:
            with self.assertRaises((frappe.AuthenticationError, frappe.PermissionError)):
                ingest_punches(
                    self.device.name,
                    [{"transaction_id": "GUEST", "biometric_user_id": "BIO-001"}],
                    "SYNC-GUEST",
                )
        finally:
            frappe.set_user("Administrator")

        self.device.status = "Inactive"
        self.device.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            ingest_punches(
                self.device.name,
                [
                    {
                        "transaction_id": "INACTIVE",
                        "biometric_user_id": "BIO-001",
                        "timestamp": f"{self.attendance_date} 09:00:00",
                        "log_type": "IN",
                    }
                ],
                "SYNC-INACTIVE",
            )

    def test_invalid_batch_and_mapping_overlap_are_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ingest_punches(self.device.name, [], "SYNC-EMPTY")

        invalid = ingest_punches(
            self.device.name,
            [
                {
                    "transaction_id": "BAD-LOG-TYPE",
                    "biometric_user_id": "BIO-001",
                    "timestamp": f"{self.attendance_date} 09:00:00",
                    "log_type": "BREAK",
                }
            ],
            "SYNC-BAD-LOG-TYPE",
        )
        self.assertEqual(invalid["failed_count"], 1)

        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Employee Biometric Mapping HRO",
                    "employee": self.employee.name,
                    "attendance_device": self.device.name,
                    "biometric_user_id": "BIO-001",
                    "valid_from": add_days(self.attendance_date, -10),
                }
            ).insert(ignore_permissions=True)

    def test_overnight_shift_uses_next_day_out_punch(self):
        self.shift.start_time = "22:00:00"
        self.shift.end_time = "06:00:00"
        self.shift.save(ignore_permissions=True)
        next_date = add_days(self.attendance_date, 1)
        ingest_punches(
            self.device.name,
            [
                {
                    "transaction_id": "NIGHT-IN",
                    "biometric_user_id": "BIO-001",
                    "timestamp": f"{self.attendance_date} 22:00:00",
                    "log_type": "IN",
                },
                {
                    "transaction_id": "NIGHT-OUT",
                    "biometric_user_id": "BIO-001",
                    "timestamp": f"{next_date} 06:00:00",
                    "log_type": "OUT",
                },
            ],
            "SYNC-NIGHT",
        )
        run_attendance_processing(
            self.company.name,
            self.attendance_date,
            self.attendance_date,
            employee=self.employee.name,
            trigger_type="Import",
        )
        attendance_name = frappe.db.get_value(
            "Attendance HRO",
            {"employee": self.employee.name, "attendance_date": self.attendance_date},
        )
        attendance = frappe.get_doc("Attendance HRO", attendance_name)
        self.assertEqual(attendance.attendance_status, "Present")
        self.assertEqual(attendance.working_hours, 8)

    def test_off_day_regularization_records_hours_before_marking_applied(self):
        day = frappe.utils.getdate(self.attendance_date)
        while day.strftime("%A") != "Sunday":
            day = frappe.utils.getdate(add_days(day, -1))
        request = frappe.get_doc(dict(doctype="Attendance Regularization HRO",
            employee=self.employee.name, attendance_date=day, request_type="Missing OUT",
            requested_in_time=f"{day} 09:00:00", requested_out_time=f"{day} 18:00:00",
            reason="Regression: off-day worked hours")).insert(ignore_permissions=True)
        request.submit_for_approval()
        with patch("frappe.enqueue"):
            request.approve()
        run_attendance_processing(self.company.name, day, day, employee=self.employee.name,
                                  trigger_type="Recalculation")
        row = frappe.get_doc("Attendance HRO", {"employee": self.employee.name, "attendance_date": day})
        request.reload()
        self.assertEqual(row.attendance_status, "Weekly Off")
        self.assertEqual(row.working_hours, 9)
        self.assertEqual(row.source, "Regularization")
        self.assertEqual(row.regularization_request, request.name)
        self.assertEqual(request.status, "Applied")
        run_attendance_processing(self.company.name, day, day, employee=self.employee.name,
                                  trigger_type="Recalculation")
        row.reload()
        self.assertEqual(row.regularization_request, request.name)
        self.assertEqual(row.working_hours, 9)

    def _schedule(self):
        weekdays = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
        return frappe.get_doc(
            {
                "doctype": "Work Schedule HRO",
                "schedule_name": "Device Test Five-Day Schedule",
                "company": self.company.name,
                "schedule_type": "Weekly",
                "cycle_length_weeks": 1,
                "default_shift_type": self.shift.name,
                "schedule_days": [
                    {
                        "cycle_week_number": 1,
                        "day_of_week": day,
                        "is_working_day": int(day in weekdays),
                        "shift_type": self.shift.name if day in weekdays else None,
                        "expected_working_hours": 8 if day in weekdays else 0,
                    }
                    for day in (
                        "Monday",
                        "Tuesday",
                        "Wednesday",
                        "Thursday",
                        "Friday",
                        "Saturday",
                        "Sunday",
                    )
                ],
            }
        ).insert(ignore_permissions=True)

    def _previous_weekday(self):
        day = frappe.utils.getdate(add_days(today(), -1))
        while day.strftime("%A") in {"Saturday", "Sunday"}:
            day = frappe.utils.getdate(add_days(day, -1))
        return day
