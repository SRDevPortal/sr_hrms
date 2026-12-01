from unittest.mock import patch
import frappe
from frappe.utils import add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_payroll import TestPayroll
from sr_hrms.services import employee_gateway as g


class RotationalPayrollTests(FrappeTestCase):
    def test_real_payslip_counts_weekly_off_paid_leave_and_unpaid_once(self):
        f=TestPayroll(methodName='runTest');f.setUp()
        f.schedule.weekly_off_mode='Rotational'
        for row in f.schedule.schedule_days:
            row.is_working_day=1;row.expected_working_hours=8;row.shift_type=f.shift.name
        f.schedule.save()
        with patch.object(f,'_mark_present'):
            employee=f._employee_with_payroll()
        leave=g.get_doc(dict(doctype='Leave Type',company=f.company.name,leave_type_name='Rotational payroll leave',allow_half_day=1)).insert()
        period=g.get_doc(dict(doctype='Leave Period',company=f.company.name,period_name='Rotation UAT',from_date=f.period_start,to_date=f.period_end)).insert()
        lp=g.get_doc(dict(doctype='Leave Policy',company=f.company.name,policy_name='Rotation payroll',
            leave_policy_details=[dict(leave_type=leave.name,annual_allocation=18)])).insert()
        g.get_doc(dict(doctype='Leave Policy Assignment',employee=employee.name,leave_policy=lp.name,from_date=f.period_start,status='Active')).insert()
        policy=frappe.get_doc(dict(doctype='HR Policy Settings',company=f.company.name,policy_title='Rotational payroll',
            effective_from=f.period_start,leave_policy=lp.name,rotation_enabled=1,rotation_monthly_days=4,
            rotation_partial_month='Full Quota',rotation_paid_fallback=1)).insert()
        policy.activate_policy(date_override=1,reason='Isolated payroll UAT')
        g.get_doc(dict(doctype='Leave Allocation',employee=employee.name,leave_type=leave.name,leave_period=period.name,
            from_date=f.period_start,to_date=f.period_end,allocated_leaves=1.5)).insert()
        f._mark_present(employee)
        req=g.get_doc(dict(doctype='Leave Application',employee=employee.name,leave_type=leave.name,
            from_date=f.period_start,to_date=add_days(f.period_start,5),reason='4 off + 1.5 paid + 0.5 unpaid')).insert()
        req.submit_for_approval();req.approve()
        entry=f._payroll_entry();entry.calculate_salary_days();names=entry.generate_salary_slips()
        self.assertEqual(len(names),1)
        slip=g.get_doc('Salary Slip',names[0]);days=frappe.utils.date_diff(f.period_end,f.period_start)+1
        self.assertEqual((slip.weekly_off_days,slip.paid_leave_days,slip.leave_without_pay_days),(4,1.5,.5))
        self.assertEqual(slip.absent_days,0)
        # Payroll rounds each component before summing; do not round the
        # unrounded aggregate and manufacture a one-paisa mismatch.
        self.assertAlmostEqual(slip.gross_pay,sum(row.amount for row in slip.earnings),places=2)
        self.assertAlmostEqual(slip.gross_pay,2 * round(50000*(days-.5)/days,2),places=2)
        self.assertEqual(slip.payable_days,days-.5)
        entry.submit_payroll();entry.mark_paid_and_lock()
        with self.assertRaises(frappe.ValidationError):req.cancel_application('Locked payroll must block reversal')
