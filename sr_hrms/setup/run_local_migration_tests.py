"""Run regression groups on the local site without committing test fixtures."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe


class Result(unittest.TextTestResult):
    baseline_unique_labels = []

    def startTest(self, test):
        # Fixtures switch company scope inside one process. Frappe's request-local
        # new-document templates must not retain the preceding fixture's company.
        frappe.local.new_doc_templates = {}
        # Framework class cleanup rolls back the role fixtures as well. Restore
        # them in the next test transaction, never in persistent site settings.
        from sr_hrms.single_company import LEGACY_ROLES
        for role in LEGACY_ROLES:
            frappe.db.set_value("Role", role, "disabled", 0)
        # Historical tests use fixed master labels (Casual Leave, Basic, etc.).
        # Isolate the live site's baseline labels in this rolled-back transaction
        # while retaining native uniqueness checks for all newly created fixtures.
        for doctype, name, field in self.baseline_unique_labels:
            frappe.db.set_value(doctype, name, field, 'Baseline ' + name, update_modified=False)
        super().startTest(test)

    def addError(self, test, err):
        super().addError(test, err)
        self.stream.writeln(self._exc_info_to_string(err, test))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.stream.writeln(self._exc_info_to_string(err, test))

    def stopTest(self, test):
        # Every test builds its own fixtures. Native global master uniqueness
        # must not collide with fixtures left behind by the preceding test.
        frappe.db.rollback()
        frappe.clear_cache()
        super().stopTest(test)


def run(groups=("attendance", "payroll", "access", "leave", "people", "reports"), failfast=False, names=None):
    from sr_hrms.services.native_employee import require_local_admin
    require_local_admin()
    from sr_hrms.tests.shared.base import isolate_legacy_defaults
    from sr_hrms.single_company import LEGACY_ROLES
    isolate_legacy_defaults()
    root = Path(frappe.get_app_path("sr_hrms"))
    suite = unittest.TestSuite()
    if names:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromNames(names))
    else:
        for group in groups:
            suite.addTests(unittest.defaultTestLoader.discover(str(root / "tests" / group),
                           pattern="test_*.py", top_level_dir=str(root.parent)))
    previous_company = frappe.conf.get("hro_company")
    previous_test_flag = frappe.flags.in_test
    Result.baseline_unique_labels = [(dt, name, field) for dt, field in
        [('Leave Type', 'leave_type_name'), ('Salary Component', 'salary_component')]
        for name in frappe.get_all(dt, pluck='name')]
    try:
        frappe.flags.in_test = True
        # FrappeTestCase.setUpClass normally commits. Tests here must never
        # persist role changes or synthetic employees on the user's local site.
        with patch.object(frappe.db, "commit"), patch.object(frappe, "enqueue"), patch.object(frappe, "sendmail"):
            for role in LEGACY_ROLES:
                frappe.db.set_value("Role", role, "disabled", 0)
            frappe.clear_cache()
            result = unittest.TextTestRunner(verbosity=2, failfast=failfast, resultclass=Result).run(suite)
        return {"tests": result.testsRun, "passed": result.wasSuccessful(),
                "skipped": [{"test":str(test), "reason":reason} for test,reason in result.skipped],
                "errors": [str(test) for test, _ in result.errors],
                "failures": [str(test) for test, _ in result.failures]}
    finally:
        frappe.db.rollback()
        frappe.conf.hro_company = previous_company
        frappe.flags.in_test = previous_test_flag
        frappe.clear_cache()
