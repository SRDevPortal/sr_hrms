import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from sr_hrms.sr_hrms.doctype.employee_profile_change_request.employee_profile_change_request import EmployeeProfileChangeRequest
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user, assign_company
from frappe.utils import today, add_days


class HRLeaveSetupTests(FrappeTestCase):
    def test_hr_creates_submitted_setup_without_broader_access(self):
        from sr_hrms.setup import staff_operational_permissions as policy
        from sr_hrms.services import employee_gateway as gateway
        frappe.set_user('Administrator')
        with patch.object(policy, 'managed_types', return_value=['Leave Policy Assignment', 'Leave Allocation']):
            policy.install()
            before = frappe.db.count('Custom DocPerm')
            policy.install()
            self.assertEqual(before, frappe.db.count('Custom DocPerm'))
        company = create_company('Audit leave repair')
        employee = create_employee(company, create_company_masters(company))
        user = create_user('HR HRO')
        assign_company(user, company)
        leave_type = gateway.get_doc(dict(doctype='Leave Type', company=company.name,
            leave_type_name='Audit Leave '+frappe.generate_hash(length=6))).insert()
        period = gateway.get_doc(dict(doctype='Leave Period',company=company.name,
            period_name='Audit Period',from_date=today(),to_date=add_days(today(),30))).insert()
        leave_policy = gateway.get_doc(dict(doctype='Leave Policy',company=company.name,
            policy_name='Audit Policy',leave_policy_details=[dict(leave_type=leave_type.name,annual_allocation=18)])).insert()
        frappe.set_user(user.name)
        try:
            assignment = gateway.get_doc(dict(doctype='Leave Policy Assignment',company=company.name,
                employee=employee.name,leave_policy=leave_policy.name,from_date=today(),status='Active')).insert()
            allocation = gateway.get_doc(dict(doctype='Leave Allocation',company=company.name,
                employee=employee.name,leave_type=leave_type.name,leave_period=period.name,
                from_date=today(),to_date=add_days(today(),30),allocated_leaves=3,status='Active')).insert()
            self.assertEqual(assignment.docstatus,1)
            self.assertEqual(allocation.docstatus,1)
            allocation.allocated_leaves=4
            allocation.save()
            self.assertFalse(frappe.has_permission('User','create'))
            for dt in ('Leave Allocation','Leave Policy Assignment'):
                self.assertFalse(frappe.has_permission(dt,'submit',user='Guest'))
        finally:
            frappe.set_user('Administrator')


class SupportingEvidenceTests(unittest.TestCase):
    def request(self):
        return frappe._dict(doctype='Employee Profile Change Request', name='request-a',
                            employee='employee-a', requested_by='owner@example.invalid',
                            change_category='Legal Identity', supporting_document='/private/files/proof.pdf')

    def validate(self, request):
        EmployeeProfileChangeRequest._validate_supporting_document(request)

    def test_missing_file_record_rejected(self):
        with patch.object(frappe, 'get_all', return_value=[]):
            with self.assertRaises(frappe.ValidationError):
                self.validate(self.request())

    def test_rejection_does_not_require_missing_legacy_evidence(self):
        request = self.request()
        request.status = 'Rejected'
        with patch.object(frappe, 'get_all') as files:
            self.validate(request)
            files.assert_not_called()

    def test_private_file_access_association_and_disk_presence(self):
        with tempfile.TemporaryDirectory() as folder:
            proof = Path(folder) / 'proof.pdf'
            proof.write_bytes(b'%PDF-1.4 test')
            evidence = frappe._dict(file_url='/private/files/proof.pdf', owner='owner@example.invalid',
                attached_to_doctype='Employee', attached_to_name='employee-a',
                get_full_path=lambda: str(proof))
            with patch.object(frappe, 'get_all', return_value=['file-a']), \
                 patch.object(frappe, 'get_doc', return_value=evidence), \
                 patch.object(frappe, 'has_permission', return_value=True) as permission, \
                 patch.object(frappe, 'get_site_path', return_value=folder):
                self.validate(self.request())
                permission.return_value = False
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())
                permission.return_value = True
                evidence.attached_to_name = 'employee-b'
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())
                evidence.attached_to_doctype = None
                evidence.attached_to_name = None
                self.validate(self.request())  # own fresh upload before first save
                evidence.owner = 'another@example.invalid'
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())
                evidence.owner = 'owner@example.invalid'
                proof.unlink()
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())

    def test_public_url_and_outside_private_directory_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            outside = Path(folder) / 'outside.pdf'
            outside.write_bytes(b'%PDF')
            evidence = frappe._dict(file_url='/files/outside.pdf', owner='owner@example.invalid',
                attached_to_doctype=None, attached_to_name=None, get_full_path=lambda: str(outside))
            with patch.object(frappe, 'get_all', return_value=['file']), \
                 patch.object(frappe, 'get_doc', return_value=evidence), \
                 patch.object(frappe, 'has_permission', return_value=True), \
                 patch.object(frappe, 'get_site_path', return_value=str(Path(folder) / 'private')):
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())
                evidence.file_url = '/private/files/outside.pdf'
                with self.assertRaises(frappe.ValidationError):
                    self.validate(self.request())
