import unittest
import frappe
from frappe.utils import today, add_days, getdate
from sr_hrms.tests import test_employee_activation as activation_fixture
from sr_hrms.setup.native_master_schema import reconcile_shift_assignment_permissions

class ShiftAssignmentPermissionsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = activation_fixture.ActivationTests()
        self.fixture.setUp()
        self.fixture.activate()
        self.employee = self.fixture.employee.reload()
        self.shift = frappe.db.get_value('Shift Type', {'company':self.employee.company, 'disabled':0}, 'name')
        self.assertTrue(self.shift)
        self.hr = frappe.get_doc(dict(doctype='User',email='shift-hr-'+frappe.generate_hash(length=10)+'@example.invalid',first_name='Shift QA',enabled=1,user_type='System User',hro_role='HR HRO',roles=[dict(role='HR HRO')],send_welcome_email=0)).insert(ignore_permissions=True).name
        reconcile_shift_assignment_permissions()
        frappe.set_user(self.hr)

    def tearDown(self):
        self.fixture.tearDown()
        frappe.clear_cache(doctype='Shift Assignment')

    def assignment(self):
        return frappe.get_doc(dict(doctype='Shift Assignment', employee=self.employee.name,
            shift_type=self.shift, company=self.employee.company, status='Active',
            from_date=add_days(today(),10), to_date=add_days(today(),15)))

    def test_hr_create_update_cancel_and_amend(self):
        doc=self.assignment().insert()
        self.assertEqual(doc.docstatus,1)
        doc=frappe.get_doc('Shift Assignment',doc.name) # discard auto-submit's in-memory ignore_permissions
        self.assertFalse(doc.flags.ignore_permissions)
        self.assertTrue(doc.has_permission('submit'))
        doc.to_date=add_days(today(),16)
        doc.save()
        self.assertEqual(getdate(doc.reload().end_date),getdate(add_days(today(),16)))
        doc.cancel()
        self.assertEqual(doc.docstatus,2)
        amended=self.assignment()
        amended.amended_from=doc.name
        amended.insert()
        self.assertEqual(amended.docstatus,1)
        self.assertEqual(amended.amended_from,doc.name)

    def test_active_overlap_still_blocked(self):
        self.assignment().insert()
        with self.assertRaises(frappe.ValidationError):self.assignment().insert()

    def test_employee_cannot_manage_and_hr_remains_company_scoped(self):
        doc=self.assignment().insert()
        doc=frappe.get_doc('Shift Assignment',doc.name)
        for permission in ('write','create','submit','cancel','amend'):
            self.assertFalse(frappe.has_permission('Shift Assignment',permission,doc=doc,user=self.fixture.email),permission)
        doc.company='Unrelated company'
        self.assertFalse(doc.has_permission('write',user=self.hr))

    def test_existing_grants_repaired_idempotently(self):
        frappe.set_user('Administrator')
        key={'parent':'Shift Assignment','role':'HR HRO','permlevel':0}
        frappe.db.set_value('Custom DocPerm',key,{'submit':0,'cancel':0,'amend':0})
        for _ in range(2):reconcile_shift_assignment_permissions()
        rows=frappe.get_all('Custom DocPerm',filters=key,fields=['submit','cancel','amend'])
        self.assertEqual(len(rows),1)
        self.assertTrue(all(rows[0][k] for k in ('submit','cancel','amend')))
