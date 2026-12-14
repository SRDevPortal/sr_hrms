import ast,unittest,types
from pathlib import Path
from unittest.mock import patch
class Record(dict):
 __getattr__=dict.get
 __setattr__=dict.__setitem__
class ValidationError(Exception):pass
ROOT=Path(__file__).resolve().parents[1]
class EligibilityTests(unittest.TestCase):
 def setUp(self):
  def fail(message):raise ValidationError(message)
  self.f=types.SimpleNamespace(local=types.SimpleNamespace(response={}),throw=fail,whitelist=lambda **kw:lambda f:f,session=types.SimpleNamespace(user='qa-hr'),get_doc=lambda *a,**k:None)
  names={'has_esi_eligibility','validate_esi_eligibility','validate_rule_document'}
  nodes=[n for n in ast.parse((ROOT/'services/payroll_rules.py').read_text(encoding='utf-8')).body if isinstance(n,ast.FunctionDef) and n.name in names]
  self.ns=dict(ast=ast,frappe=self.f,allowed_names_for_rule=lambda r:set(),validate_expression=lambda *a:None,flt=lambda v:float(v or 0),_validate_slabs=lambda r:None)
  exec(compile(ast.Module(body=nodes,type_ignores=[]),'actual_payroll_rules','exec'),self.ns)
 def rule(self,**kw):return Record(template_code='ESI_EMPLOYEE',formula='monthly_gross * .0075',condition_expression='',status='Draft',**kw)
 def test_missing_condition_gets_inline_error(self):
  with self.assertRaises(ValidationError):self.ns['validate_esi_eligibility'](self.rule())
  self.assertIn('condition_expression',self.f.local.response['payroll_rule_field_errors'])
 def test_explicit_condition_and_inline_condition_preserved(self):
  for code in ('ESI_EMPLOYEE','ESI_EMPLOYER'):
   for cond,formula in [('esi_eligibility_wages <= 21000','monthly_gross * .0075'),('', 'monthly_gross * .0075 if esi_eligibility_wages <= 21000 else 0')]:
    r=self.rule();r.update(template_code=code,condition_expression=cond,formula=formula);self.ns['validate_esi_eligibility'](r)
 def test_non_esi_rule_unaffected(self):
  r=self.rule();r.template_code='EPF_EMPLOYEE';self.ns['validate_esi_eligibility'](r)
 def test_invalid_or_unconditional_formula_not_eligibility(self):
  for formula in ('broken(', 'monthly_gross * .0075','0.0075'):
   r=self.rule();r.formula=formula
   with self.assertRaises(ValidationError):self.ns['validate_esi_eligibility'](r)
 def test_validation_blocks_approved_but_allows_draft(self):
  mods={'sr_hrms.services.employer_cost_recovery':types.SimpleNamespace(validate=lambda r:None),'sr_hrms.services.company_pf':types.SimpleNamespace(validate_policy=lambda *a:None,contribution_cap=lambda r:None)}
  r=self.rule();r.update(calculation_method='Formula',parameters=[],use_recorded_overtime=0)
  with patch.dict('sys.modules',mods):
   self.ns['validate_rule_document'](r)
   r.status='Approved'
   with self.assertRaises(ValidationError):self.ns['validate_rule_document'](r)
 def test_actual_activation_blocks_before_closing_prior_rule(self):
  tree=ast.parse((ROOT/'sr_hrms/doctype/payroll_rule/payroll_rule.py').read_text(encoding='utf-8'))
  cls=next(n for n in tree.body if isinstance(n,ast.ClassDef));fn=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='activate');fn.decorator_list=[]
  ns=dict(self.ns,require_company_payroll_manager=lambda *a:None,validate_rule_document=lambda r:None,validate_rule_dependencies=lambda r:None,now_datetime=lambda:'now')
  exec(compile(ast.Module(body=[fn],type_ignores=[]),'actual_activate','exec'),ns)
  calls=[];r=self.rule();r.update(company='QA',flags=Record(),_close_previous_version=lambda:calls.append('close'),_validate_approved_overlap=lambda:None,save=lambda **k:calls.append('save'))
  mods={'sr_hrms.services.company_pf':types.SimpleNamespace(assert_history_safe=lambda r:None),'sr_hrms.services.payroll_rules':types.SimpleNamespace(validate_esi_eligibility=self.ns['validate_esi_eligibility'])}
  with patch.dict('sys.modules',mods):
   with self.assertRaises(ValidationError):ns['activate'](r)
   self.assertEqual(calls,[]);self.assertEqual(r.status,'Draft')
   r.condition_expression='esi_eligibility_wages <= 21000';ns['activate'](r)
   self.assertEqual(calls,['close','save']);self.assertEqual(r.status,'Approved')
if __name__=='__main__':unittest.main()
