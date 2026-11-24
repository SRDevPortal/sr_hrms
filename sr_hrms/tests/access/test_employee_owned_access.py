import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import employee_access as access

class EmployeeOwnedAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        frappe.set_user('Administrator')
        cls.previous=frappe.conf.get('employee_owned_hrms_access')
        frappe.conf.employee_owned_hrms_access=1
        access.install()

    def setUp(self):
        frappe.set_user('Administrator')
        frappe.db.savepoint('access_test')
        for name in frappe.get_all('Employee',filters={access.FIELD:'Admin'},pluck='name'):
            frappe.db.set_value('Employee',name,access.FIELD,'Employee',update_modified=False)
        self.people={}
        for label in ('Admin','Admin2','HR','Employee'):
            user='access-'+frappe.generate_hash(length=10)+'@example.invalid'
            u=frappe.get_doc(dict(doctype='User',name=user,email=user,first_name=label,enabled=1,user_type='System User',send_welcome_email=0))
            u.db_insert()
            frappe.get_doc(dict(doctype='Has Role',parent=user,parenttype='User',parentfield='roles',role='Sales User')).db_insert()
            source=frappe.get_doc('Employee','HR-EMP-00001').as_dict()
            source.update(name='UAT-ACCESS-'+frappe.generate_hash(length=10),employee_name='UAT '+label,first_name='UAT',last_name=label,
                user_id=user,custom_sr_login_email=user,employee_number=('UAT-'+frappe.generate_hash(length=8)).upper(),custom_sr_status='Pending Onboarding',status='Inactive',custom_sr_hrms_access='Admin' if label=='Admin2' else label)
            self.people[label]=frappe.get_doc(source)
            self.people[label].db_insert()
            access.sync(self.people[label])
        self.mail=patch('frappe.sendmail');self.mail.start()

    def tearDown(self):
        self.mail.stop();frappe.set_user('Administrator');frappe.db.rollback(save_point='access_test')
        for doc in self.people.values():frappe.clear_cache(user=doc.user_id)

    @classmethod
    def tearDownClass(cls):
        frappe.conf.employee_owned_hrms_access=cls.previous

    def change(self,target,role,actor='Administrator'):
        frappe.set_user(self.people[actor].user_id if actor in self.people else actor)
        doc=frappe.get_doc('Employee',self.people[target].name)
        return access.set_access(doc.name,role,str(doc.modified))

    def test_system_admin_can_appoint_multiple_admins(self):
        self.change('Employee','Admin');self.change('HR','Admin')
        self.assertIn('Admin HRO',frappe.get_roles(self.people['Employee'].user_id))

    def test_admin_can_assign_hr_and_employee(self):
        self.change('Employee','HR','Admin');self.change('Employee','Employee','Admin')
        self.assertIn('Employee HRO',frappe.get_roles(self.people['Employee'].user_id))

    def test_admin_can_appoint_hrms_admin_without_site_admin_rights(self):
        self.change('Employee','Admin','Admin')
        roles = set(frappe.get_roles(self.people['Employee'].user_id))
        self.assertIn('Admin HRO', roles)
        self.assertIn('Sales User', roles)
        self.assertNotIn('System Manager', roles)

    def test_admin_can_demote_another_hrms_admin(self):
        self.change('Admin2','HR','Admin')
        roles = set(frappe.get_roles(self.people['Admin2'].user_id))
        self.assertIn('HR HRO', roles)
        self.assertNotIn('Admin HRO', roles)

    def test_hr_cannot_change_access(self):
        with self.assertRaises(frappe.PermissionError):self.change('Employee','HR','HR')

    def test_employee_cannot_change_access(self):
        with self.assertRaises(frappe.PermissionError):self.change('Employee','Admin','Employee')

    def test_direct_employee_save_cannot_escalate(self):
        frappe.set_user(self.people['HR'].user_id)
        doc=frappe.get_doc('Employee',self.people['Employee'].name);doc.set(access.FIELD,'Admin')
        with self.assertRaises(frappe.PermissionError):doc.save(ignore_permissions=True)

    def test_shared_user_roles_and_enabled_unchanged(self):
        user=self.people['Employee'].user_id
        self.change('Employee','HR','Admin')
        self.assertIn('Sales User',frappe.get_roles(user))
        self.assertEqual(frappe.db.get_value('User',user,'enabled'),1)

    def test_suspension_removes_only_hrms_role(self):
        doc=self.people['Employee'];doc.custom_sr_status='Suspended';access.sync(doc)
        self.assertNotIn('Employee HRO',frappe.get_roles(doc.user_id))
        self.assertIn('Sales User',frappe.get_roles(doc.user_id))
        self.assertEqual(frappe.db.get_value('User',doc.user_id,'enabled'),1)
        doc.custom_sr_status='Active';access.sync(doc)
        self.assertIn('Employee HRO',frappe.get_roles(doc.user_id))

    def test_user_form_cannot_assign_hrms_role(self):
        user=frappe.get_doc('User',self.people['Employee'].user_id)
        user.hro_role='Admin HRO';user.append('roles',{'role':'Admin HRO'})
        with self.assertRaises(frappe.PermissionError):user.save(ignore_permissions=True)

    def test_old_manage_users_api_is_blocked(self):
        from sr_hrms.single_company import get_users,save_user
        for method,args in ((get_users,{}),(save_user,{'email':'x@example.invalid','full_name':'x'})):
            with self.assertRaises(frappe.PermissionError):method(**args)

    def test_stale_access_update_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):access.set_access(self.people['Employee'].name,'HR','old')

    def test_invalid_access_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):self.change('Employee','System Manager')

    def test_last_admin_cannot_be_removed(self):
        self.change('Admin2','Employee')
        with self.assertRaises(frappe.ValidationError):self.change('Admin','Employee')

    def test_other_sites_keep_old_flow(self):
        with patch.dict(frappe.conf,{'employee_owned_hrms_access':0}):
            self.assertFalse(access.enabled())
            doc=self.people['Employee'];doc.set(access.FIELD,'Admin');access.validate(doc)

    def test_employee_no_login_cannot_be_admin(self):
        doc=frappe.get_doc('Employee',self.people['Employee'].name)
        doc.user_id=None;doc.custom_sr_login_email=None;doc.set(access.FIELD,'Admin')
        with self.assertRaises(frappe.ValidationError):access.validate(doc)

    def test_pending_approvals_block_demotion(self):
        with patch.object(access,'pending_approvals',return_value=['Leave Application']):
            with self.assertRaises(frappe.ValidationError):self.change('HR','Employee','Admin')

    def test_shared_user_profile_is_not_overwritten(self):
        user=self.people['Employee'].user_id
        frappe.db.set_value('User',user,'first_name','Other app name')
        self.change('Employee','HR','Admin')
        self.assertEqual(frappe.db.get_value('User',user,'first_name'),'Other app name')

    def test_system_manager_can_bootstrap_admin(self):
        user=self.people['Employee'].user_id
        frappe.get_doc(dict(doctype='Has Role',parent=user,parenttype='User',parentfield='roles',role='System Manager')).db_insert()
        frappe.clear_cache(user=user)
        frappe.set_user(user)
        self.assertTrue(access.system_admin())
        doc=frappe.get_doc('Employee',self.people['HR'].name)
        self.assertTrue(frappe.has_permission('Employee',doc=doc,ptype='read'))
        access.set_access(doc.name,'Admin',str(doc.modified))

    def test_new_unrelated_user_gets_no_hrms_role_or_employee(self):
        user='other-app-'+frappe.generate_hash(length=10)+'@example.invalid'
        with patch('frappe.core.doctype.user.user.throttle_user_creation'):
            frappe.get_doc(dict(doctype='User',email=user,first_name='Other app',enabled=1,send_welcome_email=0)).insert(ignore_permissions=True)
        self.assertFalse(set(frappe.get_roles(user)) & access.BRIDGE_ROLES)
        self.assertFalse(frappe.db.exists('Employee',{'user_id':user}))

    def test_duplicate_employee_login_cannot_override_access(self):
        doc=frappe.new_doc('Employee');doc.company=frappe.conf.hro_company
        doc.user_id=self.people['Admin'].user_id;doc.set(access.FIELD,'Employee')
        with self.assertRaises(frappe.ValidationError):access.validate(doc)

    def test_hrms_admin_cannot_grant_system_roles(self):
        frappe.set_user(self.people['Admin'].user_id)
        user=frappe.get_doc('User',self.people['Employee'].user_id)
        user.append('roles',{'role':'System Manager'})
        with self.assertRaises(frappe.PermissionError):user.save(ignore_permissions=True)

    def test_public_candidate_flow_is_independent_of_hrms_access(self):
        from types import SimpleNamespace
        frappe.set_user(self.people['Employee'].user_id)
        previous=getattr(frappe.local,'request',None)
        try:
            frappe.db.set_value('Employee',self.people['Employee'].name,'custom_sr_status','Suspended')
            frappe.local.request=SimpleNamespace(path='/api/method/sr_hrms.services.joining.request_code')
            access.before_request()
            frappe.local.request=SimpleNamespace(path='/api/method/sr_hrms.services.employee_access.set_access')
            with self.assertRaises(frappe.PermissionError):access.before_request()
        finally:frappe.local.request=previous
