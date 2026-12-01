import frappe
from sr_hrms.services import employee_gateway
from unittest.mock import patch
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from sr_hrms.single_company import save_user, get_users, resolve_company
from sr_hrms.api.daily_overview import get_attendance, get_holidays
from sr_hrms.services.attendance.rules import require_company_hr_manager
from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.services.transfer import execute_transfer, process_scheduled_transfers
from sr_hrms.tests.payroll import test_payroll as payroll_fixtures
from sr_hrms.tests.shared.factories import create_company


class TestSingleCompany(FrappeTestCase):
    def setUp(self):
        self.previous_company = frappe.conf.get('hro_company')
        frappe.conf.hro_company = None
        self.fixture = payroll_fixtures.TestPayroll(methodName='runTest')
        self.fixture.setUp()
        self.employee = self.fixture._employee_with_payroll()
        self.other_employee = self.fixture._employee_with_payroll()
        self.foreign_company = create_company('Historical foreign company')
        frappe.conf.hro_company = self.fixture.company.name
        self.users = {}
        for role in ('Employee HRO','HR HRO','Admin HRO'):
            email = f'single-{role.lower().replace(chr(32), chr(45))}-{frappe.generate_hash(length=8)}@example.com'
            # These tests attach a fully populated employee below; onboarding
            # itself is exercised by the employee-login suite.
            with patch('sr_hrms.services.employee_login.provision_user_employee'):
                save_user(email, f'Test {role}', role, password='TestOnly@2026Strong')
            self.users[role] = email
        self.employee.user_id = self.users['Employee HRO']
        self.employee.save()

    def tearDown(self):
        frappe.set_user('Administrator')
        frappe.conf.hro_company = self.previous_company

    def test_only_three_user_types_and_exact_roles(self):
        for role, user in self.users.items():
            self.assertEqual(employee_gateway.get_doc('User',user).hro_role, role)
            self.assertEqual({row.role for row in employee_gateway.get_doc('User',user).roles}, {role})
        with self.assertRaises(frappe.ValidationError):
            save_user('bad@example.com', 'Bad role', 'Accounts Manager HRO', password='TestOnly@2026Strong')

    def test_hr_and_admin_manage_workflows_without_company_user_permissions(self):
        for role in ('HR HRO','Admin HRO'):
            frappe.set_user(self.users[role])
            require_company_hr_manager(self.fixture.company.name)
            require_company_payroll_manager(self.fixture.company.name)
            self.assertTrue(employee_gateway.has_permission('Employee HRO','write',doc=self.employee))
            self.assertEqual(get_attendance()['company'],self.fixture.company.name)

    def test_employee_sees_only_own_records(self):
        frappe.set_user(self.users['Employee HRO'])
        names = employee_gateway.get_list('Employee HRO', pluck='name')
        self.assertEqual(names, [self.employee.name])
        self.assertFalse(employee_gateway.has_permission('Employee HRO','read',doc=self.other_employee))
        self.assertFalse(employee_gateway.has_permission('Employee HRO','write',doc=self.employee))
        self.assertEqual(get_holidays()['company'], self.fixture.company.name)
        for action in (get_attendance, get_users):
            with self.assertRaises(frappe.PermissionError): action()
        with self.assertRaises(frappe.PermissionError):
            require_company_payroll_manager(self.fixture.company.name)

    def test_hr_navigation_keeps_operational_and_setup_features(self):
        from frappe.desk.desktop import get_workspace_sidebar_items
        required = {
            'Attendance Operations HRO': {'Attendance Regularization', 'Attendance Request',
                'Attendance Processing Log', 'Device Sync Log', 'Attendance Period'},
            'HR Setup HRO': {'Holiday List', 'Leave Policy', 'Leave Period', 'Leave Type',
                'Attendance Policy', 'Salary Component', 'Salary Structure', 'Payroll Cycle'},
        }
        for role in ('HR HRO', 'Admin HRO'):
            frappe.set_user(self.users[role])
            visible = {row.name for row in get_workspace_sidebar_items()['pages'] if not row.is_hidden}
            for name, expected in required.items():
                self.assertIn(name, visible)
                workspace = employee_gateway.get_doc('Workspace', name)
                targets = {row.link_to for row in workspace.links if row.type == 'Link'}
                self.assertTrue(expected.issubset(targets), (name, expected - targets))
                self.assertNotIn('Company', targets)
                self.assertNotIn('Employee Transfer', targets)
                for row in workspace.links:
                    if row.type == 'Link' and row.link_type == 'DocType':
                        self.assertTrue(employee_gateway.has_permission(row.link_to, 'read'), (role, row.link_to))
        frappe.set_user(self.users['Employee HRO'])
        visible = {row.name for row in get_workspace_sidebar_items()['pages'] if not row.is_hidden}
        self.assertTrue(set(required).isdisjoint(visible))

    def test_wrong_company_rejected_for_administrator_hr_and_admin(self):
        for user in ('Administrator', self.users['HR HRO'], self.users['Admin HRO']):
            frappe.set_user(user)
            with self.assertRaises(frappe.PermissionError): get_holidays(company='Another Company')
            with self.assertRaises(frappe.PermissionError): resolve_company('Another Company')

    def test_cannot_create_second_company_even_as_administrator(self):
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc({'doctype':'Company','company_name':'Another Company','abbr':'ANOTHER',
                'country':'India','default_currency':'INR'}).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc('Company',self.fixture.company.name,ignore_permissions=True,force=True)

    def test_admin_can_change_company_display_name_without_changing_scope(self):
        from sr_hrms.single_company import boot_session
        # This test exercises editing a fully initialized ERPNext company.
        # Ordinary attendance fixtures intentionally omit chart creation.
        frappe.set_user('Administrator')
        employee_gateway.get_doc('Company', self.fixture.company.name).save()
        frappe.flags.country_change = False  # Next request starts with clean flags.
        frappe.set_user(self.users['Admin HRO'])
        doc = employee_gateway.get_doc('Company', self.fixture.company.name)
        display_name = 'Sriaas ' + frappe.generate_hash(length=8)
        doc.company_name = display_name
        doc.save()
        self.assertEqual(doc.name, self.fixture.company.name)
        self.assertEqual(employee_gateway.get_value('Employee HRO', self.employee.name, 'company'), doc.name)
        for role in ('Admin HRO', 'HR HRO', 'Employee HRO'):
            frappe.set_user(self.users[role])
            boot = frappe._dict()
            boot_session(boot)
            self.assertEqual(boot.hro_company, doc.name)
            self.assertEqual(boot.hro_company_name, display_name)
        frappe.set_user(self.users['HR HRO'])
        doc = employee_gateway.get_doc('Company', self.fixture.company.name)
        doc.company_name = 'HR updated display name'
        with self.assertRaises(frappe.PermissionError):
            doc.save()
        self.assertEqual(doc.name, self.fixture.company.name)
        for role in ('Employee HRO',):
            frappe.set_user(self.users[role])
            doc = employee_gateway.get_doc('Company', self.fixture.company.name)
            doc.company_name = 'Unauthorized rename'
            with self.assertRaises(frappe.PermissionError):
                doc.save(ignore_permissions=True)

    def test_company_is_automatically_set_and_forged_value_denied(self):
        doc = employee_gateway.get_doc({'doctype':'Department','department_name':frappe.generate_hash()})
        # Do not depend on the deployment's default value when testing a fixture company.
        doc.company = None
        doc.insert(ignore_permissions=True)
        self.assertEqual(doc.company, self.fixture.company.name)
        doc.company = self.foreign_company.name
        with self.assertRaises(frappe.PermissionError): doc.save(ignore_permissions=True)

    def test_transfers_blocked_in_form_and_scheduler_execution(self):
        with self.assertRaises(frappe.PermissionError):
            employee_gateway.get_doc({'doctype':'Employee Transfer','employee':self.employee.name}).insert(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError): execute_transfer('any-transfer')
        self.assertIsNone(process_scheduled_transfers())

    def test_employee_and_hr_cannot_create_users_or_escalate_roles(self):
        for role in ('Employee HRO','HR HRO'):
            frappe.set_user(self.users[role])
            with self.assertRaises(frappe.PermissionError):
                save_user('escalate@example.com','Bad','Admin HRO',password='TestOnly@2026Strong')
            user = employee_gateway.get_doc('User',self.users[role])
            user.hro_role = 'Admin HRO'
            with self.assertRaises(frappe.PermissionError): user.save(ignore_permissions=True)

    def test_hrms_admin_cannot_manage_shared_users_or_grant_framework_roles(self):
        frappe.set_user(self.users['Admin HRO'])
        with self.assertRaises(frappe.PermissionError):
            save_user(self.users['Employee HRO'],'Updated Employee HRO','Employee HRO',enabled=0)
        self.assertEqual(employee_gateway.get_value('User',self.users['Employee HRO'],'enabled'),1)
        user = employee_gateway.get_doc('User',self.users['HR HRO'])
        user.append('roles', {'role':'System Manager'})
        with self.assertRaises(frappe.PermissionError): user.save(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError):
            save_user(self.users['Admin HRO'],'Admin HRO','Employee HRO')

    def test_company_profile_edit_is_admin_only(self):
        frappe.set_user(self.users['HR HRO'])
        self.assertFalse(employee_gateway.has_permission('Company','write',doc=self.fixture.company))
        self.assertFalse(employee_gateway.has_permission('Company','write',doc=self.foreign_company))
        frappe.set_user(self.users['Admin HRO'])
        self.assertTrue(employee_gateway.has_permission('Company','write',doc=self.fixture.company))

    def test_hr_can_process_payroll_and_employee_cannot_see_draft_slip(self):
        frappe.set_user(self.users['HR HRO'])
        entry = self.fixture._payroll_entry()
        entry.calculate_salary_days()
        names = entry.generate_salary_slips()
        slip = next(employee_gateway.get_doc('Salary Slip',n) for n in names if employee_gateway.get_value('Salary Slip',n,'employee') == self.employee.name)
        frappe.set_user(self.users['Employee HRO'])
        self.assertFalse(employee_gateway.has_permission('Salary Slip','read',doc=slip))
        frappe.set_user(self.users['Admin HRO'])
        entry.submit_payroll()
        slip.reload()
        frappe.set_user(self.users['Employee HRO'])
        self.assertTrue(employee_gateway.has_permission('Salary Slip','read',doc=slip))
        self.assertEqual(employee_gateway.get_list('Salary Slip',pluck='name'),[slip.name])
