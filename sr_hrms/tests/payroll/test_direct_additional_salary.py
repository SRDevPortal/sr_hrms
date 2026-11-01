import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_employee, create_user, assign_company
from sr_hrms.tests.payroll.test_payroll import TestPayroll
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.payroll_rules import approved_variable_inputs


class DirectAdditionalSalaryTests(FrappeTestCase):
    setUp = TestPayroll.setUp
    _component = TestPayroll._component
    _create_schedule = TestPayroll._create_schedule
    _create_structure = TestPayroll._create_structure

    def new_input(self):
        employee = create_employee(self.company, self.masters, original_joining_date=self.period_start)
        component = self.structure.earnings[0].salary_component
        user = create_user('HR HRO')
        assign_company(user, self.company)
        frappe.set_user(user.name)
        return gateway.get_doc(dict(doctype='Additional Salary', employee=employee.name,
            company=self.company.name, salary_component=component, payroll_date=self.period_start,
            input_type='Amount', amount=500, reason='Verified adjustment')).insert()

    def test_creator_activates_and_payroll_selects_once(self):
        doc = self.new_input()
        doc.activate()
        self.assertEqual(doc.status, 'Approved')
        self.assertEqual(doc.docstatus, 1)
        self.assertEqual(doc.approved_by, frappe.session.user)
        rows = approved_variable_inputs(doc.employee, doc.salary_component, self.period_start, self.period_end)
        self.assertEqual([r.name for r in rows], [doc.name])
        with self.assertRaises(frappe.ValidationError): doc.activate()
        doc = gateway.get_doc('Additional Salary', doc.name)
        doc.amount = 600
        with self.assertRaises(frappe.ValidationError): doc.save(ignore_permissions=True)
        doc = gateway.get_doc('Additional Salary', doc.name)
        doc.retire()
        self.assertEqual(approved_variable_inputs(doc.employee, doc.salary_component, self.period_start, self.period_end), [])

    def test_legacy_submit_and_pending_approve_need_no_second_user(self):
        doc = self.new_input()
        doc.submit_for_approval()
        self.assertEqual(doc.status, 'Approved')
        frappe.db.set_value('Additional Salary', doc.name, {'status':'Pending Approval', 'docstatus':0})
        doc = gateway.get_doc('Additional Salary', doc.name)
        doc.approve()
        self.assertEqual(doc.status, 'Approved')

    def test_employee_cannot_activate_and_negative_amount_rejected(self):
        doc = self.new_input()
        hr = frappe.session.user
        frappe.set_user('Administrator')
        user = create_user('Employee HRO')
        frappe.set_user(user.name)
        with self.assertRaises(frappe.PermissionError): doc.activate()
        frappe.set_user(hr)
        doc.amount = -100
        with self.assertRaises(frappe.ValidationError): doc.activate()
        self.assertEqual(gateway.get_value('Additional Salary', doc.name, 'status'), 'Draft')
