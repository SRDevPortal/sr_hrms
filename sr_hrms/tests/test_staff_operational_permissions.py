"""Permission migration regression: parity without framework escalation."""
import unittest
from unittest.mock import patch
import frappe
from sr_hrms.setup import staff_operational_permissions as policy
from sr_hrms.setup import staff_user_permissions

class StaffPermissionTests(unittest.TestCase):
    def test_install_reads_custom_grants_when_framework_meta_suppresses_them(self):
        original = frappe.flags.in_install
        try:
            frappe.db.set_value('Custom DocPerm', {'parent':'Designation', 'role':'HR HRO', 'permlevel':0}, 'delete', 0)
            frappe.flags.in_install = True
            frappe.clear_cache(doctype='Designation')
            with patch.object(policy, 'managed_types', return_value=['Designation']):
                policy.install()
                count = frappe.db.count('Custom DocPerm', {'parent':'Designation'})
                policy.install()
            self.assertEqual(frappe.db.count('Custom DocPerm', {'parent':'Designation'}), count)
            self.assertEqual(frappe.db.get_value('Custom DocPerm',
                {'parent':'Designation','role':'HR HRO','permlevel':0}, 'delete'), 1)
        finally:
            frappe.flags.in_install = original
            frappe.clear_cache()

    def test_operational_parity_and_evidence(self):
        policy.install()
        before = frappe.db.count('Custom DocPerm')
        policy.install()
        self.assertEqual(before, frappe.db.count('Custom DocPerm'))
        for dt in policy.managed_types():
            meta = frappe.get_meta(dt)
            if meta.istable or dt in policy.ADMINISTRATION:
                continue
            rows = {p.role:p for p in meta.permissions if p.role in ('Admin HRO','HR HRO') and not p.permlevel}
            if 'Admin HRO' not in rows:
                continue
            with self.subTest(doctype=dt):
                self.assertIn('HR HRO', rows)
                for action in policy.ACTIONS:
                    self.assertEqual(rows['Admin HRO'].get(action), rows['HR HRO'].get(action), action)
                for expected in policy.admin_field_permissions(meta):
                    hr = [p for p in meta.permissions if p.role == 'HR HRO' and p.permlevel == expected['permlevel']]
                    self.assertTrue(hr)
                    for action in policy.ACTIONS:
                        self.assertEqual(int(any(p.get(action) for p in hr)), expected[action], action)
                if dt in policy.EVIDENCE:
                    for role in rows:
                        self.assertFalse(rows[role].write or rows[role].delete or rows[role].create)
        for dt in ('Page', 'Workspace'):
            for name in frappe.get_all(dt, filters={'module': 'SR HRMS'}, pluck='name'):
                roles = {p.role for p in frappe.get_doc(dt, name).roles}
                if name == 'manage-users-hro':
                    self.assertNotIn('HR HRO', roles)
                elif 'Admin HRO' in roles:
                    self.assertIn('HR HRO', roles, name)
        for row in frappe.get_meta('Company').permissions:
            if row.role == 'HR HRO':
                self.assertFalse(any(row.get(action) for action in ('write', 'create', 'delete', 'import', 'share')))

    def test_user_administration_is_not_granted_to_hr(self):
        staff_user_permissions.install()
        rows = {p.role:p for p in frappe.get_meta('User').permissions if not p.permlevel}
        self.assertFalse(rows['HR HRO'].write or rows['HR HRO'].create or rows['HR HRO'].delete)
        self.assertFalse(rows['Admin HRO'].write or rows['Admin HRO'].create)
        self.assertTrue(rows['HR HRO'].select)
        for dt in ('Role','DocType','Custom DocPerm','System Settings'):
            self.assertFalse(any(p.role == 'HR HRO' and (p.write or p.create or p.delete)
                                 for p in frappe.get_meta(dt).permissions), dt)
