"""Install discovery regression tests; no business records are modified."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from sr_hrms.setup import install_schema as subject


class TestInstallSchema(unittest.TestCase):
    def test_release_inventory_has_required_schemas(self):
        _, modules, inventory = subject.schema_inventory()
        self.assertIn("SR HRMS", modules)
        self.assertIn("Attendance Policy", inventory)
        self.assertGreater(len(inventory), 50)

    def test_missing_manifest_fails_before_sync(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(frappe, "get_app_path", return_value=folder):
            with self.assertRaisesRegex(frappe.ValidationError, "missing .*modules.txt"):
                subject.schema_inventory()

    def test_incomplete_package_fails(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(frappe, "get_app_path", return_value=folder):
            Path(folder, "modules.txt").write_text("SR HRMS\n")
            with self.assertRaisesRegex(frappe.ValidationError, "missing module package"):
                subject.schema_inventory()

    def test_missing_required_schema_fails(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(frappe, "get_app_path", return_value=folder):
            Path(folder, "modules.txt").write_text("SR HRMS\n")
            Path(folder, "sr_hrms").mkdir()
            Path(folder, "sr_hrms", "__init__.py").touch()
            with self.assertRaisesRegex(frappe.ValidationError, "missing schemas"):
                subject.schema_inventory()

    def test_stale_map_is_repaired_without_losing_other_apps(self):
        with patch.object(frappe.local, "app_modules", {"erpnext": ["accounts"]}), \
             patch.object(frappe.local, "module_app", {"accounts": "erpnext"}), \
             patch.object(frappe.cache, "delete_value") as delete:
            subject.prepare_schema_sync()
            self.assertEqual(frappe.local.app_modules["sr_hrms"], ["sr_hrms"])
            self.assertEqual(frappe.local.app_modules["erpnext"], ["accounts"])
            self.assertEqual(frappe.local.module_app["accounts"], "erpnext")
            subject.prepare_schema_sync()
            self.assertEqual(frappe.local.app_modules["sr_hrms"], ["sr_hrms"])
            self.assertEqual(delete.call_count, 4)

    def test_empty_map_is_repaired(self):
        with patch.object(frappe.local, "app_modules", None), patch.object(frappe.local, "module_app", None):
            subject.prepare_schema_sync()
            self.assertEqual(frappe.local.app_modules["sr_hrms"], ["sr_hrms"])

    def test_real_frappe_sync_discovers_files_after_stale_map_repair(self):
        from frappe.model import sync
        with patch.object(frappe.local, "app_modules", {"erpnext": ["accounts"]}), \
             patch.object(frappe.local, "module_app", {"accounts": "erpnext"}), \
             patch.object(sync, "import_file_by_path") as importer, \
             patch.object(sync, "update_progress_bar"), patch.object(frappe.db, "commit"):
            sync.sync_for("sr_hrms")
            importer.assert_not_called()
            subject.prepare_schema_sync()
            sync.sync_for("sr_hrms")
            paths = [str(call.args[0]) for call in importer.call_args_list]
            self.assertTrue(any(path.endswith('/attendance_policy/attendance_policy.json') for path in paths))
            self.assertGreaterEqual(len(paths), 61)

    def test_before_install_prepares_discovery_before_creating_roles(self):
        from sr_hrms import install
        order = []
        with patch.object(subject, 'prepare_schema_sync', side_effect=lambda: order.append('prepare')), \
             patch.object(install, 'create_roles', side_effect=lambda: order.append('roles')):
            install.before_install()
        self.assertEqual(order, ['prepare', 'roles'])

    def test_foreign_module_owner_is_rejected(self):
        with patch.object(frappe.local, "module_app", {"sr_hrms": "other_app"}):
            with self.assertRaisesRegex(frappe.ValidationError, "module collision"):
                subject.prepare_schema_sync()

    def test_wrong_import_path_is_rejected(self):
        inventory = subject.schema_inventory()
        with patch.object(subject, 'schema_inventory', return_value=inventory), \
             patch.object(frappe.local, "module_app", {}), \
             patch.object(frappe, "get_module", return_value=SimpleNamespace(__file__="/wrong/sr_hrms/__init__.py")):
            with self.assertRaisesRegex(frappe.ValidationError, "different release"):
                subject.prepare_schema_sync()

    def test_missing_doctype_produces_actionable_error(self):
        inventory = {"Attendance Policy": {}}
        with patch.object(subject, "schema_inventory", return_value=(Path('/release'), [], inventory)), \
             patch.object(frappe.db, "exists", return_value=False):
            with self.assertRaisesRegex(frappe.ValidationError, "Missing DocTypes: Attendance Policy"):
                subject.verify_schema_sync()

    def test_missing_table_is_rejected(self):
        with patch.object(subject, "schema_inventory", return_value=(Path('/release'), [], {"Attendance Policy": {}})), \
             patch.object(frappe.db, "exists", return_value=True), \
             patch.object(frappe.db, "table_exists", return_value=False):
            with self.assertRaisesRegex(frappe.ValidationError, "Missing tables"):
                subject.verify_schema_sync()

    def test_singleton_needs_no_table(self):
        with patch.object(subject, "schema_inventory", return_value=(Path('/release'), [], {"Settings": {"issingle": 1}})), \
             patch.object(frappe.db, "exists", return_value=True), \
             patch.object(frappe.db, "table_exists") as table:
            self.assertEqual(subject.verify_schema_sync()["verified_schemas"], 1)
            table.assert_not_called()

    def test_after_install_stops_before_native_customization(self):
        from sr_hrms.install import after_install
        with patch.object(subject, "verify_schema_sync", side_effect=frappe.ValidationError("missing schema")), \
             patch('sr_hrms.setup.native_master_schema.install') as native:
            with self.assertRaises(frappe.ValidationError):
                after_install()
            native.assert_not_called()

    def test_after_migrate_stops_before_native_customization(self):
        from sr_hrms.install import after_migrate
        with patch.object(subject, "verify_schema_sync", side_effect=frappe.ValidationError("missing schema")), \
             patch('sr_hrms.setup.native_master_schema.install') as native:
            with self.assertRaises(frappe.ValidationError):
                after_migrate()
            native.assert_not_called()
