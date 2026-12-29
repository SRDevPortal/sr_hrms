"""Exercise Frappe's document permission path, not just DocPerm metadata."""
import unittest
from unittest.mock import patch

import frappe
from sr_hrms.services import people_events
from sr_hrms.tests import test_performance as performance_fixture


class RuntimeStaffPermissionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = performance_fixture.PerformanceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.admin = self.fixture.make_user('Admin HRO')
        self.hr = self.fixture.hr
        self.employee = self.fixture.employee
        from sr_hrms.setup.staff_operational_permissions import install
        install()

    def test_hr_can_prepare_and_activate_policy_but_employee_cannot(self):
        from sr_hrms.setup.starter_policies import prepare, KEY, overview
        import json
        frappe.set_user(self.hr)
        prepare()
        registry = json.loads(frappe.defaults.get_defaults_for(self.employee.company)[KEY])
        policy = frappe.get_doc('HR Policy Settings', registry['hr_policy'])
        policy.policy_title = 'HR reviewed policy'
        policy.save()  # Real HR write permission and controller validation.
        policy.activate_policy()
        self.assertEqual(policy.status, 'Active')
        policy.full_day_hours = 7
        with self.assertRaises(frappe.ValidationError):
            policy.save()
        frappe.set_user(self.fixture.user)
        with self.assertRaises(frappe.PermissionError):
            overview()
        with self.assertRaises(frappe.PermissionError):
            policy.activate_policy()
        frappe.set_user('Administrator')

    def test_actual_event_crud_for_both_staff_roles(self):
        for user in (self.hr, self.admin):
            frappe.set_user(user)
            event = frappe.get_doc(dict(doctype='People Event', title='Synthetic parity',
                company=self.employee.company, starts_on=frappe.utils.now(), audience='HR only'))
            event.insert()  # No ignore_permissions: exercise the real API path.
            event.title = 'Updated synthetic parity'
            event.save()
            self.assertTrue(frappe.has_permission('People Event', 'delete', doc=event, user=user))
            event.delete()
            self.assertFalse(frappe.db.exists('People Event', event.name))

    def test_employee_event_privacy_and_no_mutation(self):
        event = frappe.get_doc(dict(doctype='People Event', title='Private synthetic event',
            company=self.employee.company, starts_on=frappe.utils.now(), audience='HR only')).insert()
        user = self.fixture.user
        self.assertFalse(frappe.has_permission('People Event', 'read', doc=event, user=user))
        event.audience = 'Everyone'
        self.assertTrue(frappe.has_permission('People Event', 'read', doc=event, user=user))
        for action in ('write', 'delete', 'create'):
            self.assertFalse(frappe.has_permission('People Event', action, doc=event, user=user))
        with patch.object(frappe, 'get_roles', return_value=['Guest']):
            self.assertFalse(people_events.event_permission(event, 'Guest', 'read'))

    def test_operational_callbacks_and_company_boundary(self):
        from sr_hrms.setup.staff_operational_permissions import managed_types, ADMINISTRATION
        hooks = frappe.get_hooks('has_permission')
        for dt in managed_types():
            meta = frappe.get_meta(dt)
            if meta.istable or dt in ADMINISTRATION or dt not in hooks:
                continue
            # Draft, unshared documents: role differences cannot be explained by
            # ownership, DocShare, workflow status or existing User Permissions.
            doc = frappe.new_doc(dt)
            doc.update(dict(company=self.employee.company, employee=self.employee.name,
                user_id=self.fixture.user, owner=self.fixture.user, status='Draft',
                audience='Everyone', recipient=self.fixture.user, reviewer=self.hr))
            for action in ('read', 'write', 'create', 'delete', 'submit', 'cancel'):
                with self.subTest(doctype=dt, action=action):
                    hr = bool(frappe.has_permission(dt, action, doc=doc, user=self.hr))
                    admin = bool(frappe.has_permission(dt, action, doc=doc, user=self.admin))
                    # Workflow configuration is admin-only. Attendance evidence needs
                    # a separate audit grant, which the ordinary HR fixture lacks.
                    if dt == 'Company Workflow Settings':
                        self.assertFalse(hr)
                        self.assertEqual(admin, action in ('read', 'write', 'create'))
                    elif dt == 'Attendance Audit Entry':
                        self.assertFalse(hr)
                        self.assertEqual(admin, action == 'read')
                    else:
                        self.assertEqual(hr, admin)
            if meta.has_field('company'):
                doc.company = 'Forbidden synthetic company'
                for user in (self.hr, self.admin):
                    self.assertFalse(frappe.has_permission(dt, 'delete', doc=doc, user=user), dt)

    def test_company_administration_stays_restricted(self):
        doc = frappe.get_doc('Company', self.employee.company)
        self.assertFalse(frappe.has_permission('Company', 'write', doc=doc, user=self.hr))
        self.assertTrue(frappe.has_permission('Company', 'write', doc=doc, user=self.admin))

    def test_operational_controller_delete_guards(self):
        doctypes = ('Attendance Device', 'Attendance Period', 'Attendance Regularization',
                    'Company Payroll Settings', 'Employee Biometric Mapping',
                    'Employee Payroll Profile', 'Employee Profile Change Request',
                    'Holiday Work Request', 'Leave Balance Adjustment', 'Payroll Cycle',
                    'Payroll Rule', 'Work Schedule')
        for dt in doctypes:
            doc = frappe.new_doc(dt)
            doc.company = self.employee.company
            doc.status = 'Draft'
            for user in (self.hr, self.admin):
                with self.subTest(doctype=dt, user=user):
                    frappe.set_user(user)
                    doc.on_trash()
            frappe.set_user(self.fixture.user)
            if dt != 'Payroll Rule':  # Rule has separate draft-state policy plus DocPerm.
                with self.assertRaises(frappe.PermissionError):
                    doc.on_trash()
            frappe.set_user(self.hr)
            doc.company = 'Forbidden synthetic company'
            if dt != 'Payroll Rule':
                with self.assertRaises(frappe.PermissionError):
                    doc.on_trash()
        frappe.set_user('Administrator')
