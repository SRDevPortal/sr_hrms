import frappe
from frappe.utils import add_days, add_months, getdate, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave import test_comp_off_balance as fixtures
from sr_hrms.services.payroll import expire_comp_off_entries


class TestExpiryAudit(FrappeTestCase):
    def test_six_month_credit_expiry_audit_and_replay(self):
        fixture = fixtures.TestCompOffBalance(methodName='runTest')
        fixture.setUp()
        expiry = add_days(today(), -1)
        credit = fixture.credit(add_months(expiry, -6), expiry)
        expire_comp_off_entries(today())
        expire_comp_off_entries(today())
        entries = frappe.get_all('Comp Off Ledger Entry',
            filters={'against_entry': credit.name, 'transaction_type': 'Expired'},
            fields=['remarks', 'comp_off_days'])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].comp_off_days, 1)
        self.assertIn(str(getdate(expiry)), entries[0].remarks)
        self.assertNotIn('after 3 months', entries[0].remarks)
