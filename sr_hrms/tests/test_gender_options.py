import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import gender_options as options
from sr_hrms.services import joining


class GenderOptionsTests(unittest.TestCase):
    def test_installer_seeds_missing_existing_contract_choice_once(self):
        existing = {'Female', 'Male', 'Prefer not to say'}
        def create(values):
            return frappe._dict(insert=lambda **kwargs: existing.add(values['gender']))
        with patch.object(frappe.db, 'exists', side_effect=lambda dt, name: name in existing), \
                patch.object(frappe, 'get_doc', side_effect=create) as insert, \
                patch.object(options, 'master_choices', side_effect=lambda: sorted(existing)):
            self.assertIn('Non-binary', options.ensure_master_choices())
            options.ensure_master_choices()
            self.assertEqual(insert.call_count, 1)

    def test_dropdown_intersects_installed_employee_select(self):
        field = frappe._dict(fieldtype='Select', options='\nFemale\nMale')
        meta = frappe._dict(get_field=lambda name: field)
        with patch.object(options, 'master_choices', return_value=['Female', 'Male', 'Transgender']), \
                patch.object(frappe, 'get_meta', return_value=meta):
            self.assertEqual(options.joining_choices(), ['Female', 'Male'])

    def test_aligned_select_preserves_transgender(self):
        field = frappe._dict(fieldtype='Select', options='\nFemale\nMale\nTransgender')
        with patch.object(options, 'master_choices', return_value=['Female', 'Male', 'Transgender']), \
                patch.object(frappe, 'get_meta', return_value=frappe._dict(get_field=lambda name: field)):
            self.assertIn('Transgender', options.joining_choices())
            self.assertEqual(joining.clean_details({'gender': 'Transgender'})['gender'], 'Transgender')

    def test_candidate_rejects_unsupported_value_before_conversion(self):
        with patch.object(options, 'joining_choices', return_value=['Female', 'Male']):
            with self.assertRaisesRegex(frappe.ValidationError, 'supported gender'):
                joining.clean_details({'gender': 'unsupported'})

    def test_link_field_uses_gender_master(self):
        field = frappe._dict(fieldtype='Link', options='Gender')
        with patch.object(options, 'master_choices', return_value=['Female', 'Transgender']), \
                patch.object(frappe, 'get_meta', return_value=frappe._dict(get_field=lambda name: field)):
            self.assertEqual(options.joining_choices(), ['Female', 'Transgender'])
