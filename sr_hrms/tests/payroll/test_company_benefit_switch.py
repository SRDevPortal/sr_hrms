"""Save company benefit changes and verify real payroll totals and snapshots."""
import frappe
from unittest.mock import patch
from sr_hrms.services import employee_gateway
from sr_hrms.services.payroll import get_comp_off_summary
from sr_hrms.services.holiday_benefits import extra_pay
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_comp_off_attendance
from sr_hrms.tests.payroll import test_payroll as fixtures


class TestCompanyBenefitSwitch(FrappeTestCase):
    def setUp(self):
        self.fixture = fixtures.TestPayroll(methodName='runTest')
        self.fixture.setUp()
        self.company = self.fixture.company

    def change_benefit(self, benefit):
        company = frappe.get_doc('Company', self.company.name)
        company.off_day_work_benefit = benefit
        company.save()
        company.reload()
        self.assertEqual(company.off_day_work_benefit, benefit)

    def test_company_no_benefit_saves_and_generates_no_extra_pay_or_comp_off(self):
        from sr_hrms.services.holiday_benefits import benefit_for
        self.change_benefit('No benefit')
        employee = self.fixture._employee_with_payroll()
        day = self.fixture._first_weekly_off()
        create_comp_off_attendance(employee, day, hours=8)
        self.assertEqual(benefit_for(self.company.name, 'Weekly Off', day, employee.name), 'No benefit')
        self.assertEqual(benefit_for(self.company.name, 'Holiday', day, employee.name), 'No benefit')
        slips = self.fixture._payroll_entry().generate_salary_slips()
        self.assertEqual(len(slips), 1)
        slip = employee_gateway.get_doc('Salary Slip', slips[0])
        self.assertEqual(slip.gross_pay, 100000)
        self.assertFalse([row for row in slip.earnings if row.holiday_work_request])
        self.assertEqual(get_comp_off_summary(employee.name, self.company.name).balance, 0)

    def request(self, benefit, days):
        self.change_benefit(benefit)
        employee = self.fixture._employee_with_payroll()
        day = self.fixture._first_weekly_off()
        create_comp_off_attendance(employee, day, hours=8 if days == 1 else 4)
        doc = employee_gateway.get_doc(dict(doctype='Holiday Work Request', employee=employee.name,
            work_date=day, comp_off_days=days, reason='Company benefit switch payroll regression')).insert()
        doc.submit_for_approval()
        doc.approve()
        doc.reload()
        return employee, doc

    def verify_slip(self, employee, request, slip, days):
        extra = extra_pay(100000, request.work_date, days) if request.benefit_type == 'Double pay' else 0
        self.assertEqual(slip.gross_pay, 100000 + extra)
        self.assertEqual(slip.net_pay, slip.gross_pay - slip.total_deduction)
        self.assertEqual(round(sum(r.amount for r in slip.earnings), 2), slip.gross_pay)
        lines = [r for r in slip.earnings if r.holiday_work_request == request.name]
        self.assertEqual(len(lines), 1 if extra else 0)
        summary = get_comp_off_summary(employee.name, self.company.name)
        self.assertEqual(summary.balance, days if request.benefit_type == 'Comp-off leave' else 0)
        self.assertEqual(slip.comp_off_earned, days if request.benefit_type == 'Comp-off leave' else 0)
        if extra:
            self.assertEqual(lines[0].amount, extra)
            self.assertEqual(lines[0].depends_on_payment_days, 0)
        return extra

    def test_switch_company_both_directions_preserves_approved_full_and_half_day_benefits(self):
        cases = []
        for benefit, days in [('Comp-off leave', 1), ('Double pay', 1),
                              ('Comp-off leave', .5), ('Double pay', .5)]:
            employee, request = self.request(benefit, days)
            cases.append((employee, request, days))
        # Payroll must honor each approved request, not the company's latest setting.
        self.change_benefit('Comp-off leave')
        entry = self.fixture._payroll_entry()
        slips = {frappe.get_doc('Salary Slip', name).employee: name for name in entry.generate_salary_slips()}
        self.assertEqual(len(slips), 4)
        for employee, request, days in cases:
            with self.subTest(benefit=request.benefit_type, days=days):
                slip = employee_gateway.get_doc('Salary Slip', slips[employee.name])
                self.verify_slip(employee, request, slip, days)
                before = (slip.gross_pay, slip.net_pay, len(slip.earnings))
                slip.save(ignore_permissions=True)
                slip.reload()
                self.assertEqual((slip.gross_pay, slip.net_pay, len(slip.earnings)), before)
                self.verify_slip(employee, request, slip, days)

    def test_pending_request_uses_policy_at_approval_then_freezes(self):
        self.change_benefit('Comp-off leave')
        employee = self.fixture._employee_with_payroll()
        day = self.fixture._first_weekly_off()
        create_comp_off_attendance(employee, day)
        request = employee_gateway.get_doc(dict(doctype='Holiday Work Request', employee=employee.name,
            work_date=day, comp_off_days=1, reason='Pending benefit switch')).insert()
        request.submit_for_approval()
        self.change_benefit('Double pay')
        request.approve()
        request.reload()
        self.assertEqual(request.benefit_type, 'Double pay')
        self.change_benefit('Comp-off leave')
        entry = self.fixture._payroll_entry()
        slip = employee_gateway.get_doc('Salary Slip', entry.generate_salary_slips()[0])
        self.verify_slip(employee, request, slip, 1)

    def test_effective_policy_overrides_company_default_in_real_payroll(self):
        leave_type = employee_gateway.get_doc(dict(doctype='Leave Type', company=self.company.name,
            leave_type_name='Policy test ' + frappe.generate_hash(length=10))).insert()
        leave_policy = employee_gateway.get_doc(dict(doctype='Leave Policy', company=self.company.name,
            policy_name='Benefit switch policy', leave_policy_details=[dict(
                leave_type=leave_type.name, annual_allocation=12)])).insert()
        policy = frappe.get_doc(dict(doctype='HR Policy Settings', company=self.company.name,
            policy_title='Comp-off override', effective_from=self.fixture.period_start,
            leave_policy=leave_policy.name, comp_off_benefit='Comp-off leave',
            comp_off_credit_mode='Application + HR Approval')).insert()
        with patch('sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today',
                   return_value=self.fixture.period_start):
            policy.activate_policy()
        employee, request = self.request('Double pay', 1)
        self.assertEqual(request.benefit_type, 'Comp-off leave')
        self.assertEqual(request.policy_version, policy.name)
        entry = self.fixture._payroll_entry()
        slip = employee_gateway.get_doc('Salary Slip', entry.generate_salary_slips()[0])
        self.verify_slip(employee, request, slip, 1)
