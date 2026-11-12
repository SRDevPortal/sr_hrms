"""Restoration must follow its consumption even when timestamps sort equally."""
from unittest import TestCase
from unittest.mock import patch
import frappe
from sr_hrms.services import payroll


class CompOffLedgerOrderTests(TestCase):
    def rows(self):
        def row(name, kind, day, against=None, expiry=None):
            return frappe._dict(name=name, transaction_type=kind, work_date=day,
                comp_off_days=1, against_entry=against, expiry_date=expiry,
                reference_doctype='Leave Application', reference_name='TEST-LEAVE')
        earned=row('earned','Earned','2026-10-01',expiry='2027-01-01')
        used=row('used','Used','2026-11-13',against='earned')
        restored=row('restored','Manual Adjustment','2026-11-13',against='used')
        return earned,used,restored,row('next-use','Used','2026-11-14',against='earned')

    def summary(self, rows):
        with patch.object(payroll.frappe.db,'get_values',return_value=rows), \
                patch.object(payroll.employee_gateway,'get_all',return_value=[]):
            return payroll.get_comp_off_summary('TEST-EMPLOYEE','TEST-COMPANY','2026-11-12')

    def test_restore_preceding_used_in_query_order_restores_balance(self):
        earned,used,restored,_=self.rows()
        result=self.summary([earned,restored,used])
        self.assertEqual(result.balance,1)
        self.assertEqual(result.reserved,0)
        self.assertEqual(result.used,0)

    def test_restored_credit_can_fund_later_reservation_once(self):
        earned,used,restored,next_use=self.rows()
        result=self.summary([earned,restored,used,next_use])
        self.assertEqual(result.balance,0)
        self.assertEqual(result.reserved,1)
        self.assertEqual(result.used,0)
