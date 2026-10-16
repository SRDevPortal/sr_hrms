"""Retain historical business/calculation regressions with isolated company fixtures.

Production deployment guards are exercised without this base in test_single_company
and in authenticated HTTP/browser smoke tests. No site config file is changed.
"""
import frappe
from frappe.tests.utils import FrappeTestCase as FrameworkTestCase
from unittest.mock import patch


def isolate_legacy_defaults():
    # The old fixtures intentionally omit a derived Company field. Buopso's
    # deployment defaults must not leak into those historical fixture companies.
    # These patches live only in the CLI test process and leave single-company
    # tests on the real default/validation path whenever hro_company is set.
    import frappe.model.create_new as factory
    for name in ('get_user_default_value', 'get_static_default_value'):
        original = getattr(factory, name)
        def scoped_default(df, *args, _original=original, **kwargs):
            value = _original(df, *args, **kwargs)
            if df.fieldtype == 'Link' and df.options == 'Company':
                # A fixture deployment's metadata defaults must follow its
                # process-local company, not the real site's BUOPSO default.
                return frappe.conf.get('hro_company')
            return value
        patch.object(factory, name, scoped_default).start()
    frappe.local.new_doc_templates = {}


class FrappeTestCase(FrameworkTestCase):
    def _callSetUp(self):
        frappe.conf.hro_company = None
        super()._callSetUp()
