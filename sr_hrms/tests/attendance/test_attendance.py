from unittest.mock import patch

import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, get_first_day, today

from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee


class TestAttendance(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Attendance HRO")
        self.masters = create_company_masters(self.company)
        self.employee = create_employee(self.company, self.masters)
        self.policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Test Standard Policy",
                "company": self.company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        self.shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
                "shift_name": "Test General Shift",
                "company": self.company.name,
                "attendance_policy": self.policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        self.schedule = self._create_schedule("Test Five-Day Week")

    def _create_schedule(self, name):
        working_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
        return frappe.get_doc(
            {
                "doctype": "Work Schedule HRO",
                "schedule_name": name,
                "company": self.company.name,
                "schedule_type": "Weekly",
                "cycle_length_weeks": 1,
                "default_shift_type": self.shift.name,
                "schedule_days": [
                    {
                        "cycle_week_number": 1,
                        "day_of_week": day,
                        "is_working_day": int(day in working_days),
                        "shift_type": self.shift.name if day in working_days else None,
                        "expected_working_hours": 8 if day in working_days else 0,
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

    def test_five_day_schedule_has_two_weekly_offs(self):
        working = [row.day_of_week for row in self.schedule.schedule_days if row.is_working_day]
        weekly_offs = [row.day_of_week for row in self.schedule.schedule_days if not row.is_working_day]
        self.assertEqual(working, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
        self.assertEqual(weekly_offs, ["Saturday", "Sunday"])

    def test_overlapping_work_schedule_assignment_is_rejected(self):
        frappe.get_doc(
            {
                "doctype": "Work Schedule Assignment HRO",
                "employee": self.employee.name,
                "work_schedule": self.schedule.name,
                "from_date": today(),
                "status": "Active",
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Work Schedule Assignment HRO",
                    "employee": self.employee.name,
                    "work_schedule": self.schedule.name,
                    "from_date": add_days(today(), 1),
                    "status": "Active",
                }
            ).insert(ignore_permissions=True)

    def test_cross_company_shift_is_rejected(self):
        other_company = create_company("Other Attendance HRO")
        other_policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Other Policy",
                "company": other_company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        other_shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
                "shift_name": "Other Shift",
                "company": other_company.name,
                "attendance_policy": other_policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Shift Assignment HRO",
                    "employee": self.employee.name,
                    "shift_type": other_shift.name,
                    "from_date": today(),
                }
            ).insert(ignore_permissions=True)

    def test_one_attendance_per_employee_and_date(self):
        values = {
            "doctype": "Attendance HRO",
            "employee": self.employee.name,
            "attendance_date": today(),
            "attendance_status": "Present",
            "source": "Manual",
            "processing_status": "Processed",
        }
        frappe.get_doc(values).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(values).insert(ignore_permissions=True)

    def test_checkin_title_displays_time_and_log_type(self):
        checkin = frappe.get_doc(
            {
                "doctype": "Employee Checkin HRO",
                "employee": self.employee.name,
                "time": f"{today()} 09:05:00",
                "log_type": "IN",
                "source": "Manual",
            }
        ).insert(ignore_permissions=True)
        self.assertIn("09:05", checkin.checkin_title)
        self.assertTrue(checkin.checkin_title.endswith("- IN"))

    def _close_period(self, period):
        from sr_hrms.tests.shared.factories import close_attendance_period
        close_attendance_period(period)

    def test_closed_period_blocks_attendance(self):
        frappe.get_doc({"doctype": "Attendance HRO", "employee": self.employee.name,
                        "attendance_date": today(), "attendance_status": "Present", "source": "Manual",
                        "processing_status": "Processed"}).insert()
        frappe.get_doc({"doctype": "Work Schedule Assignment HRO", "employee": self.employee.name,
                        "work_schedule": self.schedule.name, "from_date": get_first_day(today())}).insert()
        period = frappe.get_doc(
            {
                "doctype": "Attendance Period HRO",
                "period_name": "Test Current Period",
                "company": self.company.name,
                "from_date": today(),
                "to_date": today(),
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Attendance Processing Log HRO",
                "company": self.company.name,
                "from_date": period.from_date,
                "to_date": period.to_date,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": frappe.utils.now_datetime(),
                "completed_on": frappe.utils.now_datetime(),
            }
        ).insert(ignore_permissions=True)
        self._close_period(period)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc({"doctype": "Employee Checkin HRO", "employee": self.employee.name,
                            "time": f"{today()} 18:00:00", "log_type": "OUT"}).insert()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Attendance HRO",
                    "employee": self.employee.name,
                    "attendance_date": today(),
                    "attendance_status": "Present",
                    "source": "Manual",
                    "processing_status": "Processed",
                }
            ).insert(ignore_permissions=True)

    def test_period_close_blocks_pending_request_and_reopen_requires_reason(self):
        frappe.get_doc({"doctype": "Attendance HRO", "employee": self.employee.name,
                        "attendance_date": today(), "attendance_status": "Present", "source": "Manual",
                        "processing_status": "Processed"}).insert()
        frappe.get_doc({"doctype": "Work Schedule Assignment HRO", "employee": self.employee.name,
                        "work_schedule": self.schedule.name, "from_date": get_first_day(today())}).insert()
        request = frappe.get_doc(
            {
                "doctype": "Attendance Request HRO",
                "employee": self.employee.name,
                "request_type": "Work From Home",
                "from_date": today(),
                "to_date": today(),
                "reason": "Pending request close test",
            }
        ).insert(ignore_permissions=True)
        request.submit_for_approval()
        period = frappe.get_doc(
            {
                "doctype": "Attendance Period HRO",
                "period_name": "Pending Request Period",
                "company": self.company.name,
                "from_date": today(),
                "to_date": today(),
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Attendance Processing Log HRO",
                "company": self.company.name,
                "from_date": period.from_date,
                "to_date": period.to_date,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": frappe.utils.now_datetime(),
                "completed_on": frappe.utils.now_datetime(),
            }
        ).insert(ignore_permissions=True)

        with self.assertRaises(frappe.ValidationError):
            self._close_period(period)
        request.reload()
        request.reject("Request not approved")
        self._close_period(period)
        with self.assertRaises(frappe.ValidationError):
            period.reopen_period()
        period.reopen_period("Approved attendance correction")
        self.assertEqual(period.status, "Reopened")

    def test_bulk_eligibility_uses_two_reads_for_large_company(self):
        from sr_hrms.services.attendance.processor import _attendance_attempts
        from frappe.utils import getdate
        start, end = getdate('2026-09-01'), getdate('2026-09-30')
        people = [frappe._dict(name=f'pending-{i}', company='A', status='Pending Onboarding',
                    current_company_joining_date=None, original_joining_date=None,
                    last_working_date=None) for i in range(600)]
        def person(name, company='A', joined='2026-09-01', last=None):
            return frappe._dict(name=name, company=company, status='Active',
                current_company_joining_date=joined, original_joining_date=joined,
                last_working_date=last)
        people += [person('active'), person('future', joined='2026-10-01'),
                   person('exited', last='2026-09-10'), person('transfer', company='B', joined='2026-09-16')]
        history = [frappe._dict(parent='transfer', company='A', from_date=start, to_date='2026-09-15')]
        with patch('frappe.get_all', side_effect=[history, people]) as reads:
            attempts = _attendance_attempts('A', start, end)
        self.assertEqual(reads.call_count, 2)
        from collections import Counter
        self.assertEqual(Counter(name for name, day in attempts), {'active': 30, 'exited': 10, 'transfer': 15})

    def test_period_day_batches_failure_retry_and_duplicate_delivery(self):
        from sr_hrms.services.attendance.period_processing import process_day
        period = frappe.get_doc(dict(doctype='Attendance Period HRO', company=self.company.name,
            period_name='Batch test', from_date=add_days(today(), -2), to_date=add_days(today(), -1))).insert()
        def completed(*args, **kwargs):
            return frappe.get_doc(dict(doctype='Attendance Processing Log HRO', company=self.company.name,
                from_date=args[1], to_date=args[2], trigger_type='Manual', status='Completed',
                started_on=frappe.utils.now_datetime())).insert().name
        with patch('frappe.enqueue') as enqueue:
            period.start_processing()
            first_run = period.processing_run
            first_day = str(period.next_processing_date)
            self.assertEqual(enqueue.call_args.kwargs['queue'], 'long')
            with patch('sr_hrms.services.attendance.period_processing.get_job_status', return_value='queued'):
                with self.assertRaises(frappe.ValidationError):
                    period.start_processing()
            with patch('sr_hrms.services.attendance.processor.run_attendance_processing', side_effect=completed) as process:
                process_day(period.name, first_run, first_day)
                period.reload()
                self.assertEqual(period.processed_days, 1)
                process_day(period.name, first_run, first_day)
                self.assertEqual(process.call_count, 1)
            from rq.timeouts import JobTimeoutException
            with patch('sr_hrms.services.attendance.processor.run_attendance_processing', side_effect=JobTimeoutException('test timeout')):
                process_day(period.name, first_run, str(period.next_processing_date))
            period.reload()
            self.assertEqual(period.status, 'Open')
            self.assertEqual(period.processing_state, 'Failed')
            self.assertIn('test timeout', period.processing_error)
            period.start_processing()
            process_day(period.name, first_run, first_day)
            period.reload()
            self.assertEqual(period.processed_days, 0)
            with patch('sr_hrms.services.attendance.processor.run_attendance_processing', side_effect=completed):
                while period.status == 'Processing':
                    process_day(period.name, period.processing_run, str(period.next_processing_date))
                    period.reload()
            self.assertEqual(period.processing_state, 'Completed')
            self.assertEqual(period.processed_days, 2)

    def test_period_retries_legacy_stuck_job_and_blocks_closing_writes(self):
        from sr_hrms.services.attendance.rules import ensure_period_is_open
        period = frappe.get_doc(dict(doctype='Attendance Period HRO', company=self.company.name,
            period_name='Legacy timeout', from_date=add_days(today(), -1), to_date=add_days(today(), -1))).insert()
        frappe.db.set_value('Attendance Period HRO', period.name, 'status', 'Processing')
        period.reload()
        with patch('frappe.enqueue'), patch('sr_hrms.services.attendance.period_processing.get_job_status', return_value='failed'):
            period.close_period()
        with self.assertRaises(frappe.ValidationError):
            ensure_period_is_open(self.company.name, period.from_date)
        period.to_date = today()
        with self.assertRaises(frappe.ValidationError):
            period.save()
