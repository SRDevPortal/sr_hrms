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
        fake.local = Values(response={})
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
        funcs = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ('parse', 'candidate_field_error', 'clean_details')]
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

    def test_parent_names_and_separate_permanent_pin_validation(self):
        clean, _ = self.cleaner()
        details=dict(father_name='Father',mother_name='Mother',permanent_address='Home',permanent_city='City',permanent_state='State',permanent_pin_code='110001')
        self.assertEqual(clean(details),details)
        with self.assertRaisesRegex(ValueError,'Permanent PIN'):
            clean(dict(details,permanent_pin_code='123'))
        self.assertIn('permanent_pin_code',self.frappe.local.response['joining_field_errors'])

    def test_manual_codes_pending_activation_and_edit_permission(self):
        codes = self.load('services/employee_codes.py')
        self.assertEqual(codes.code_for_new_profile('C'), '')
        codes.validate_business_code('', True)
        codes.validate_business_code('BH-001', False)
        codes.require_code_editor = lambda company: fail('HR or Admin required')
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

    def test_basic_plus_selected_other_allowance_pf_shares_and_ceiling(self):
        pf = self.load('services/pf_cost_sharing.py')
        rules = types.ModuleType('sr_hrms.services.payroll_rules')
        rules.round_amount = lambda value, *args: round(value, 2)
        rules._result = lambda rule, monthly, amount, explanation, *args: Values(
            monthly_amount=monthly, amount=amount, explanation=explanation, snapshot='{}')
        a = Values(company='C', salary_basis='Monthly Gross', pf_cost_mode=pf.BOTH,
            pf_share_method='Percentage', pf_share_base='Basic + Other Allowance',
            pf_share_rate=12, pf_other_allowance_component='Other')
        context = Values(basic=15500, hra=5000, allowance=7750, monthly_gross=40000,
                         salary_proration_factor=1)
        with patch.dict(sys.modules, {'sr_hrms.services.payroll_rules':rules}), patch.object(pf, 'other_allowance_key', return_value='allowance'):
            for mode in (pf.BOTH, pf.EXTRA):
                a.pf_cost_mode = mode
                for code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER'):
                    rule = Values(template_code=code)
                    result = pf.share_result(rule, context, a, {})
                    self.assertEqual((result.amount, result.pf_wages), (2790,23250))
                    a.pf_share_wage_limit=15000
                    context.salary_proration_factor=.5
                    result=pf.share_result(rule,context,a,{})
                    self.assertEqual((result.amount,result.pf_wages),(900,7500))
                    a.pf_share_wage_limit=0
                    context.salary_proration_factor=1
            del context['allowance']
            with self.assertRaisesRegex(ValueError,'before PF'):
                pf.share_result(rule,context,a,{})

    def test_pf_other_allowance_selection_rejects_wrong_components(self):
        pf=self.load('services/pf_cost_sharing.py')
        service=types.ModuleType('sr_hrms.services')
        component=Values(company='C',type='Earning',abbr='BHOA',disabled=0,is_basic=0)
        service.employee_gateway=Values(get_doc=lambda *args:component)
        company_pf=types.ModuleType('sr_hrms.services.company_pf')
        company_pf.is_hra=lambda c: c.abbr=='HRA'
        a=Values(company='C',pf_other_allowance_component='Other')
        structure=Values(earnings=[Values(salary_component='Other')])
        with patch.dict(sys.modules,{'sr_hrms.services':service,'sr_hrms.services.company_pf':company_pf}):
            self.assertEqual(pf.other_allowance_key(a,structure),'bhoa')
            for key,value in [('company','Wrong'),('type','Deduction'),('disabled',1),('is_basic',1),('abbr','HRA'),('abbr','')]:
                old=component[key];component[key]=value
                with self.assertRaises(ValueError):pf.other_allowance_key(a,structure)
                component[key]=old
            with self.assertRaises(ValueError):pf.other_allowance_key(a,Values(earnings=[]))
            a.pf_other_allowance_component=''
            with self.assertRaises(ValueError):pf.other_allowance_key(a,structure)

    def pf_template(self, codes):
        pf=self.load('services/pf_cost_sharing.py')
        rules=types.ModuleType('sr_hrms.services.payroll_rules')
        rule_docs={str(i):Values(template_code=code,proration_method='Attendance',pf_configurable_policy=0) for i,code in enumerate(codes)}
        rules.approved_rule=lambda company,name,day:rule_docs[name]
        structure=Values(company='C',earnings=[Values(salary_component=name,rule_mode='Approved Payroll Rule') for name in rule_docs],deductions=[])
        gateway=Values(get_doc=lambda dt,name:structure if dt=='Salary Structure' else Values(is_basic=1,is_pf=0))
        services=types.ModuleType('sr_hrms.services');services.employee_gateway=gateway
        return pf,structure,rules,services

    def test_no_pf_templates_ignore_pf_defaults_without_creating_component(self):
        for codes in ([],['ESI_EMPLOYEE','ESI_EMPLOYER']):
            pf,structure,rules,services=self.pf_template(codes)
            a=Values(company='C',salary_structure='S',from_date='2026-12-01',pf_cost_mode=pf.BOTH,
                     salary_basis='Monthly Gross',pf_share_method='Percentage',pf_share_base='Basic + Other Allowance')
            with patch.dict(sys.modules,{'sr_hrms.services':services,'sr_hrms.services.payroll_rules':rules}), patch.object(pf,'ensure_cost_component',side_effect=AssertionError('No PF recovery allowed')):
                pf.validate_assignment(a)
                self.assertFalse(pf.template_has_pf(a))

    def test_incomplete_pf_pair_still_rejected(self):
        pf,structure,rules,services=self.pf_template(['EPF_EMPLOYEE'])
        a=Values(company='C',salary_structure='S',from_date='2026-12-01',pf_cost_mode=pf.BOTH,
            salary_basis='Monthly Gross',pf_share_method=pf.COMPANY_RULES)
        with patch.dict(sys.modules,{'sr_hrms.services':services,'sr_hrms.services.payroll_rules':rules}):
            with self.assertRaisesRegex(ValueError,'exactly one'):pf.validate_assignment(a,False)

    def test_existing_approved_pf_formulas_can_be_used_without_configurable_flag(self):
        pf,structure,rules,services=self.pf_template(['EPF_EMPLOYEE','EPF_EMPLOYER'])
        a=Values(company='C',salary_structure='S',from_date='2026-12-01',pf_cost_mode=pf.BOTH,
            salary_basis='Monthly Gross',pf_share_method=pf.COMPANY_RULES)
        with patch.dict(sys.modules,{'sr_hrms.services':services,'sr_hrms.services.payroll_rules':rules}):
            pf.validate_assignment(a,False)
            self.assertIsNone(pf.share_result(Values(template_code='EPF_EMPLOYER'),Values(),a,{}))
            self.assertTrue(pf.template_has_pf(a))

    def test_direct_pf_contribution_cap_precedes_attendance_proration(self):
        pf=self.load('services/pf_cost_sharing.py')
        rules=types.ModuleType('sr_hrms.services.payroll_rules')
        rules.round_amount=lambda value,*args:round(value,2)
        rules._result=lambda rule,monthly,amount,explanation,*args:Values(monthly_amount=monthly,amount=amount,explanation=explanation,snapshot='{}')
        a=Values(salary_basis='Monthly Gross',pf_cost_mode=pf.BOTH,pf_share_method='Percentage',pf_share_base='Basic',pf_share_rate=12,pf_share_contribution_limit=3000)
        with patch.dict(sys.modules,{'sr_hrms.services.payroll_rules':rules}):
            for code in ('EPF_EMPLOYEE','EPF_EMPLOYER'):
                r=pf.share_result(Values(template_code=code),Values(basic=30000,salary_proration_factor=.5),a,{})
                self.assertEqual((r.monthly_amount,r.amount),(3000,1500))
            a.pf_share_method='Fixed total amount';a.pf_share_fixed_total=8000
            self.assertEqual(pf.share_result(Values(template_code='EPF_EMPLOYEE'),Values(salary_proration_factor=1),a,{}).amount,3000)
            a.pf_share_contribution_limit=-1
            with self.assertRaises(ValueError):pf.validate_inputs(a)

    def test_esi_requires_explicit_eligibility_or_inline_wage_condition(self):
        tree=ast.parse((ROOT/'services/payroll_rules.py').read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='has_esi_eligibility')
        ns={'ast':ast};exec(compile(ast.Module(body=[node],type_ignores=[]),'eligibility','exec'),ns)
        check=ns['has_esi_eligibility']
        self.assertFalse(check(Values(formula='annual_ctc / 12 * .0325')))
        self.assertTrue(check(Values(condition_expression='esi_eligibility_wages <= 21000')))
        self.assertTrue(check(Values(formula='gross * .0075 if gross <= 21000 else 0')))
        self.assertTrue(check(Values(condition_expression='1')))

    def test_esi_preview_retains_covered_wages_and_handles_first_assignment(self):
        from datetime import timedelta
        utils=sys.modules['frappe.utils']
        utils.getdate=lambda x:x if isinstance(x,date) else date.fromisoformat(x)
        utils.add_days=lambda x,n:utils.getdate(x)+timedelta(days=n)
        utils.add_months=lambda x,n:x.replace(year=x.year+(x.month-1+n)//12,month=(x.month-1+n)%12+1)
        utils.get_first_day=lambda x:utils.getdate(x).replace(day=1)
        history=[Values(from_date='2026-10-01',to_date=None)]
        gateway=Values(get_value=lambda *args:'2026-10-01',get_all=lambda *args,**kwargs:history)
        services=types.ModuleType('sr_hrms.services');services.employee_gateway=gateway
        payroll=types.ModuleType('sr_hrms.services.payroll')
        payroll.get_salary_assignment_segments=lambda *args:[Values(assignment=Values(monthly_gross=20000))]
        a=Values(employee='E',company='C',from_date='2026-12-01',monthly_gross=36000)
        with patch.dict(sys.modules,{'sr_hrms.services':services,'sr_hrms.services.payroll':payroll}):
            statutory=self.load('services/payroll_statutory.py')
            settings=Values(esi_coverage_mode='Contribution Period')
            self.assertEqual(statutory.preview_esi_wages(a,settings),20000)
            self.assertEqual(statutory.esi_wages('E','C',a.from_date,36000,settings),20000)
            self.assertEqual(statutory.preview_esi_wages(a,Values(esi_coverage_mode='Current Salary')),36000)
            history.clear()
            self.assertEqual(statutory.preview_esi_wages(a,settings),36000)
            history.append(Values(from_date='2026-10-01',to_date='2026-10-31'))
            payroll.get_salary_assignment_segments=lambda *args:fail('Missing salary coverage')
            with self.assertRaisesRegex(ValueError,'Missing salary coverage'):statutory.preview_esi_wages(a,settings)

    def test_real_rule_engine_four_types_caps_and_esi_conditions(self):
        utils=sys.modules['frappe.utils'];utils.getdate=lambda x:date.fromisoformat(x) if isinstance(x,str) else x
        utils.add_days=lambda x,n:x;utils.date_diff=lambda a,b:0
        self.frappe._=lambda message:message
        services=types.ModuleType('sr_hrms.services');services.employee_gateway=Values()
        pf=self.load('services/pf_cost_sharing.py');company_pf=self.load('services/company_pf.py')
        recovery=self.load('services/employer_cost_recovery.py')
        with patch.dict(sys.modules,{'sr_hrms.services':services,'sr_hrms.services.pf_cost_sharing':pf,'sr_hrms.services.company_pf':company_pf}):
            rules=runpy.run_path(str(ROOT/'services/payroll_rules.py'))
            rules_module=types.ModuleType('sr_hrms.services.payroll_rules');rules_module.__dict__.update(rules)
            with patch.dict(sys.modules,{'sr_hrms.services.payroll_rules':rules_module}):
                def rule(code):
                    employer=code.endswith('EMPLOYER');esi=code.startswith('ESI')
                    return Values(name=code,company='C',template_code=code,parameters=[],
                        calculation_method='Formula',formula=('monthly_gross * '+('.0325' if employer else '.0075')) if esi else 'min((basic + other) * .12, 3000)',
                        condition_expression='esi_eligibility_wages <= 21000' if esi else '',
                        proration_method='Attendance',result_period='Monthly',
                        category='Employer Contribution' if employer else 'Employee Deduction',
                        affects_ctc=employer,affects_net_pay=not employer)
                settings=Values(rounding_method='Half Up',decimal_precision=2)
                a=Values(salary_basis='Monthly Gross',pf_cost_mode=pf.BOTH,pf_share_method=pf.COMPANY_RULES,pf_override_method='Company Rule',esi_cost_mode=pf.BOTH)
                ctx=Values(monthly_gross=20000,basic=10000,other=5000,hra=99999,salary_proration_factor=1,esi_applicable=1,esi_eligibility_wages=20000)
                calc=lambda code:rules['calculate_rule'](rule(code),ctx,a,'E','2026-12-01','2026-12-31',settings)
                for has_pf,has_esi,net in [(1,0,16400),(0,1,19200),(1,1,15600),(0,0,20000)]:
                    deductions=0
                    for prefix,enabled in [('EPF',has_pf),('ESI',has_esi)]:
                        if not enabled:continue
                        employee=calc(prefix+'_EMPLOYEE').amount;employer=calc(prefix+'_EMPLOYER').amount
                        deductions+=employee+employer
                    self.assertEqual(20000-deductions,net)
                # HRA intentionally differs from Other: the approved formula must win.
                self.assertEqual(calc('EPF_EMPLOYEE').amount,1800)
                ctx.basic=30000;ctx.other=10000;ctx.salary_proration_factor=.5
                self.assertEqual(calc('EPF_EMPLOYEE').amount,1500)
                self.assertEqual(calc('EPF_EMPLOYER').amount,1500)
                ctx.salary_proration_factor=1;ctx.monthly_gross=36000
                self.assertEqual(calc('ESI_EMPLOYEE').amount,270) # continuing coverage
                ctx.esi_eligibility_wages=36000
                self.assertEqual(calc('ESI_EMPLOYEE').amount,0) # new-entry wages
                bad=rule('ESI_EMPLOYEE');bad.condition_expression=''
                with self.assertRaisesRegex(ValueError,'eligibility condition'):
                    rules['calculate_rule'](bad,ctx,a,'E','2026-12-01','2026-12-31',settings)
                ctx.esi_applicable=0
                self.assertEqual(rules['calculate_rule'](bad,ctx,a,'E','2026-12-01','2026-12-31',settings).amount,0)




class JoiningFieldErrorTests(unittest.TestCase):
    setUp = JoiningSalaryUnitTests.setUp
    cleaner = JoiningSalaryUnitTests.cleaner
    def test_validation_reports_exact_field(self):
        cleaner, _ = self.cleaner()
        for field, value in [('pin_code', 'abc'), ('ifsc_code', 'BAD'),
                             ('pan_number', '123'), ('aadhaar_number', '123'),
                             ('bank_account_number', 'abc'), ('emergency_phone', 'abc'),
                             ('date_of_birth', '2099-01-01'), ('notes', 'x' * 4001)]:
            with self.subTest(field=field):
                self.frappe.local.response.clear()
                with self.assertRaises(ValueError):
                    cleaner({field: value}, draft=True)
                self.assertEqual(list(self.frappe.local.response['joining_field_errors']), [field])

    def test_history_error_reports_row_and_field(self):
        cleaner, _ = self.cleaner()
        with self.assertRaises(ValueError):
            cleaner({'education_rows': [{'qualification': 'Degree', 'institution': 'College', 'from_year': 'bad'}]}, draft=True)
        self.assertEqual(list(self.frappe.local.response['joining_field_errors']), ['education_rows.0.from_year'])

if __name__ == '__main__':
    unittest.main()
