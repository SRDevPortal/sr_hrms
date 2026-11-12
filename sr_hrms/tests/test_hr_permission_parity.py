import importlib
import unittest
from unittest.mock import patch
import frappe
from sr_hrms import single_company as scope


class HRPermissionParityTests(unittest.TestCase):
    def roles(self, role):
        return patch.object(frappe, 'get_roles', return_value=[role])

    def test_settings_allow_hr_but_not_employee_or_user_admin(self):
        with patch.object(scope, 'is_admin', return_value=False), self.roles('HR HRO'):
            scope.require_hr_settings()
            with self.assertRaises(frappe.PermissionError):scope.require_admin()
        with patch.object(scope, 'is_admin', return_value=False), self.roles('Employee HRO'):
            with self.assertRaises(frappe.PermissionError):scope.require_hr_settings()

    def test_delete_guards_allow_own_company_hr_only(self):
        names=['attendance','attendance_request','leave_allocation','leave_application','salary_structure','salary_structure_assignment']
        def document(company):
            return frappe._dict(company=company,employee='TEST-EMPLOYEE',attendance_date='2026-10-01',
                                _approved_benefit=lambda day: [])
        with patch.object(scope,'is_admin',return_value=False),patch.object(scope,'company',return_value='A'), \
                patch.object(frappe,'get_doc') as lock:
            for name in names:
                guard=importlib.import_module('sr_hrms.services.transaction_rules.'+name).Rules.on_trash
                with self.subTest(doctype=name),self.roles('HR HRO'):
                    guard(document('A'))
                    lock.reset_mock()
                    with self.assertRaises(frappe.PermissionError):guard(document('B'))
                    lock.assert_not_called()
                with self.roles('Employee HRO'):
                    with self.assertRaises(frappe.PermissionError):guard(document('A'))
                    lock.assert_not_called()

    def test_authorized_attendance_deletion_still_checks_approved_benefit(self):
        from sr_hrms.services.transaction_rules.attendance import Rules
        doc=frappe._dict(company='A',employee='TEST-EMPLOYEE',attendance_date='2026-10-01',
                         _approved_benefit=lambda day: ['APPROVED-BENEFIT'])
        with patch.object(scope,'is_admin',return_value=False),patch.object(scope,'company',return_value='A'), \
                self.roles('HR HRO'),patch.object(frappe,'get_doc') as lock:
            with self.assertRaisesRegex(frappe.ValidationError,'Reverse the approved holiday-work benefit'):
                Rules.on_trash(doc)
            lock.assert_called_once_with('Employee','TEST-EMPLOYEE',for_update=True)

    def test_payroll_and_exit_status_locks_remain(self):
        from sr_hrms.services.transaction_rules.payroll_entry import Rules as Payroll
        from sr_hrms.services.transaction_rules.employee_separation import Rules as Exit
        from sr_hrms.services.transaction_rules.salary_slip import Rules as Slip
        with patch.object(scope,'is_admin',return_value=False),patch.object(scope,'company',return_value='A'),self.roles('HR HRO'):
            Payroll.on_trash(frappe._dict(company='A',status='Draft'))
            for status in ('Submitted','Paid/Locked','Reviewed','Approved'):
                with self.assertRaises(frappe.ValidationError):Payroll.on_trash(frappe._dict(company='A',status=status))
            Exit.on_trash(frappe._dict(company='A',status='Cancelled'))
            with self.assertRaises(frappe.ValidationError):Exit.on_trash(frappe._dict(company='A',status='Completed'))
            with self.assertRaises(frappe.ValidationError):Slip.on_trash(frappe._dict(company='A',status='Submitted'))
