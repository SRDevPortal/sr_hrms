import unittest
from contextlib import ExitStack
from datetime import date
from unittest.mock import patch

import frappe
from sr_hrms.services.holiday_display import holiday_label
from sr_hrms.services.premium_week import eligible, required, assert_payable


class ReleaseGapTests(unittest.TestCase):
    def test_holiday_plain_text(self):
        self.assertEqual(holiday_label('<div><b>Gandhi Jayanti</b><br>National&nbsp;Holiday</div>'),
                         'Gandhi Jayanti National Holiday')
        self.assertEqual(holiday_label('Independence Day'), 'Independence Day')
        self.assertEqual(holiday_label(None), '')

    def test_holiday_untrusted_content(self):
        self.assertEqual(holiday_label('<script>alert(1)</script><style>x</style><img onerror="x">Republic Day'), 'Republic Day')
        self.assertEqual(holiday_label('&lt;img src=x&gt;'), '<img src=x>')  # caller must escape

    def test_holiday_api_normalizes_labels_without_changing_source(self):
        from sr_hrms.api.daily_overview import get_holidays
        source = frappe._dict(description='<div>Gandhi Jayanti</div>', holiday_date='2026-10-02', holiday_type='National')
        with patch('sr_hrms.api.daily_overview.allowed_company', return_value='C'), \
                patch('sr_hrms.services.employee_gateway.get_all', side_effect=[
                    [frappe._dict(name='L',holiday_list_name='India',company='C')], [source]]):
            result = get_holidays('2026-10-01','C')
        self.assertEqual(result['holidays'][0]['description'], 'Gandhi Jayanti')
        self.assertEqual(source.description, '<div>Gandhi Jayanti</div>')

    def test_half_day_work_uses_shift_threshold(self):
        from sr_hrms.services.premium_week import _half_day_worked
        with patch('sr_hrms.services.employee_gateway.get_doc', return_value=frappe._dict(shift_type='S')), \
                patch('sr_hrms.services.employee_gateway.get_value', side_effect=lambda dt,*args: 'P' if dt == 'Shift Type' else 5), \
                patch('sr_hrms.services.attendance.grace.benefit_hours', return_value=4.99) as hours:
            self.assertFalse(_half_day_worked('A'))
            hours.return_value=5
            self.assertTrue(_half_day_worked('A'))

    def boards(self, roles, read, configured=True):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch('sr_hrms.single_company.company', return_value='C' if configured else None))
        stack.enter_context(patch('sr_hrms.single_company.effective_roles', return_value=roles))
        stack.enter_context(patch('frappe.has_permission', return_value=read))
        return stack.enter_context(patch('frappe.desk.doctype.kanban_board.kanban_board.get_kanban_boards', return_value=['allowed']))

    def test_hr_without_board_permission_gets_empty_optional_metadata(self):
        native = self.boards(['HR HRO'], False)
        from sr_hrms.services.list_view_permissions import get_kanban_boards
        self.assertEqual(get_kanban_boards('Employee'), [])
        native.assert_not_called()

    def test_authorized_board_lookup_keeps_native_filtering(self):
        native = self.boards(['HR HRO'], True)
        from sr_hrms.services.list_view_permissions import get_kanban_boards
        self.assertEqual(get_kanban_boards('Employee'), ['allowed'])
        native.assert_called_once_with('Employee')

    def test_unrelated_users_keep_framework_permissions(self):
        native = self.boards(['Sales User'], False)
        native.side_effect = frappe.PermissionError
        from sr_hrms.services.list_view_permissions import get_kanban_boards
        with self.assertRaises(frappe.PermissionError): get_kanban_boards('Customer')

    def week(self, *, missing=None, half=None, leave=None, off=None, absent=None, pending=None, missing_schedule=None):
        from sr_hrms.services import employee_gateway
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch('frappe.utils.today', return_value='2026-11-24'))
        stack.enter_context(patch('sr_hrms.services.premium_week._half_day_worked', return_value=True))
        stack.enter_context(patch('sr_hrms.services.attendance.processor._effective_assignment',
            side_effect=lambda dt, e, c, d: None if d.weekday() == missing_schedule else frappe._dict(work_schedule='S', from_date='2026-10-01')))
        stack.enter_context(patch.object(employee_gateway, 'get_doc', return_value=frappe._dict()))
        stack.enter_context(patch('sr_hrms.services.attendance.processor._schedule_day', return_value=frappe._dict(is_working_day=1)))
        stack.enter_context(patch('sr_hrms.services.schedule_exceptions.effective_day', side_effect=lambda e,d,r:r))
        stack.enter_context(patch('sr_hrms.services.holiday_benefits.work_event',
            side_effect=lambda e,c,d: 'Weekly Off' if d.weekday() == off else 'Additional Date'))
        stack.enter_context(patch('sr_hrms.services.attendance.processor._approved_leave',
            side_effect=lambda e,d: frappe._dict(half_day=d.weekday() == half) if d.weekday() == leave else None))
        def attendance(dt, filters, fields):
            n = filters['attendance_date'].weekday()
            if n == missing: return []
            return [frappe._dict(attendance_status='Half Day' if n == half else 'Absent' if n == absent else 'Present',
                                 processing_status='Pending' if n == pending else 'Processed')]
        return stack.enter_context(patch.object(employee_gateway, 'get_all', side_effect=attendance))

    def test_complete_week(self):
        self.week()
        self.assertTrue(eligible('E','C','2026-11-01'))

    def test_week_crosses_month(self):
        rows = self.week()
        self.assertTrue(eligible('E','C','2026-11-01'))
        dates = [c.kwargs['filters']['attendance_date'] for c in rows.call_args_list]
        self.assertEqual(dates, [date(2026,10,26),date(2026,10,27),date(2026,10,28),date(2026,10,29),date(2026,10,30),date(2026,10,31),date(2026,11,1)])

    def test_missing_day_blocks(self):
        self.week(missing=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_approved_leave_allows_missing_attendance(self):
        self.week(missing=2,leave=2)
        self.assertTrue(eligible('E','C','2026-11-01'))

    def test_weekly_off_allows_missing_attendance(self):
        self.week(missing=2,off=2)
        self.assertTrue(eligible('E','C','2026-11-01'))

    def test_half_day_without_leave_blocks(self):
        self.week(half=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_half_day_leave_requires_remaining_attendance(self):
        self.week(half=2,leave=2)
        self.assertTrue(eligible('E','C','2026-11-01'))

    def test_half_day_leave_missing_attendance_blocks(self):
        self.week(half=2,leave=2,missing=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_half_day_leave_without_remaining_work_blocks(self):
        self.week(half=2,leave=2)
        with patch('sr_hrms.services.premium_week._half_day_worked', return_value=False):
            self.assertFalse(eligible('E','C','2026-11-01'))

    def test_absence_blocks(self):
        self.week(absent=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_pending_attendance_blocks(self):
        self.week(pending=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_missing_schedule_blocks(self):
        self.week(missing_schedule=2)
        self.assertFalse(eligible('E','C','2026-11-01'))

    def test_future_week_blocks(self):
        self.week()
        self.assertFalse(eligible('E','C','2026-11-29'))

    def test_toggle_defaults_off(self):
        self.assertFalse(required(frappe._dict(weekday_premium_enabled=1,premium_weekdays='Sunday'),'2026-11-01'))

    def test_payroll_blocks_changed_evidence(self):
        self.week(missing=2)
        policy = frappe._dict(weekday_premium_enabled=1,premium_weekdays='Sunday',premium_requires_full_week=1)
        with patch('sr_hrms.services.hr_policy.policy_for',return_value=policy), patch('frappe.throw',side_effect=frappe.ValidationError):
            with self.assertRaises(frappe.ValidationError): assert_payable('E','C','2026-11-01')
