import unittest
import frappe
from sr_hrms.services.company_pf import is_hra, monthly_pf
from sr_hrms.services.payroll import calculate_deduction_amount
from sr_hrms.services.payroll_rules import employee_statutory_override
from sr_hrms.tests.payroll.test_payroll import TestPayroll
from sr_hrms.tests.shared.base import FrappeTestCase


class CompanyPFCalculation(unittest.TestCase):
    def test_configured_company_rule_cap_precedes_attendance_proration(self):
        rule=frappe._dict(template_code='EPF_EMPLOYEE', proration_method='Attendance',
            parameters=[], category='Employee Deduction', affects_net_pay=1, maximum_amount=3000)
        result=employee_statutory_override(rule, frappe._dict(name='test',pf_override_method='Company Rule'),
            frappe._dict(basic=30000,hra=15000,salary_proration_factor=.5),
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual(result.amount,1500)

    def test_twelve_percent_without_threshold_or_double_deduction(self):
        context = frappe._dict(basic=18000, hra=9000, salary_proration_factor=.5)
        self.assertEqual(monthly_pf(context), 3240)
        slip = frappe._dict(salary_proration_factor=.5)
        profile = frappe._dict(pf_applicable=1, pf_calculation_method='Fixed Amount', pf_fixed_amount=6000)
        component = frappe._dict(is_pf=1)
        amount = calculate_deduction_amount(component, 6000, None, slip, profile,
                                            frappe._dict(pf_override_method='Company Rule'), context)
        self.assertEqual(amount, 1620)
        self.assertEqual(slip.pf_employee_contribution, 1620)
        self.assertEqual(slip.pf_employer_contribution, 0)
        self.assertEqual(calculate_deduction_amount(component, 6000, None, slip, profile,
                         frappe._dict(pf_override_method='Fixed Employee Contribution'), context), 3000)

    def test_component_labels_and_rule_engine(self):
        for label in ('HRA', 'House Rent Allowance - Buopso', 'Buopso CTC324K - HRA 25pct'):
            self.assertTrue(is_hra(frappe._dict(component_name=label)))
        self.assertFalse(is_hra(frappe._dict(component_name='Other allowance', abbr='PHRASE')))
        rule=frappe._dict(template_code='EPF_EMPLOYEE', proration_method='Attendance',
                          parameters=[], category='Employee Deduction', affects_net_pay=1)
        result=employee_statutory_override(rule, frappe._dict(name='test',pf_override_method='Company Rule'),
            frappe._dict(basic=12000,hra=6000,salary_proration_factor=1),
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual(result.amount,2160)


class CompanyPFPayslip(FrappeTestCase):
    setUp = TestPayroll.setUp
    _component = TestPayroll._component
    _create_schedule = TestPayroll._create_schedule
    _create_structure = TestPayroll._create_structure
    _employee_with_payroll = TestPayroll._employee_with_payroll
    _mark_present = TestPayroll._mark_present
    _payroll_entry = TestPayroll._payroll_entry

    def test_company_rule_reaches_payslip_and_profile(self):
        employee = self._employee_with_payroll()
        from sr_hrms.services import employee_gateway as gateway
        assignment = gateway.get_doc('Salary Structure Assignment',
            gateway.get_value('Salary Structure Assignment', {'employee':employee.name}, 'name'))
        assignment.update(dict(manage_payroll_profile=1, pf_override_method='Company Rule',
                               payroll_pf_percent=0, payroll_pf_wage_limit=0,
                               payroll_pf_wage_limit_applicable=1))
        assignment.save()
        profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name,'status':'Active'})
        self.assertEqual(profile.pf_percent,12)
        self.assertFalse(profile.pf_wage_limit_applicable)
        slip=gateway.get_doc('Salary Slip',self._payroll_entry().generate_salary_slips()[0])
        self.assertEqual(slip.gross_pay,100000)
        self.assertEqual(slip.pf_wages,100000)
        self.assertEqual(slip.pf_employee_contribution,12000)
        self.assertEqual(slip.net_pay,88000)
        self.assertEqual(slip.pf_employer_contribution,0)
