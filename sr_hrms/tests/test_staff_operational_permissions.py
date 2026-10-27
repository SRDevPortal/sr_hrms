"""Permission migration regression: parity without framework escalation."""
import unittest
import frappe
from sr_hrms.setup import staff_operational_permissions as policy
from sr_hrms.setup import staff_user_permissions

class StaffPermissionTests(unittest.TestCase):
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
                if dt in policy.EVIDENCE:
                    for role in rows:
                        self.assertFalse(rows[role].write or rows[role].delete or rows[role].create)

    def test_user_administration_is_not_granted_to_hr(self):
        staff_user_permissions.install()
        rows = {p.role:p for p in frappe.get_meta('User').permissions if not p.permlevel}
        self.assertFalse(rows['HR HRO'].write or rows['HR HRO'].create or rows['HR HRO'].delete)
        self.assertTrue(rows['Admin HRO'].write)
        self.assertTrue(rows['HR HRO'].select)
        for dt in ('Role','DocType','Custom DocPerm','System Settings'):
            self.assertFalse(any(p.role == 'HR HRO' and (p.write or p.create or p.delete)
                                 for p in frappe.get_meta(dt).permissions), dt)
