"""Exercise production single-company role guards without foreign-company fixtures."""
import frappe
from unittest.mock import patch
from frappe.tests.utils import FrappeTestCase

from sr_hrms.tests.access import test_single_company as existing_checks
from sr_hrms.tests.payroll import test_payroll as payroll_fixtures
from sr_hrms.single_company import save_user


class TestAuditSingleCompany(FrappeTestCase):
    def setUp(self):
        self.previous_company = frappe.conf.get('hro_company')
        frappe.conf.hro_company = None
        self.fixture = payroll_fixtures.TestPayroll(methodName='runTest')
        self.fixture.setUp()
        self.employee = self.fixture._employee_with_payroll()
        self.other_employee = self.fixture._employee_with_payroll()
        frappe.conf.hro_company = self.fixture.company.name
        self.users = {}
        for role in ('Employee HRO', 'HR HRO', 'Admin HRO'):
            email = 'audit-role-' + frappe.generate_hash(length=12) + '@example.com'
            with patch('sr_hrms.services.employee_login.provision_user_employee'):
                save_user(email, 'Audit ' + role, role, password='SyntheticOnly@2026!')
            self.users[role] = email
        self.employee.user_id = self.users['Employee HRO']
        self.employee.save()

    def tearDown(self):
        frappe.set_user('Administrator')
        frappe.conf.hro_company = self.previous_company

    def test_audit_employee_own_records_only(self):
        existing_checks.TestSingleCompany.test_employee_sees_only_own_records(self)

    def test_audit_no_employee_or_hr_privilege_escalation(self):
        existing_checks.TestSingleCompany.test_employee_and_hr_cannot_create_users_or_escalate_roles(self)

    def test_audit_salary_slip_visibility_by_submission(self):
        existing_checks.TestSingleCompany.test_hr_can_process_payroll_and_employee_cannot_see_draft_slip(self)
