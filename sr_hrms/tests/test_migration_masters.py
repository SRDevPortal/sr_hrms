import os
import threading
import time
import unittest
import uuid
from unittest.mock import MagicMock

from sr_hrms.setup.migration_masters import seed_genders


class MasterRetryTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = None

    def seed(self, labels):
        seed_genders(labels, lambda: self.connection, sleep=lambda _: None)

    def test_blank_labels_do_not_connect(self):
        connect = MagicMock()
        seed_genders([None, ""], connect)
        connect.assert_not_called()

    def test_only_distinct_used_labels_inserted(self):
        self.seed(["Female", "Female", "", None])
        inserts = [c for c in self.cursor.execute.call_args_list if c.args[0].startswith("INSERT")]
        self.assertEqual([c.args[1] for c in inserts], [("Female", "Female")])
        self.connection.close.assert_called_once()

    def test_existing_label_is_not_written(self):
        self.cursor.fetchone.return_value = ("Female",)
        self.seed(["Female"])
        self.assertFalse(any(c.args[0].startswith("INSERT") for c in self.cursor.execute.call_args_list))

    def test_timeout_deadlock_and_duplicate_restart_snapshot(self):
        for code in (1205, 1213, 1062):
            with self.subTest(code=code):
                self.setUp()
                failed = False
                def execute(sql, values):
                    nonlocal failed
                    if sql.startswith("INSERT") and not failed:
                        failed = True
                        raise Exception(code, "contention")
                self.cursor.execute.side_effect = execute
                self.seed(["Female"])
                self.connection.rollback.assert_called_once()
                self.connection.commit.assert_called_once()

    def test_persistent_lock_is_bounded_and_connection_closed(self):
        def execute(sql, values):
            if sql.startswith("INSERT"):
                raise Exception(1205, "blocked")
        self.cursor.execute.side_effect = execute
        with self.assertRaisesRegex(RuntimeError, "drain existing"):
            self.seed(["Female"])
        self.assertEqual(self.connection.rollback.call_count, 3)
        self.connection.commit.assert_not_called()
        self.connection.close.assert_called_once()

    def test_other_database_errors_are_not_hidden_or_retried(self):
        self.cursor.execute.side_effect = Exception(1146, "missing table")
        with self.assertRaisesRegex(Exception, "1146"):
            self.seed(["Female"])
        self.connection.close.assert_called_once()

    def test_persistent_duplicate_reports_identity_conflict(self):
        def execute(sql, values):
            if sql.startswith("INSERT"):
                raise Exception(1062, "duplicate gender under a different name")
        self.cursor.execute.side_effect = execute
        with self.assertRaisesRegex(RuntimeError, "Gender identity conflict"):
            self.seed(["Female"])
        self.connection.commit.assert_not_called()


@unittest.skipUnless(os.environ.get("HRMS_LOCK_TEST_SITE"), "Requires an explicitly selected isolated MariaDB test site")
class RealMasterContentionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import frappe
        cls.frappe = frappe
        frappe.init(site=os.environ["HRMS_LOCK_TEST_SITE"], sites_path=".")
        frappe.connect()
        if not frappe.conf.allow_tests:
            frappe.destroy()
            raise RuntimeError("Contention tests require an isolated site with allow_tests enabled")

    @classmethod
    def tearDownClass(cls):
        cls.frappe.destroy()

    def setUp(self):
        self.label = "lock-test-" + uuid.uuid4().hex[:12]
        self.blocker = self.frappe.db.get_connection()

    def tearDown(self):
        self.blocker.rollback()
        self.blocker.close()
        self.frappe.db.rollback()
        self.frappe.db.sql("DELETE FROM `tabGender` WHERE name IN (%s, %s)", (self.label, self.label + "-outer"))
        self.frappe.db.commit()

    def block(self):
        with self.blocker.cursor() as cursor:
            cursor.execute("INSERT INTO `tabGender` (name, gender) VALUES (%s, %s)", (self.label, self.label))

    def test_concurrent_creator_commits_after_first_timeout(self):
        self.block()
        thread = threading.Thread(target=lambda: (time.sleep(1.3), self.blocker.commit()))
        thread.start()
        try:
            seed_genders([self.label], self.frappe.db.get_connection, lock_seconds=1)
        finally:
            thread.join()
        self.assertEqual(self.frappe.db.count("Gender", {"name": self.label}), 1)

    def test_blocker_rolls_back_then_master_is_created(self):
        self.block()
        thread = threading.Thread(target=lambda: (time.sleep(1.3), self.blocker.rollback()))
        thread.start()
        try:
            seed_genders([self.label], self.frappe.db.get_connection, lock_seconds=1)
        finally:
            thread.join()
        self.assertTrue(self.frappe.db.exists("Gender", self.label))

    def test_persistent_blocker_does_not_commit_or_rollback_outer_writes(self):
        self.frappe.db.sql("INSERT INTO `tabGender` (name, gender) VALUES (%s, %s)", (self.label + "-outer", self.label + "-outer"))
        self.block()
        with self.assertRaisesRegex(RuntimeError, "drain existing"):
            seed_genders([self.label], self.frappe.db.get_connection, attempts=2, lock_seconds=1)
        self.assertTrue(self.frappe.db.exists("Gender", self.label + "-outer"))
        self.frappe.db.rollback()
        self.assertFalse(self.frappe.db.exists("Gender", self.label + "-outer"))

    def test_repeat_preserves_existing_master(self):
        seed_genders([self.label], self.frappe.db.get_connection)
        seed_genders([self.label], self.frappe.db.get_connection)
        self.assertEqual(self.frappe.db.count("Gender", {"name": self.label}), 1)
