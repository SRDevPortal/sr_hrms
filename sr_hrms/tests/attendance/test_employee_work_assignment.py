import frappe
from unittest.mock import patch
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user, assign_company
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.employee_work_assignment import save, current

class TestEmployeeWorkAssignment(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company=create_company('Employee assignment')
        self.employee=create_employee(self.company,create_company_masters(self.company))
        self.policy=frappe.get_doc(dict(doctype='Attendance Policy',company=self.company.name,
            policy_name='Assignment attendance',minimum_hours_present=8,minimum_hours_half_day=4)).insert()
        self.shift=frappe.get_doc(dict(doctype='Shift Type',company=self.company.name,shift_name='Assignment shift',
            start_time='10:00:00',end_time='19:00:00',attendance_policy=self.policy.name)).insert()
        self.schedule=frappe.get_doc(dict(doctype='Work Schedule',company=self.company.name,schedule_name='Assignment days',
            schedule_type='Weekly',cycle_length_weeks=1,schedule_days=[dict(cycle_week_number=1,day_of_week=day,
            is_working_day=int(day!='Sunday'),expected_working_hours=9 if day!='Sunday' else 0)
            for day in ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')])).insert()
        self.leave=frappe.get_doc(dict(doctype='Leave Policy',company=self.company.name,policy_name='Assignment leave')).insert()

    def apply(self, **kw):
        args=dict(employee=self.employee.name,work_schedule=self.schedule.name,shift_type=self.shift.name,
            leave_policy=self.leave.name,effective_from='2026-01-01')
        args.update(kw)
        return save(**args)

    def test_one_save_and_retry_create_exactly_three_assignments(self):
        first=self.apply();second=self.apply()
        self.assertEqual(first,second)
        for dt in ('Work Schedule Assignment','Shift Assignment','Leave Policy Assignment'):
            self.assertEqual(frappe.db.count(dt,{'employee':self.employee.name}),1)
        actual=current(self.employee.name,'2026-02-01')
        self.assertEqual(actual,dict(work_schedule=self.schedule.name,shift_type=self.shift.name,leave_policy=self.leave.name))

    def test_hr_can_save_all_three(self):
        user=create_user('HR HRO');assign_company(user,self.company);frappe.set_user(user.name)
        try:self.assertEqual(len(self.apply()),3)
        finally:frappe.set_user('Administrator')

    def test_employee_role_denied(self):
        user=create_user('Employee HRO');frappe.set_user(user.name)
        try:
            with self.assertRaises(frappe.PermissionError):self.apply()
        finally:frappe.set_user('Administrator')

    def test_foreign_company_link_rejected_without_partial_assignment(self):
        other=create_company('Foreign')
        leave=frappe.get_doc(dict(doctype='Leave Policy',company=other.name,policy_name='Foreign leave')).insert()
        with self.assertRaises(frappe.ValidationError):self.apply(leave_policy=leave.name)
        self.assertFalse(frappe.db.exists('Work Schedule Assignment',{'employee':self.employee.name}))

    def test_later_assignment_failure_rolls_back_first_two(self):
        original=gateway.get_doc
        def create(*args,**kwargs):
            if args and isinstance(args[0],dict) and args[0].get('doctype')=='Leave Policy Assignment':
                frappe.throw('Allocation permission test')
            return original(*args,**kwargs)
        with patch.object(gateway,'get_doc',side_effect=create):
            with self.assertRaises(frappe.ValidationError):self.apply()
        for dt in ('Work Schedule Assignment','Shift Assignment','Leave Policy Assignment'):
            self.assertFalse(frappe.db.exists(dt,{'employee':self.employee.name}))

    def test_new_date_ends_old_shift_preserving_history(self):
        self.apply()
        shift=frappe.get_doc(dict(doctype='Shift Type',company=self.company.name,shift_name='Later timing',
            start_time='09:00:00',end_time='18:00:00',attendance_policy=self.policy.name)).insert()
        self.apply(shift_type=shift.name,effective_from='2026-07-01')
        self.assertEqual(current(self.employee.name,'2026-06-30')['shift_type'],self.shift.name)
        self.assertEqual(current(self.employee.name,'2026-07-01')['shift_type'],shift.name)
        self.assertEqual(frappe.db.count('Work Schedule Assignment',{'employee':self.employee.name}),1)

    def test_punch_history_blocks_backdated_changes(self):
        gateway.get_doc(dict(doctype='Employee Checkin',employee=self.employee.name,time='2026-02-02 10:00:00',log_type='IN')).insert()
        with self.assertRaises(frappe.ValidationError):self.apply()
        self.assertFalse(frappe.db.exists('Work Schedule Assignment',{'employee':self.employee.name}))

    def test_disabled_and_missing_inputs_rejected(self):
        with self.assertRaises(frappe.ValidationError):self.apply(shift_type=None)
        frappe.db.set_value('Shift Type',self.shift.name,'disabled',1)
        with self.assertRaises(frappe.ValidationError):self.apply()

    def test_assigned_shift_reaches_attendance_context(self):
        from sr_hrms.api.manual_attendance import context
        from frappe.utils import getdate
        self.apply()
        person,schedule,row,shift,reason=context(self.employee.name,self.company.name,getdate('2026-02-02'))
        self.assertEqual(schedule.name,self.schedule.name)
        self.assertEqual(shift.name,self.shift.name)
        self.assertEqual(row.expected_working_hours,9)

    def test_change_all_three_for_bounded_dates_restores_previous_assignments(self):
        self.apply()
        schedule=frappe.copy_doc(self.schedule);schedule.schedule_name='Revised days';schedule.insert()
        shift=frappe.copy_doc(self.shift);shift.shift_name='Revised shift';shift.start_time='09:00:00';shift.insert()
        leave=frappe.get_doc(dict(doctype='Leave Policy',company=self.company.name,policy_name='Revised leave')).insert()
        self.apply(work_schedule=schedule.name,shift_type=shift.name,leave_policy=leave.name,
                   effective_from='2026-03-01',effective_to='2026-03-31')
        self.assertEqual(current(self.employee.name,'2026-03-15'),dict(work_schedule=schedule.name,shift_type=shift.name,leave_policy=leave.name))
        self.assertEqual(current(self.employee.name,'2026-04-01'),dict(work_schedule=self.schedule.name,shift_type=self.shift.name,leave_policy=self.leave.name))

    def test_future_joining_rejects_earlier_assignment(self):
        with self.assertRaises(frappe.ValidationError):self.apply(effective_from='2000-01-01')
