"""Preserve old policy choices before new child schemas are synchronized."""
import unittest
from unittest.mock import patch, MagicMock
import frappe
from sr_hrms.patches.v1_0 import comp_off_credit_mode as migration


class TestCompOffModeMigration(unittest.TestCase):
    def test_upgrade_preserves_choices_without_early_model_reload(self):
        db = MagicMock()
        db.table_exists.return_value = True
        db.has_column.return_value = False
        rows = [frappe._dict(name=str(i), attendance_benefit_workflow=value)
                for i, value in enumerate([*migration.MODES, None])]
        with patch.object(frappe, 'db', db), patch.object(frappe, 'get_all', return_value=rows), \
                patch('frappe.database.schema.add_column') as add, \
                patch.object(frappe, 'reload_doc') as reload:
            migration.execute()
        add.assert_called_once_with('HR Policy Settings', 'comp_off_credit_mode', 'Data')
        reload.assert_not_called()
        self.assertEqual([call.args[3] for call in db.set_value.call_args_list],
                         [*migration.MODES.values(), 'Application + HR Approval'])
        self.assertTrue(all(call.kwargs == {'update_modified': False} for call in db.set_value.call_args_list))

    def test_already_migrated_site_keeps_existing_values(self):
        db = MagicMock()
        db.table_exists.return_value = True
        db.has_column.return_value = True
        with patch.object(frappe, 'db', db), patch.object(frappe, 'get_all') as read:
            migration.execute()
        read.assert_not_called()
        db.set_value.assert_not_called()
