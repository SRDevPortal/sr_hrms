import frappe
from unittest.mock import patch
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_user, create_employee, assign_company
from sr_hrms.setup.request_approval import restrict_shared_administration


class SharedAdminBoundaryTests(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company=create_company('Shared administration'); self.masters=create_company_masters(self.company)
        self.target=create_user('Employee HRO')

    def test_hrms_roles_cannot_edit_other_user_or_smtp_but_system_admin_can(self):
        restrict_shared_administration()
        original=self.target.first_name
        for role in ('HR HRO','Admin HRO'):
            actor=create_user(role); assign_company(actor,self.company)
            frappe.set_user(actor.name)
            doc=frappe.get_doc('User',self.target.name); doc.first_name='Forbidden edit'
            with self.assertRaises(frappe.PermissionError): doc.save()
            self.assertFalse(frappe.has_permission('Email Account','write'))
            from sr_hrms.single_company import save_user
            with self.assertRaises(frappe.PermissionError): save_user(self.target.name,'Forbidden edit')
            frappe.set_user('Administrator')
            self.assertEqual(frappe.db.get_value('User',self.target.name,'first_name'),original)
        manager=create_user('System Manager')
        frappe.set_user(manager.name)
        doc=frappe.get_doc('User',self.target.name); doc.first_name='Approved native User edit'; doc.save()
        self.assertEqual(frappe.db.get_value('User',self.target.name,'first_name'),'Approved native User edit')
        self.assertNotIn('Admin HRO',frappe.get_roles(manager.name))

    def test_migration_preserves_independent_system_manager_and_other_roles(self):
        actor=create_user('System Manager'); actor.add_roles('HR HRO')
        before=set(frappe.get_roles(actor.name))
        restrict_shared_administration(); restrict_shared_administration()
        self.assertEqual(set(frappe.get_roles(actor.name)),before)
        frappe.set_user(actor.name)
        self.assertTrue(frappe.has_permission('Email Account','write'))
        doc=frappe.get_doc('User',self.target.name); doc.first_name='Native authority retained'; doc.save()

    def test_fresh_staff_link_skips_only_individual_employee_restriction(self):
        for role in ('HR HRO','Admin HRO'):
            user=create_user(role); assign_company(user,self.company)
            frappe.conf.hro_company=self.company.name
            with patch.dict(frappe.conf,{'employee_owned_hrms_access':0}), patch('sr_hrms.services.employee_activation.invite_on_activation'):
                person=create_employee(self.company,self.masters,user_id=user.name,create_user_permission=1)
            self.assertFalse(frappe.db.exists('User Permission',{'user':user.name,'allow':'Employee','for_value':person.name}))
            self.assertTrue(frappe.db.exists('User Permission',{'user':user.name,'allow':'Company','for_value':self.company.name}))
            self.assertEqual(frappe.db.get_value('Employee',person.name,'user_id'),user.name)
            frappe.conf.hro_company=None

    def test_normal_employee_retains_native_self_restriction(self):
        assign_company(self.target,self.company)
        frappe.conf.hro_company=self.company.name
        with patch.dict(frappe.conf,{'employee_owned_hrms_access':0}), patch('sr_hrms.services.employee_activation.invite_on_activation'):
            person=create_employee(self.company,self.masters,user_id=self.target.name,create_user_permission=1)
        self.assertTrue(frappe.db.exists('User Permission',{'user':self.target.name,'allow':'Employee','for_value':person.name}))
