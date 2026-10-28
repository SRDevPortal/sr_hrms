import unittest
from unittest.mock import patch, MagicMock
from sr_hrms.setup import absence_defaults as setup

class AbsenceDefaultsTests(unittest.TestCase):
    def run_setup(self, categories, existing_types, company='Test Company'):
        settings=MagicMock();settings.categories=categories
        doc=MagicMock()
        with patch('sr_hrms.single_company.resolve_company',return_value=company), patch.object(setup.frappe.db,'exists',side_effect=lambda dt,*args: True if dt=='DocType' else existing_types), patch.object(setup.frappe,'get_single',return_value=settings), patch.object(setup.frappe,'get_doc',return_value=doc) as get_doc:
            setup.install()
        return settings,doc,get_doc

    def test_empty_setup_has_categories_and_types_without_allocations(self):
        settings,doc,get_doc=self.run_setup([],False)
        self.assertEqual(settings.append.call_count,3)
        self.assertEqual(doc.insert.call_count,4)
        values=[c.args[0] for c in get_doc.call_args_list if isinstance(c.args[0],dict)]
        self.assertTrue(all(v['doctype']=='Leave Type' for v in values))
        self.assertEqual(sum(v['is_leave_without_pay'] for v in values),1)

    def test_existing_disabled_configuration_is_preserved(self):
        settings,doc,_=self.run_setup([{'enabled':0}],True)
        settings.save.assert_not_called();doc.insert.assert_not_called()

    def test_empty_categories_do_not_replace_existing_types(self):
        settings,doc,_=self.run_setup([],True)
        self.assertEqual(settings.append.call_count,3);doc.insert.assert_not_called()

    def test_no_company_does_not_create_global_defaults(self):
        settings,doc,get_doc=self.run_setup([],False,None)
        get_doc.assert_not_called();settings.save.assert_not_called()
