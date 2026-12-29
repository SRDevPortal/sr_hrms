import unittest
import frappe
from frappe.utils import add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_employee, create_user, assign_company
from sr_hrms.tests.payroll import test_payroll as fixture
from sr_hrms.services import employee_gateway as gateway


class DirectSalarySetupTests(FrappeTestCase):
    setUp = fixture.TestPayroll.setUp
    _component = fixture.TestPayroll._component
    _create_schedule = fixture.TestPayroll._create_schedule
    _create_structure = fixture.TestPayroll._create_structure
    _employee_with_payroll = fixture.TestPayroll._employee_with_payroll
    _mark_present = fixture.TestPayroll._mark_present
    _payroll_entry = fixture.TestPayroll._payroll_entry

    def new_setup(self):
        employee = create_employee(self.company, self.masters, original_joining_date=self.period_start)
        gateway.get_doc(dict(doctype='Company Payroll Settings', company=self.company.name,
                             configurable_engine_enabled=1, maker_checker_required=1)).insert()
        hr = create_user('HR HRO')
        assign_company(hr, self.company)
        from sr_hrms.setup.native_transaction_schema import install_salary_structure_permissions
        install_salary_structure_permissions()
        frappe.set_user(hr.name)
        doc = gateway.get_doc(dict(doctype='Salary Structure Assignment', company=self.company.name,
            employee=employee.name, salary_structure=self.structure.name, from_date=self.period_start,
            pf_cost_mode='Use existing setup', esi_cost_mode='Use existing setup',
            salary_basis='Monthly Gross', monthly_gross=27000, status='Draft', manage_payroll_profile=1,
            pf_override_method='Company Rule', payroll_pf_wage_limit_applicable=0))
        return employee, doc

    def test_hr_save_activates_and_creates_profile_once(self):
        employee, doc = self.new_setup()
        doc.company = None  # API callers may rely on the employee's company.
        doc.insert()
        self.assertEqual(doc.company, self.company.name)
        self.assertEqual(doc.status, 'Active')
        self.assertEqual(doc.docstatus, 1)
        self.assertFalse(doc.approved_by)
        doc = gateway.get_doc('Salary Structure Assignment', doc.name)
        doc.monthly_gross = 28000
        doc.save()
        doc.save()
        self.assertEqual(gateway.get_value('Salary Structure Assignment', doc.name, 'monthly_gross'), 28000)
        self.assertEqual(frappe.db.count('Employee Payroll Profile', {'employee':employee.name,'status':'Active'}), 1)
        self.assertEqual(gateway.get_value('Employee Payroll Profile', {'employee':employee.name,'status':'Active'},'pf_percent'),12)

    def test_existing_pending_setup_saves_without_second_approver(self):
        employee, doc = self.new_setup()
        doc.insert()
        frappe.db.set_value('Salary Structure Assignment',doc.name,{'status':'Pending Approval','docstatus':0})
        doc = gateway.get_doc('Salary Structure Assignment',doc.name)
        doc.save()
        self.assertEqual(doc.reload().status,'Active')
        self.assertEqual(doc.docstatus,1)

    def test_legacy_formula_requires_explicit_compatible_choice(self):
        from sr_hrms.services.company_pf import policy_summary
        employee, doc = self.new_setup()
        self.assertTrue(policy_summary(employee.name, self.structure.name, self.period_start)['legacy_pf'])
        doc.pf_cost_mode = 'Both shares from salary'
        with self.assertRaisesRegex(frappe.ValidationError, 'legacy PF'):
            doc.insert()

    def test_employee_and_invalid_or_overlapping_setup_denied(self):
        employee, doc = self.new_setup()
        doc.monthly_gross=-1
        with self.assertRaises(frappe.ValidationError):doc.insert()
        doc.monthly_gross=27000
        doc.insert()
        duplicate = gateway.get_doc(dict(doctype='Salary Structure Assignment',company=self.company.name,
            employee=employee.name,salary_structure=self.structure.name,pf_cost_mode='Use existing setup',esi_cost_mode='Use existing setup',from_date=self.period_start,
            monthly_gross=27000,status='Draft'))
        with self.assertRaises(frappe.ValidationError):duplicate.insert()
        frappe.set_user('Administrator')
        user=create_user('Employee HRO')
        frappe.set_user(user.name)
        doc=gateway.get_doc('Salary Structure Assignment',doc.name)
        with self.assertRaises(frappe.PermissionError):doc.activate_salary_setup()

    def test_salary_used_by_payslip_cannot_be_rewritten(self):
        employee=self._employee_with_payroll()
        entry=self._payroll_entry()
        entry.generate_salary_slips()
        doc=gateway.get_doc('Salary Structure Assignment',gateway.get_value('Salary Structure Assignment',{'employee':employee.name},'name'))
        doc.monthly_gross=200000
        with self.assertRaisesRegex(frappe.ValidationError,'Salary slips already exist'):doc.save()

    def test_future_revision_ends_previous_without_changing_paid_history(self):
        employee=self._employee_with_payroll()
        entry=self._payroll_entry()
        slips=entry.generate_salary_slips()
        original=gateway.get_doc('Salary Slip',slips[0]).net_pay
        previous=gateway.get_value('Salary Structure Assignment',{'employee':employee.name},'name')
        revision=gateway.get_doc(dict(doctype='Salary Structure Assignment',company=self.company.name,
            employee=employee.name,salary_structure=self.structure.name,pf_cost_mode='Use existing setup',esi_cost_mode='Use existing setup',from_date=add_days(self.period_end,1),
            monthly_gross=110000,status='Draft',manage_payroll_profile=1,pf_override_method='Company Rule')).insert()
        self.assertEqual(revision.status,'Active')
        self.assertEqual(str(gateway.get_value('Salary Structure Assignment',previous,'to_date')),str(self.period_end))
        self.assertEqual(gateway.get_doc('Salary Slip',slips[0]).net_pay,original)
