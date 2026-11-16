"""Rollback-only regressions for company save after an incomplete restore."""
from unittest.mock import patch

import frappe

from sr_hrms.setup.standard_master_prerequisites import ensure_standard_masters
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company


class TestStandardMasterPrerequisites(FrappeTestCase):
    def test_missing_transit_is_created_once(self):
        frappe.db.delete('Warehouse Type', {'name': 'Transit'})
        ensure_standard_masters()
        first = frappe.get_doc('Warehouse Type', 'Transit').as_dict()
        ensure_standard_masters()
        self.assertEqual(first, frappe.get_doc('Warehouse Type', 'Transit').as_dict())
        self.assertEqual(frappe.db.count('Warehouse Type', {'name': 'Transit'}), 1)

    def test_existing_description_is_preserved(self):
        ensure_standard_masters()
        frappe.db.set_value('Warehouse Type', 'Transit', 'description', 'Site-owned description')
        ensure_standard_masters()
        self.assertEqual(frappe.db.get_value('Warehouse Type', 'Transit', 'description'), 'Site-owned description')

    def test_company_display_save_restores_master_and_initializes_warehouses(self):
        company = create_company('Missing Transit')
        identity = company.name
        # Simulate an incomplete restored database only within this rolled-back test.
        frappe.db.delete('Warehouse Type', {'name': 'Transit'})
        with patch.dict(frappe.conf, {'hro_company': identity}):
            company.company_name = 'Updated company display name'
            company.save()
            self.assertEqual(company.name, identity)
            self.assertEqual(frappe.db.get_value('Company', identity, 'company_name'), company.company_name)
            self.assertTrue(frappe.db.exists('Warehouse Type', 'Transit'))
            self.assertTrue(frappe.db.exists('Warehouse', {'company': identity, 'warehouse_type': 'Transit'}))
            count = frappe.db.count('Warehouse', {'company': identity})
            company.reload().save()
            self.assertEqual(frappe.db.count('Warehouse', {'company': identity}), count)

    def test_company_validation_remains_enabled(self):
        company = create_company('Validation')
        company.pan = 'INVALID'
        with self.assertRaises(frappe.ValidationError):
            company.save()
