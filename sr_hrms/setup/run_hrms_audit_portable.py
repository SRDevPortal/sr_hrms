"""Run explicitly selected, database-free audit tests; emit per-test evidence.

Run with the installed Frappe bench Python. No site initialization or DB writes.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class Result(unittest.TextTestResult):
    records = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.records.append(dict(test=test.id(), status="PASS"))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.records.append(dict(test=test.id(), status="FAIL", evidence=self._exc_info_to_string(err, test)))

    def addError(self, test, err):
        super().addError(test, err)
        self.records.append(dict(test=test.id(), status="FAIL", evidence=self._exc_info_to_string(err, test)))


if __name__ == "__main__":
    modules = ["test_standard_hrms_audit", "test_standard_hrms_prototype",
               "test_standard_ui_contract", "test_native_employee_layout", "test_hrms_audit_policy",
               "attendance.test_simulated_punches"]
    suite = unittest.defaultTestLoader.loadTestsFromNames(["sr_hrms.tests." + m for m in modules])
    result = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
    output = Path(sys.argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(dict(tests=result.testsRun, records=result.records), indent=2))
    sys.exit(not result.wasSuccessful())
