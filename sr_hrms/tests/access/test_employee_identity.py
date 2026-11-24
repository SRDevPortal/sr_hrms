"""Employee login lifecycle UAT using real rollback-only documents and guards."""
import unittest
from unittest.mock import patch

import frappe
from sr_hrms.services import employee_identity as identity, employee_access as access
from sr_hrms.tests.access.test_employee_owned_access import EmployeeOwnedAccessTests


class EmployeeIdentityTests(unittest.TestCase):
    setUpClass = classmethod(EmployeeOwnedAccessTests.setUpClass.__func__)
    tearDownClass = classmethod(EmployeeOwnedAccessTests.tearDownClass.__func__)
    setUp = EmployeeOwnedAccessTests.setUp
    tearDown = EmployeeOwnedAccessTests.tearDown

    def candidate(self, enabled=1, roles=('Sales User',)):
        email = 'identity-' + frappe.generate_hash(length=10) + '@example.invalid'
        frappe.get_doc(dict(doctype='User', name=email, email=email, first_name='Shared original',
            enabled=enabled, user_type='System User', send_welcome_email=0)).db_insert()
        for role in roles:
            frappe.get_doc(dict(doctype='Has Role', parent=email, parenttype='User', parentfield='roles', role=role)).db_insert()
        self.addCleanup(frappe.clear_cache, user=email)
        return email

    def relink(self, email, actor='HR', target='Employee', **kwargs):
        frappe.set_user(self.people[actor].user_id)
        doc = frappe.get_doc('Employee', self.people[target].name)
        return identity.link_login(doc.name, email, kwargs.get('modified', str(doc.modified)), kwargs.get('reason', 'UAT identity replacement'))

    def test_hr_relinks_preserving_shared_user_and_revoking_old_access(self):
        email = self.candidate()
        before = frappe.get_doc('User', email).as_dict()
        old = self.people['Employee'].user_id
        result = self.relink(email)
        self.assertEqual(result['user'], email)
        self.assertFalse(set(frappe.get_roles(old)) & access.BRIDGE_ROLES)
        self.assertIn('Sales User', frappe.get_roles(old))
        self.assertIn('Employee HRO', frappe.get_roles(email))
        after = frappe.get_doc('User', email).as_dict()
        for key in before:
            if key not in {'roles','hro_role','__onload'}:
                self.assertEqual(before[key], after[key], key)
        self.assertTrue(frappe.db.exists('Comment', {'reference_doctype':'Employee', 'reference_name':result['employee'], 'content':['like','%UAT identity replacement%']}))

    def test_hrms_admin_can_relink(self):
        self.relink(self.candidate(), actor='Admin')

    def test_relink_resets_privileged_employee_access(self):
        email = self.candidate()
        self.relink(email, target='HR', actor='Admin')
        self.assertEqual(frappe.db.get_value('Employee',self.people['HR'].name,access.FIELD),'Employee')
        self.assertNotIn('HR HRO', frappe.get_roles(email))

    def test_duplicate_login_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self.relink(self.people['Admin'].user_id)

    def test_disabled_login_is_rejected(self):
        with self.assertRaises(frappe.ValidationError): self.relink(self.candidate(enabled=0))

    def test_system_manager_login_is_protected(self):
        with self.assertRaises(frappe.PermissionError): self.relink(self.candidate(roles=('System Manager',)))

    def test_employee_actor_is_rejected(self):
        with self.assertRaises(frappe.PermissionError): self.relink(self.candidate(), actor='Employee')

    def test_reason_required(self):
        with self.assertRaises(frappe.ValidationError): self.relink(self.candidate(), reason=' ')

    def test_stale_request_rejected(self):
        with self.assertRaises(frappe.ValidationError): self.relink(self.candidate(), modified='stale')

    def test_direct_form_relink_rejected(self):
        email = self.candidate()
        frappe.set_user(self.people['HR'].user_id)
        doc = frappe.get_doc('Employee',self.people['Employee'].name)
        doc.user_id = doc.custom_sr_login_email = email
        with self.assertRaises(frappe.ValidationError): doc.save()

    def test_pending_approvals_block_relink(self):
        with patch.object(access,'pending_approvals',return_value=['Leave Application']):
            with self.assertRaises(frappe.ValidationError): self.relink(self.candidate())

    def test_hr_and_admin_roles_alone_cannot_edit_user(self):
        for actor in ('HR','Admin'):
            frappe.set_user(self.people[actor].user_id)
            for field, value in [('first_name','Forbidden edit'),('enabled',0),('new_password','UAT-not-saved-2026!'),('user_type','Website User')]:
                with self.subTest(actor=actor,field=field):
                    doc = frappe.get_doc('User',self.people['Employee'].user_id)
                    doc.set(field,value)
                    with self.assertRaises(frappe.PermissionError): doc.save()

    def test_hr_role_alone_does_not_grant_user_delete_permission(self):
        frappe.set_user(self.people['HR'].user_id)
        with self.assertRaises(frappe.PermissionError): frappe.get_doc('User',self.people['Employee'].user_id).check_permission('delete')

    def test_hr_cannot_send_account_invite(self):
        from sr_hrms.services.employee_activation import activate
        frappe.set_user(self.people['HR'].user_id)
        doc=self.people['Employee']
        with self.assertRaises(frappe.PermissionError): activate(doc.name,doc.user_id,str(doc.modified))

    def test_account_state_does_not_block_employment_status(self):
        from sr_hrms.services.native_employee_controller import NativeEmployee
        doc = frappe.get_doc('Employee',self.people['Employee'].name)
        doc.custom_sr_status='Active'; doc.status='Active'
        NativeEmployee.validate_for_enabled_user_id(doc, 0)

    def test_failed_audit_rolls_back_link_and_roles(self):
        email=self.candidate(); old=self.people['Employee'].user_id
        from sr_hrms.services.native_employee_controller import NativeEmployee
        with patch.object(NativeEmployee,'add_comment',side_effect=RuntimeError('UAT failure')):
            with self.assertRaises(RuntimeError): self.relink(email)
        self.assertEqual(frappe.db.get_value('Employee',self.people['Employee'].name,'user_id'),old)
        self.assertIn('Employee HRO',frappe.get_roles(old))
        self.assertNotIn('Employee HRO',frappe.get_roles(email))

    def new_employee(self, email):
        doc=frappe.copy_doc(frappe.get_doc('Employee',self.people['Employee'].name))
        doc.employee_number='IDENTITY-'+frappe.generate_hash(length=8).upper()
        doc.user_id=None; doc.custom_sr_login_email=email
        doc.custom_sr_hrms_access='Employee'
        doc.first_name='TEST identity onboarding'
        return doc

    def test_hr_creates_disabled_linked_login_and_repeated_employee_saves_work(self):
        email='new-identity-'+frappe.generate_hash(length=10)+'@example.invalid'
        self.addCleanup(frappe.clear_cache,user=email)
        doc=self.new_employee(email)
        frappe.set_user(self.people['HR'].user_id)
        with patch('frappe.core.doctype.user.user.throttle_user_creation'), patch('frappe.enqueue'):
            doc.insert()
            self.assertEqual(doc.user_id,email)
            self.assertEqual(frappe.db.get_value('User',email,'enabled'),0)
            doc.custom_sr_status='Active'
            doc.save()
            self.assertEqual(frappe.db.get_value('Employee',doc.name,'status'),'Active')
            self.assertEqual(frappe.db.get_value('User',email,'enabled'),0)
            from sr_hrms.api.manual_attendance import review_changes
            from frappe.utils import today
            schedule=frappe.get_doc(dict(doctype='Work Schedule',company=doc.company,
                schedule_name='UAT identity '+frappe.generate_hash(length=8),schedule_type='Weekly',
                cycle_length_weeks=1,schedule_days=[dict(cycle_week_number=1,day_of_week=day,
                    is_working_day=1,expected_working_hours=9) for day in
                    ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')])).insert()
            frappe.get_doc(dict(doctype='Work Schedule Assignment',employee=doc.name,
                work_schedule=schedule.name,from_date=today(),status='Active')).insert()
            attendance=review_changes(today(),[dict(employee=doc.name,modified=None,
                status='Present',reason='UAT disabled login attendance',manual_in='',manual_out='')],1)
            self.assertEqual(attendance['saved'],1,attendance)
            self.assertEqual(frappe.db.get_value('Notification Settings',email,'enabled'),0)
            doc.first_name='TEST updated Employee name'; doc.save()
            self.assertEqual(frappe.db.get_value('User',email,'first_name'),'TEST identity onboarding')
            self.assertEqual(frappe.db.get_value('User',email,'enabled'),0)

    def test_hr_initial_link_existing_shared_identity(self):
        email=self.candidate()
        doc=self.new_employee(email)
        frappe.set_user(self.people['HR'].user_id)
        doc.insert()
        self.assertEqual(doc.user_id,email)
        self.assertEqual(frappe.db.get_value('User',email,'first_name'),'Shared original')
        self.assertIn('Sales User',frappe.get_roles(email))

    def test_system_admin_can_edit_shared_user(self):
        frappe.set_user('Administrator')
        user=frappe.get_doc('User',self.people['Employee'].user_id)
        user.first_name='System Admin edit'; user.save()
        self.assertEqual(frappe.db.get_value('User',user.name,'first_name'),'System Admin edit')

    def test_last_admin_relink_is_blocked(self):
        frappe.set_user('Administrator')
        access.set_access(self.people['Admin2'].name,'Employee',str(self.people['Admin2'].modified))
        with self.assertRaises(frappe.ValidationError): self.relink(self.candidate(),target='Admin')

    def test_foreign_company_employee_relink_denied(self):
        email=self.candidate()
        frappe.db.set_value('Employee',self.people['Employee'].name,'company','Foreign UAT Company')
        with self.assertRaises(frappe.PermissionError): self.relink(email)

    def test_old_login_loses_hrms_api_access(self):
        old=self.people['Employee'].user_id
        self.relink(self.candidate())
        from types import SimpleNamespace
        frappe.set_user(old)
        with patch.object(frappe.local,'request',SimpleNamespace(path='/api/method/sr_hrms.services.employee_identity.link_login'),create=True):
            with self.assertRaises(frappe.PermissionError): access.before_request()
