import unittest
from unittest.mock import MagicMock, patch

import frappe
from sr_hrms.services import appointment_employee as sync


class EmployeeTermsTests(unittest.TestCase):
    def setUp(self):
        self.employee=MagicMock()
        self.employee.company='Test Company'
        self.employee.name='EMP-TEST'
        self.employee.get.side_effect=lambda key: ''
        self.doc=frappe._dict(employee='EMP-TEST',company='Test Company',name='LETTER-TEST')
        self.details=dict(template_snapshot={'letter_kind':'Appointment Letter'},
            employee_profile_baseline=sync.snapshot(self.employee),
            values=dict(designation='Engineer',department='Engineering',
                employment_type='Full-time',work_location='Office',joining_date='2026-11-01'))
        self.lookups=[]
        def lookup(doctype, **kwargs):
            self.lookups.append((doctype,kwargs))
            return [doctype+'-ID']
        self.addCleanup(patch.stopall)
        patch.object(frappe,'get_doc',return_value=self.employee).start()
        self.masters=patch.object(frappe,'get_all',side_effect=lookup).start()

    def test_all_terms_resolve_to_company_master_ids(self):
        sync.apply(self.doc,self.details)
        self.employee.update.assert_called_once_with(dict(designation='Designation-ID',
            department='Department-ID',employment_type='Employment Type-ID',
            branch='Branch-ID',date_of_joining='2026-11-01'))
        self.employee.save.assert_called_once_with(ignore_permissions=True)
        for doctype,query in self.lookups:
            self.assertEqual(query['filters']['company'],'Test Company')
            if doctype=='Department':self.assertEqual(query['filters']['is_group'],0)
        self.assertEqual(self.details['employee_profile_sync']['employee'],'EMP-TEST')

    def test_missing_or_ambiguous_masters_do_not_write(self):
        for matches in ([],['one','two']):
            self.masters.side_effect=None
            self.masters.return_value=matches
            with self.assertRaises(frappe.ValidationError):sync.apply(self.doc,self.details)
        self.employee.update.assert_not_called()
        self.employee.save.assert_not_called()

    def test_legacy_letters_require_review_before_sync(self):
        self.details.pop('employee_profile_baseline')
        with self.assertRaises(frappe.ValidationError):sync.apply(self.doc,self.details)
        self.employee.save.assert_not_called()

    def test_foreign_employee_is_rejected(self):
        self.employee.company='Another Company'
        with self.assertRaises(frappe.PermissionError):sync.apply(self.doc,self.details)
        self.employee.save.assert_not_called()
