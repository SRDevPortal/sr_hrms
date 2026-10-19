"""Real MariaDB regressions; run only on a disposable migration rehearsal site.

DDL commits independently of Frappe's test rollback, so this suite explicitly
removes its fixtures and restores every application index.
"""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from sr_hrms.setup import unique_constraints as repair


class UniqueConstraintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not frappe.local.site.startswith("sr-constraint-rehearsal"):
            raise unittest.SkipTest("Requires disposable sr-constraint-rehearsal site (DDL tests)")

    def setUp(self):
        self.created = []
        for dt, _, index in repair.CONSTRAINTS:
            if frappe.db.sql(f"SHOW INDEX FROM {repair.quote('tab' + dt)} WHERE Key_name=%s", index):
                frappe.db.sql_ddl(f"ALTER TABLE {repair.quote('tab' + dt)} DROP INDEX {repair.quote(index)}")

    def tearDown(self):
        frappe.db.rollback()
        for dt, name in reversed(self.created):
            frappe.db.delete(dt, {"name": name})
        frappe.db.commit()
        repair.ensure_constraints()
        frappe.db.commit()

    def row(self, dt, suffix, **values):
        name = "unique-repair-test-" + suffix
        doc = frappe.get_doc(dict(doctype=dt, name=name, **values))
        doc.db_insert()
        self.created.append((dt, name))
        return name

    def attendance(self, suffix, **values):
        return self.row("Attendance", suffix, employee="repair-employee",
                        attendance_date="2026-10-15", company="repair-company", **values)

    def test_every_declared_key_repaired_and_replay_is_idempotent(self):
        for number, (dt, fields, _) in enumerate(repair.CONSTRAINTS):
            values = {f: ("2026-10-15" if f == "attendance_date" else "repair-key-" + f) for f in fields}
            self.row(dt, str(number) + "-old", docstatus=0, **values)
            self.row(dt, str(number) + "-keep", docstatus=1, **values)
        repair.ensure_constraints()
        frappe.db.commit()
        for number, (dt, fields, index) in enumerate(repair.CONSTRAINTS):
            self.assertFalse(frappe.db.exists(dt, "unique-repair-test-" + str(number) + "-old"))
            self.assertTrue(frappe.db.exists(dt, "unique-repair-test-" + str(number) + "-keep"))
            self.assertFalse(repair.duplicate_groups(dt, fields))
            self.assertTrue(frappe.db.sql(f"SHOW INDEX FROM {repair.quote('tab' + dt)} WHERE Key_name=%s", index))
        repair.ensure_constraints()
        for number, (dt, _, _) in enumerate(repair.CONSTRAINTS):
            self.assertTrue(frappe.db.exists(dt, "unique-repair-test-" + str(number) + "-keep"))

    def test_submitted_wins_and_link_dynamic_link_and_file_follow_it(self):
        old = self.attendance("old", docstatus=2)
        keep = self.attendance("keep", docstatus=1, working_hours=8)
        checkin = self.row("Employee Checkin", "checkin", attendance=old)
        comment = self.row("Comment", "comment", reference_doctype="Attendance", reference_name=old)
        message = self.row("HR Message", "message", reference_doctype="Attendance", reference_name=old)
        attachment = self.row("File", "file", attached_to_doctype="Attendance", attached_to_name=old,
                              file_name="evidence.txt", file_url="/private/files/evidence.txt", is_private=1)
        repair.reconcile("Attendance", ["employee", "attendance_date"])
        self.assertEqual(frappe.db.get_value("Employee Checkin", checkin, "attendance"), keep)
        self.assertEqual(frappe.db.get_value("Comment", comment, "reference_name"), keep)
        self.assertEqual(frappe.db.get_value("HR Message", message, "reference_name"), keep)
        self.assertEqual(frappe.db.get_value("File", attachment, "attached_to_name"), keep)
        self.assertEqual(frappe.db.get_value("Attendance", keep, "working_hours"), 8)

    def test_latest_modified_breaks_same_status_tie(self):
        old = self.attendance("old", docstatus=1)
        keep = self.attendance("keep", docstatus=1)
        frappe.db.set_value("Attendance", old, "modified", "2026-01-01", update_modified=False)
        frappe.db.set_value("Attendance", keep, "modified", "2026-10-01", update_modified=False)
        repair.reconcile("Attendance", ["employee", "attendance_date"])
        self.assertTrue(frappe.db.exists("Attendance", keep))
        self.assertFalse(frappe.db.exists("Attendance", old))

    def test_archive_failure_never_deletes_records(self):
        old = self.attendance("old")
        keep = self.attendance("keep")
        with patch.object(repair, "_archive", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                repair.reconcile("Attendance", ["employee", "attendance_date"])
        self.assertTrue(frappe.db.exists("Attendance", keep))
        self.assertTrue(frappe.db.exists("Attendance", old))

    def test_case_insensitive_keys_use_database_collation(self):
        old = self.row("Employee", "old", company="repair-company", employee_number="SAME")
        keep = self.row("Employee", "keep", company="repair-company", employee_number="same", docstatus=1)
        repair.reconcile("Employee", ["company", "employee_number"])
        self.assertFalse(frappe.db.exists("Employee", old))
        self.assertTrue(frappe.db.exists("Employee", keep))

    def test_blank_optional_keys_and_nulls_do_not_merge_unrelated_native_rows(self):
        for dt, field in repair.OPTIONAL_IDENTITIES.items():
            for suffix, value in (("a", ""), ("b", ""), ("c", None)):
                values = {f: "repair-key" for d, fields, _ in repair.CONSTRAINTS if d == dt for f in fields}
                values[field] = value
                self.row(dt, dt.replace(" ", "") + suffix, **values)
        repair.ensure_constraints()
        for dt, name in self.created:
            self.assertTrue(frappe.db.exists(dt, name))

    def test_parent_merge_reconciles_new_dependent_duplicates(self):
        old = self.row("Employee", "old", company="repair-company", employee_number="same")
        keep = self.row("Employee", "keep", company="repair-company", employee_number="same", docstatus=1)
        self.row("Attendance", "old-att", employee=old, attendance_date="2026-10-15")
        att = self.row("Attendance", "keep-att", employee=keep, attendance_date="2026-10-15", docstatus=1)
        # A downstream index can already exist when a parent starts conflicting.
        frappe.db.add_unique("Attendance", ["employee", "attendance_date"], "uniq_attendance_employee_date")
        repair.ensure_constraints()
        self.assertEqual(frappe.db.get_value("Attendance", att, "employee"), keep)
        self.assertFalse(frappe.db.exists("Attendance", "unique-repair-test-old-att"))

    def test_archive_includes_children_and_original_reference_values(self):
        old = self.row("Salary Structure", "old", company="repair-company", structure_name="same")
        keep = self.row("Salary Structure", "keep", company="repair-company", structure_name="same", docstatus=1)
        child = self.row("Salary Detail", "child", parent=old, parenttype="Salary Structure",
                         parentfield="earnings", amount=123)
        assignment = self.row("Salary Structure Assignment", "assignment", salary_structure=old, base=987)
        with patch.object(repair, "_archive", wraps=repair._archive) as archive:
            repair.reconcile("Salary Structure", ["company", "structure_name"])
        payload = archive.call_args.args[0]
        self.assertEqual(payload["removed"]["name"], old)
        self.assertEqual(payload["children"][0]["row"]["amount"], 123)
        self.assertFalse(frappe.db.exists("Salary Detail", child))
        self.assertEqual(frappe.db.get_value("Salary Structure Assignment", assignment, "salary_structure"), keep)
        self.assertEqual(frappe.db.get_value("Salary Structure Assignment", assignment, "base"), 987)

    def test_snapshot_is_private_and_complete_before_return(self):
        path = Path(repair._archive({"retained": "one", "removed": "two"}))
        self.assertEqual(json.loads(path.read_text())["removed"], "two")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_unknown_database_errors_propagate(self):
        with patch.object(repair, "_add_unique", side_effect=RuntimeError("DDL failed")):
            with self.assertRaisesRegex(RuntimeError, "DDL failed"):
                repair.ensure_constraints()

    def test_reported_attendance_failure_is_repaired_and_future_duplicates_rejected(self):
        self.attendance("old", docstatus=0)
        keep = self.attendance("keep", docstatus=1)
        with self.assertRaises(Exception) as caught:
            frappe.db.add_unique("Attendance", ["employee", "attendance_date"], "uniq_attendance_employee_date")
        self.assertEqual(caught.exception.args[0], 1062)
        repair.ensure_constraints()
        self.assertTrue(frappe.db.exists("Attendance", keep))
        with self.assertRaises(Exception):
            self.attendance("must-reject", docstatus=1)

    def test_other_employees_and_dates_are_untouched(self):
        self.attendance("old", docstatus=0)
        self.attendance("keep", docstatus=1)
        other_employee = self.row("Attendance", "other-employee", employee="other-employee",
                                  attendance_date="2026-10-15", working_hours=7)
        other_date = self.row("Attendance", "other-date", employee="repair-employee",
                              attendance_date="2026-10-16", working_hours=6)
        before = {n: frappe.db.get_value("Attendance", n, "*", as_dict=True)
                  for n in (other_employee, other_date)}
        repair.reconcile("Attendance", ["employee", "attendance_date"])
        for name, values in before.items():
            self.assertEqual(frappe.db.get_value("Attendance", name, "*", as_dict=True), values)

    def test_incorrect_existing_index_definition_is_replaced(self):
        frappe.db.sql_ddl("ALTER TABLE `tabAttendance` ADD INDEX "
                         "`uniq_attendance_employee_date` (`attendance_date`)")
        repair.ensure_constraints()
        self.assertEqual(repair.verify_constraints(), len(repair.CONSTRAINTS))

    def test_amendment_reference_does_not_become_self_link(self):
        old = self.attendance("old", docstatus=2)
        keep = self.attendance("keep", docstatus=1, amended_from=old)
        repair.reconcile("Attendance", ["employee", "attendance_date"])
        self.assertIsNone(frappe.db.get_value("Attendance", keep, "amended_from"))

    def test_employee_does_not_become_own_manager_after_merge(self):
        old = self.row("Employee", "old", company="repair-company", employee_number="same")
        keep = self.row("Employee", "keep", company="repair-company", employee_number="same",
                        docstatus=1, reports_to=old)
        repair.reconcile("Employee", ["company", "employee_number"])
        self.assertIsNone(frappe.db.get_value("Employee", keep, "reports_to"))
