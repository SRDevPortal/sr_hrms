"""Dependency-isolated validation tests; database integration remains separate."""
import ast
import importlib.util
import json
from pathlib import Path
import re
import runpy
import sys
import types
import unittest
from datetime import date
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class Values(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


def fail(message, *args):
    raise ValueError(message)


class JoiningSalaryUnitTests(unittest.TestCase):
    def setUp(self):
        fake = types.ModuleType('frappe')
        fake.throw = fail
        fake._dict = Values
        fake.whitelist = lambda **kwargs: lambda function: function
        fake.db = Values(get_value=lambda *args: 'Manual')
        utils = types.ModuleType('frappe.utils')
        utils.flt = lambda value, precision=None: round(float(value or 0), precision) if precision is not None else float(value or 0)
        self.modules = patch.dict(sys.modules, {'frappe': fake, 'frappe.utils': utils})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.frappe = fake

    def load(self, path):
        spec = importlib.util.spec_from_file_location('qa_module', ROOT / path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_unsaved_monthly_gross_supplies_annual_rule_basis(self):
        normalize = self.load('services/salary_inputs.py').normalize_monthly_salary
        for stale in (None, 0, 240000):
            values = Values(salary_basis='Monthly Gross', monthly_gross=31000, annual_ctc=stale)
            normalize(values)
            self.assertEqual(values.annual_ctc, 372000)
            self.assertEqual(values.base_salary, 31000)
            basic, hra = values.annual_ctc / 24, values.annual_ctc / 48
            self.assertEqual((basic, hra, values.monthly_gross-basic-hra), (15500, 7750, 7750))

    def test_annual_ctc_and_legacy_base_inputs(self):
        normalize = self.load('services/salary_inputs.py').normalize_monthly_salary
        values = Values(salary_basis='Annual CTC', annual_ctc=372000, monthly_gross=28000)
        before = dict(values)
        normalize(values)
        self.assertEqual(values, before)
        values = Values(base_salary=31000)
        normalize(values)
        self.assertEqual((values.monthly_gross, values.annual_ctc), (31000, 372000))

    def cleaner(self):
        schema = runpy.run_path(str(ROOT / 'services/joining_schema.py'))
        tree = ast.parse((ROOT / 'services/joining.py').read_text(encoding='utf-8'))
        funcs = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ('parse', 'clean_details')]
        tables_tree = ast.parse((ROOT / 'services/joining_employee.py').read_text(encoding='utf-8'))
        tables = next(ast.literal_eval(node.value) for node in tables_tree.body if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'TABLES' for t in node.targets))
        mapping = types.ModuleType('sr_hrms.services.joining_employee')
        mapping.TABLES = tables
        gender = types.ModuleType('sr_hrms.services.gender_options')
        gender.joining_choices = lambda: ['Male', 'Female']
        modules = patch.dict(sys.modules, {'sr_hrms.services.joining_employee': mapping, 'sr_hrms.services.gender_options': gender})
        modules.start(); self.addCleanup(modules.stop)
        scope = dict(frappe=self.frappe, json=json, re=re, FIELDS=schema['FIELDS'], getdate=lambda v: date.fromisoformat(str(v)), today=lambda: '2026-12-07')
        exec(compile(ast.Module(body=funcs, type_ignores=[]), 'joining_validation', 'exec'), scope)
        return scope['clean_details'], schema

    def test_partial_history_can_save_but_cannot_submit(self):
        clean, _ = self.cleaner()
        for data in ({'education_rows':[{'qualification':'Degree'}]}, {'experience_rows':[{'employer':'Company','from_date':'2020-01-01'}]}):
            self.assertEqual(clean(data, draft=True), data)
            with self.assertRaisesRegex(ValueError, 'Complete required'):
                clean(data)

    def test_draft_still_rejects_unknown_fields_and_bad_phone(self):
        clean, _ = self.cleaner()
        for data in ({'is_admin':1}, {'alternate_mobile_no':'bad'}, {'education_rows':[{'is_admin':1}]}):
            with self.assertRaises(ValueError): clean(data, draft=True)
        self.assertEqual(clean({'alternate_mobile_no':'+91 9999999999'})['alternate_mobile_no'], '+91 9999999999')

    def test_pan_aadhaar_mandatory_and_normalized(self):
        clean, schema = self.cleaner()
        self.assertTrue({'pan_number','aadhaar_number'} <= set(schema['REQUIRED']))
        self.assertEqual(clean({'pan_number':'abcde1234f','aadhaar_number':'2345 6789 0123'}), {'pan_number':'ABCDE1234F','aadhaar_number':'234567890123'})
        for data in ({'pan_number':'bad'}, {'aadhaar_number':'123'}):
            with self.assertRaises(ValueError): clean(data)

    def test_manual_codes_pending_activation_and_immutability(self):
        codes = self.load('services/employee_codes.py')
        self.assertEqual(codes.code_for_new_profile('C'), '')
        codes.validate_business_code('', True)
        codes.validate_business_code('BH-001', False)
        for args in (('',False), ('bad code',True), ('BH-002',True,'BH-001')):
            with self.assertRaises(ValueError): codes.validate_business_code(*args)

    def test_automatic_code_is_explicit_company_choice(self):
        codes = self.load('services/employee_codes.py')
        self.frappe.db.get_value = lambda *args: 'Automatic'
        naming = types.ModuleType('frappe.model.naming')
        naming.make_autoname = lambda pattern: pattern.replace('.#####','00001')
        with patch.dict(sys.modules, {'frappe.model.naming':naming}):
            self.assertEqual(codes.code_for_new_profile('C'), 'SYNC-EMP-00001')
        self.frappe.db.get_value = lambda *args: 'Unknown'
        with self.assertRaises(ValueError): codes.code_for_new_profile('C')

    def test_pf_limit_is_a_per_share_monthly_cap(self):
        cap = self.load('services/company_pf.py').contribution_cap
        rule = Values(pf_configurable_policy=1, pf_cap_mode='Maximum monthly contribution', maximum_amount=3000)
        self.assertEqual(cap(rule), 3000)
        for wages, expected in ((23250,2790),(30000,3000)):
            self.assertEqual(min(wages * .12, cap(rule)), expected)
        rule.pf_cap_mode='No maximum'
        self.assertIsNone(cap(rule))
        rule.pf_cap_mode='Maximum monthly contribution'
        for invalid in (0,-1,float('inf')):
            rule.maximum_amount=invalid
            with self.assertRaises(ValueError): cap(rule)

    def test_esic_employer_recovery_is_separate_explicit_rule_option(self):
        recovery = self.load('services/employer_cost_recovery.py')
        rule=Values(name='Employer ESI',company='C',template_code='ESI_EMPLOYER',
            category='Employer Contribution',affects_gross=0,affects_net_pay=0,
            affects_ctc=1,affects_taxable_income=0,salary_recovery_component='Allocation')
        self.assertIsNone(recovery.line(rule,650,{}))
        rule.recover_from_salary=1
        self.frappe.db.get_value=lambda *args,**kwargs: Values(company='C',type='Deduction',disabled=0,is_pf=0,is_tds=0)
        result=recovery.line(rule,650,{})
        self.assertEqual((result['amount'],result['affects_net_pay'],result['affects_ctc']),(650,1,0))
        rule.affects_net_pay=1
        with self.assertRaises(ValueError): recovery.line(rule,650,{})

    def esi_rule(self):
        return Values(name='Employer ESI', company='C', template_code='ESI_EMPLOYER',
            category='Employer Contribution', affects_gross=0, affects_net_pay=0,
            affects_ctc=1, affects_taxable_income=0, salary_recovery_component='Rule allocation')

    def test_esic_assignment_modes_override_rule_without_double_recovery(self):
        recovery = self.load('services/employer_cost_recovery.py')
        rule = self.esi_rule()
        self.frappe.db.get_value=lambda *args,**kwargs: Values(company='C',type='Deduction',disabled=0,is_pf=0,is_tds=0)
        assignment = Values(name='A', esi_cost_mode='Both shares from salary', esi_cost_component='ESIC allocation')
        for existing in (0, 1):
            rule.recover_from_salary=existing
            result=recovery.line(rule, 650, assignment)
            self.assertEqual((result['amount'],result['salary_component']), (650,'ESIC allocation'))
            self.assertEqual(rule.salary_recovery_component, 'Rule allocation')
            assignment.esi_cost_mode='Employer share paid extra'
            self.assertIsNone(recovery.line(rule,650,assignment))
            assignment.esi_cost_mode='Both shares from salary'
        self.assertIsNone(recovery.line(rule,0,assignment))

    def test_esic_unsaved_preview_never_creates_component(self):
        recovery = self.load('services/employer_cost_recovery.py')
        self.frappe.db.get_value=lambda *args,**kwargs: fail('Preview must not query a fake component')
        result=recovery.line(self.esi_rule(),650,Values(esi_cost_mode='Both shares from salary'))
        self.assertEqual(result['salary_component'],'Employer ESIC cost recovery')
        self.assertEqual(result['amount'],650)

    def test_esic_saved_recovery_requires_valid_company_component(self):
        recovery=self.load('services/employer_cost_recovery.py')
        self.frappe.db.get_value=lambda *args,**kwargs: Values(company='Other',type='Deduction')
        with self.assertRaises(ValueError):
            recovery.line(self.esi_rule(),650,Values(name='A',esi_cost_mode='Both shares from salary',esi_cost_component='Bad'))
        with self.assertRaises(ValueError):
            recovery.line(self.esi_rule(),650,Values(name='A',esi_cost_mode='Both shares from salary'))


if __name__ == '__main__': unittest.main()
