import unittest
from unittest.mock import MagicMock, patch

import frappe
from sr_hrms.patches.v1_0 import consolidate_employee_children as migration
from sr_hrms.setup.deployment_migration import acquire_migration_lock


class ChildRecoveryTests(unittest.TestCase):
    def run_recovery(self, registered):
        old, new = 'Employee Emergency Contact HRO', 'SR Employee Emergency Contact'
        rows = [frappe._dict(name=name, parent='employee', parenttype='Employee HRO',
                parentfield='emergency_contacts', idx=index, contact_name=name)
                for index, name in enumerate(('one', 'two'), 1)]
        stored = {'one': rows[0].copy()}
        db = MagicMock()
        db.exists.side_effect = lambda dt, name: (registered if name == old else True)
        db.table_exists.return_value = True
        db.get_table_columns.return_value = list(rows[0])
        db.get_value.side_effect = lambda dt, name, *a, **kw: stored.get(name)
        db.count.side_effect = lambda dt: len(stored)
        qb = MagicMock()
        qb.from_.return_value.select.return_value.run.return_value = rows
        def document(values):
            doc = MagicMock()
            doc.db_insert.side_effect = lambda: stored.update({values['name']: values})
            return doc
        with patch.object(migration, 'CHILDREN', ('Employee Emergency Contact',)), \
             patch.object(frappe, 'db', db, create=True), \
             patch.object(frappe, 'qb', qb, create=True), \
             patch.object(frappe, 'get_meta', return_value=frappe._dict(istable=1, fields=[])) as meta, \
             patch.object(frappe, 'get_doc', side_effect=document) as docs, \
             patch.object(frappe, 'reload_doc') as reload, \
             patch.object(frappe, 'delete_doc'), patch.object(frappe, 'clear_cache'), \
             patch('sr_hrms.patches.v1_0.migrate_native_employment_masters._retarget'):
            migration.execute()
            migration.execute()
        self.assertEqual(set(stored), {'one', 'two'})
        self.assertEqual(docs.call_count, 1)
        reload.assert_not_called()
        if not registered:
            self.assertTrue(all(call.args[0] != old for call in meta.call_args_list))

    def test_partial_copy_resumes_without_reloading_target_or_duplicates(self):
        self.run_recovery(True)

    def test_missing_source_metadata_recovers_retained_rows(self):
        self.run_recovery(False)

    def test_conflicting_existing_child_is_not_overwritten(self):
        with patch.object(frappe, 'throw', side_effect=ValueError):
            with self.assertRaises(ValueError):
                migration.assert_same_child({'name':'one','parent':'a'}, {'parent':'b'}, {'parent'}, 'Child')


class MigrationLockTests(unittest.TestCase):
    def test_concurrent_migration_stops(self):
        db = MagicMock(); db.sql.return_value = ((0,),)
        with patch.object(frappe, 'db', db, create=True), \
             patch.object(frappe, 'conf', frappe._dict(db_name='test'), create=True), \
             patch.object(frappe, 'throw', side_effect=ValueError):
            with self.assertRaises(ValueError):
                acquire_migration_lock()

    def test_acquired_lock_allows_migration(self):
        db = MagicMock(); db.sql.return_value = ((1,),)
        with patch.object(frappe, 'db', db, create=True), \
             patch.object(frappe, 'conf', frappe._dict(db_name='test'), create=True):
            acquire_migration_lock()
        self.assertIn('GET_LOCK', db.sql.call_args.args[0])


class CompanyPermissionMigrationTests(unittest.TestCase):
    def test_only_legacy_company_sql_identifier_changes(self):
        from sr_hrms.setup.deployment_migration import native_company_permission_script
        script = 'conditions = "`tabCompany HRO`.`name` = \"Company A\""'
        updated = native_company_permission_script(script)
        self.assertEqual(updated, script.replace('`tabCompany HRO`', '`tabCompany`'))
        self.assertEqual(native_company_permission_script(updated), updated)

    def test_unrelated_permissions_are_unchanged(self):
        from sr_hrms.setup.deployment_migration import native_company_permission_script
        script = 'conditions = "1=0" # Company HRO historical explanation'
        self.assertEqual(native_company_permission_script(script), script)
