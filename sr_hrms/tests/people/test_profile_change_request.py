import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase

from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestEmployeeProfileChangeRequest(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Profile")
        self.masters = create_company_masters(self.company)
        self.employee_user = create_user("Employee HRO")
        self.manager = create_user("HR HRO")
        assign_company(self.manager, self.company)
        self.employee = create_employee(
            self.company,
            self.masters,
            user_id=self.employee_user.name,
        )

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_employee_request_approval_and_application_audit(self):
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc(
            {
                "doctype": "Employee Profile Change Request",
                "employee": self.employee.name,
                "change_category": "Contact",
                "requested_change": "Change personal email to updated@example.com",
                "reason": "Old address is no longer used",
            }
        ).insert()
        request.submit_for_review()

        frappe.set_user(self.manager.name)
        request.reload()
        request.approve("Verified with employee")
        self.employee.reload()
        self.employee.personal_email = "updated@example.com"
        self.employee.save()
        # Frappe suppresses automatic Version creation while running tests.
        employee_gateway.get_doc(
            {
                "doctype": "Version",
                "ref_doctype": "Employee HRO",
                "docname": self.employee.name,
                "data": "{}",
            }
        ).insert(ignore_permissions=True)

        version = employee_gateway.get_all(
            "Version",
            filters={"ref_doctype": "Employee HRO", "docname": self.employee.name},
            order_by="creation desc",
            pluck="name",
            limit_page_length=1,
        )[0]
        request.reload()
        self.assertIn(version, request.get_application_versions())
        # Desk sends Date/Datetime fields as JSON strings, unlike a DB-loaded doc.
        request = employee_gateway.get_doc(frappe.parse_json(frappe.as_json(request)))
        request.mark_applied(version)
        self.assertEqual(request.status, "Applied")
        self.assertEqual(request.applied_version, version)

    def test_legal_identity_request_requires_proof(self):
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(
                {
                    "doctype": "Employee Profile Change Request",
                    "employee": self.employee.name,
                    "change_category": "Legal Identity",
                    "requested_change": "Correct legal surname",
                    "reason": "Legal name changed",
                }
            ).insert()

    def test_private_evidence_survives_employee_submit_and_hr_review(self):
        from frappe.utils.file_manager import save_file
        from pathlib import Path
        frappe.set_user(self.employee_user.name)
        evidence = save_file('audit-proof.txt', frappe.generate_hash(length=32).encode(),
                             None, None, is_private=1)
        try:
            request = employee_gateway.get_doc(dict(doctype='Employee Profile Change Request',
                employee=self.employee.name, change_category='Legal Identity',
                requested_change='Correct surname', reason='Verified supporting evidence',
                supporting_document=evidence.file_url)).insert()
            request.submit_for_review()
            frappe.set_user(self.manager.name)
            request.reload()
            request.approve('Private evidence verified')
            self.assertEqual(request.status, 'Approved')
        finally:
            Path(evidence.get_full_path()).unlink(missing_ok=True)

    def test_fake_private_path_is_rejected_on_insert(self):
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(dict(doctype='Employee Profile Change Request',
                employee=self.employee.name, change_category='Legal Identity',
                requested_change='Correct surname', reason='Invalid evidence probe',
                supporting_document='/private/files/nonexistent-audit-proof.pdf')).insert()

    def test_direct_application_rejects_old_wrong_employee_and_requester(self):
        old_version = employee_gateway.get_doc(dict(doctype="Version", ref_doctype="Employee HRO",
            docname=self.employee.name, data="{}")).insert(ignore_permissions=True)
        other = create_employee(self.company, self.masters)
        wrong_version = employee_gateway.get_doc(dict(doctype="Version", ref_doctype="Employee HRO",
            docname=other.name, data="{}")).insert(ignore_permissions=True)
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc(dict(doctype="Employee Profile Change Request",
            employee=self.employee.name, change_category="Contact",
            requested_change="Update contact", reason="R4 negative regression")).insert()
        request.submit_for_review()
        frappe.set_user(self.manager.name)
        request.approve()
        for version in (old_version.name, wrong_version.name, "missing-r4-version"):
            payload = employee_gateway.get_doc(frappe.parse_json(frappe.as_json(request)))
            with self.assertRaises(frappe.ValidationError):
                payload.mark_applied(version)
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.PermissionError):
            request.mark_applied(old_version.name)
        self.assertEqual(employee_gateway.get_value(request.doctype, request.name, "status"), "Approved")

    def test_rejection_requires_notes_and_is_final(self):
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc(
            {
                "doctype": "Employee Profile Change Request",
                "employee": self.employee.name,
                "change_category": "Contact",
                "requested_change": "Change alternate phone number",
                "reason": "Old number is inactive",
            }
        ).insert()
        request.submit_for_review()

        frappe.set_user(self.manager.name)
        request.reload()
        with self.assertRaises(frappe.ValidationError):
            request.reject()
        request.reject("Proof was insufficient")
        self.assertEqual(request.status, "Rejected")
        with self.assertRaises(frappe.ValidationError):
            request.approve()
