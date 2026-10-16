import unittest
from types import SimpleNamespace
from unittest.mock import patch
import frappe
from sr_hrms import standard_backend


class TestStandardBackend(unittest.TestCase):
    def test_dependency_missing_is_explicit(self):
        with patch("frappe.get_installed_apps", return_value=["frappe"]):
            with self.assertRaises(frappe.ValidationError):
                standard_backend.check_dependencies()

    def test_dependencies_present(self):
        with patch("frappe.get_installed_apps", return_value=["frappe", "erpnext", "hrms"]):
            standard_backend.check_dependencies()

    def test_native_document_is_allowed(self):
        standard_backend.guard_legacy_write(SimpleNamespace(doctype="Employee"))

    def test_legacy_document_write_is_blocked(self):
        with patch.dict(frappe.flags, {"in_migrate": False}):
            with self.assertRaises(frappe.ValidationError):
                standard_backend.guard_legacy_write(SimpleNamespace(doctype="Employee HRO"))

    def test_legacy_rpc_path_is_blocked_before_dispatch(self):
        with patch.object(frappe.local, "request", SimpleNamespace(path="/api/method/sr_hrms.single_company.save_user"), create=True), \
                patch.object(frappe.local, "form_dict", frappe._dict(), create=True):
            with self.assertRaises(frappe.ValidationError):
                standard_backend.guard_legacy_api()

    def test_native_device_rpc_is_allowed(self):
        with patch.object(frappe.local, "request", SimpleNamespace(path="/api/method/sr_hrms.api.standard_device.ingest_punches"), create=True), \
                patch.object(frappe.local, "form_dict", frappe._dict(), create=True):
            standard_backend.guard_legacy_api()

    def test_legacy_document_action_is_blocked(self):
        with patch.object(frappe.local, "request", SimpleNamespace(path="/api/method/run_doc_method"), create=True), \
                patch.object(frappe.local, "form_dict", frappe._dict(docs='{"doctype":"Payroll Entry HRO"}'), create=True):
            with self.assertRaises(frappe.ValidationError):
                standard_backend.guard_legacy_api()
