import unittest
from decimal import Decimal
import frappe
from sr_hrms.services import appointment_salary as salary


class AppointmentSalaryTests(unittest.TestCase):
    def sample(self):
        return dict(currency='INR', rows=[dict(group='Earnings',label='Basic',monthly='25000.25'),
            dict(group='Earnings',label='HRA',monthly='10000'),
            dict(group='Employee deductions',label='Employee PF',monthly='1800'),
            dict(group='Employer contributions',label='Employer PF',monthly='1800')])

    def test_totals_and_annual_values_are_server_computed(self):
        v=self.sample();v['totals']={'ctc': {'monthly':'1'}};v['rows'][0]['annual']='1'
        result=salary.normalize(v,strict=True)
        self.assertEqual(result['totals']['ctc']['monthly'],'36800.25')
        self.assertEqual(result['totals']['net']['monthly'],'33200.25')
        self.assertEqual(result['rows'][0]['annual'],'300003.00')

    def test_invalid_amounts(self):
        for amount in ('NaN','Infinity','-1','1.001','abc','100000001'):
            v=self.sample();v['rows'][0]['monthly']=amount
            with self.subTest(amount=amount),self.assertRaises(frappe.ValidationError):salary.normalize(v)

    def test_duplicates_and_invalid_group(self):
        v=self.sample();v['rows'].append(dict(v['rows'][0]))
        with self.assertRaises(frappe.ValidationError):salary.normalize(v)
        v=self.sample();v['rows'][0]['group']='Other'
        with self.assertRaises(frappe.ValidationError):salary.normalize(v)

    def test_deductions_cannot_exceed_earnings(self):
        v=self.sample();v['rows'][2]['monthly']='99999'
        with self.assertRaises(frappe.ValidationError):salary.normalize(v)

    def test_zero_defaults_allowed_but_submission_requires_earnings(self):
        v=dict(rows=[dict(group='Earnings',label='Basic',monthly=0)])
        self.assertEqual(salary.normalize(v)['totals']['gross']['monthly'],'0.00')
        with self.assertRaises(frappe.ValidationError):salary.validate_letter(v,{})

    def test_ctc_must_match_letter(self):
        salary.validate_letter(self.sample(),dict(monthly_ctc='INR 36,800.25',annual_ctc='441603.00'))
        with self.assertRaises(frappe.ValidationError):salary.validate_letter(self.sample(),dict(monthly_ctc='35000.25'))

    def test_optional_and_explicit_disable(self):
        self.assertIsNone(salary.normalize('null'))
        self.assertIsNone(salary.resolve({'salary_breakup':None},{'salary_breakup':self.sample()}))
        self.assertTrue(salary.resolve({},{'salary_breakup':self.sample()}))

    def test_escaped_markup(self):
        v=self.sample();v['notes']='<script>bad()</script>';v['rows'][0]['label']='<img src=x>'
        rendered=salary.markup(v,'A < B')
        self.assertNotIn('<script>',rendered);self.assertNotIn('<img',rendered)
        self.assertIn('A &lt; B',rendered)

    def test_row_limit_and_currency(self):
        v=self.sample();v['currency']='INVALID'
        with self.assertRaises(frappe.ValidationError):salary.normalize(v)
        v=self.sample();v['rows']*=10
        with self.assertRaises(frappe.ValidationError):salary.normalize(v)
