from unittest.mock import patch
import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit as Fixture
from sr_hrms.services import employee_gateway as gateway


class TestStatutoryConfiguration(FrappeTestCase):
    setUp = Fixture.setUp
    employee = Fixture.employee
    rule = Fixture.rule
    generate = Fixture.generate

    def settings(self, **values):
        doc = (frappe.get_doc('Company Payroll Settings', self.f.company.name)
               if frappe.db.exists('Company Payroll Settings',self.f.company.name) else
               frappe.get_doc(dict(doctype='Company Payroll Settings',company=self.f.company.name)))
        doc.update(values);doc.save()
        return doc

    def test_reject_mixed_sources_is_company_configurable(self):
        self.employee(48000)
        self.rule('Approved PF', 'EPF_EMPLOYEE', 'basic * 0.12')
        self.settings(statutory_source_policy='Reject Mixed')
        with self.assertRaisesRegex(frappe.ValidationError,'Mixed legacy and approved PF'):
            self.generate()

    def test_explicit_only_employer_cost_does_not_invent_pf(self):
        person = self.employee(48000)
        assignment = gateway.get_doc('Salary Structure Assignment', {'employee':person.name})
        assignment.update(dict(pf_override_method='Percentage of Basic',pf_override_rate=12,pf_override_wage_limit=15000))
        assignment.save()
        self.settings(legacy_employer_pf_policy='Explicit Rules Only')
        _, slips = self.generate()
        self.assertEqual(slips[0].pf_employer_contribution,0)
        self.assertEqual(slips[0].employer_contribution_total,0)

    def test_settings_reject_invalid_periods(self):
        for values in [dict(esi_period_months=5),dict(esi_period_months=0),dict(financial_year_start_month=13),
                       dict(esi_coverage_mode='invalid')]:
            with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
                self.settings(**values)

    def test_projection_modes_and_exit_month_are_configurable(self):
        from sr_hrms.services.payroll_statutory import annual_projection
        c=frappe._dict(financial_year_end='2027-03-31',taxable_income_ytd=10000,taxable_income=10000,
            previous_employer_income=0,annual_exemptions=0,annual_deductions=0,standard_deduction=0)
        with patch.object(gateway,'get_value',return_value='2026-11-15'):
            self.assertEqual(annual_projection(c,30000,'TEST','2026-10-31',{}),35000)
            self.assertEqual(annual_projection(c,30000,'TEST','2026-10-31',
                {'tax_projection_mode':'Annualized Current Month'}),120000)

    def test_rule_relief_parameter_can_be_disabled(self):
        from sr_hrms.setup.india_payroll import _tds_rule,_new_regime_slabs
        from sr_hrms.services.payroll_rules import calculate_rule
        spec=_tds_rule('TDS_NEW','Test',{'TDS_NEW':'TEST'},_new_regime_slabs(),'2026-04-01')
        spec['parameters']['marginal_relief_enabled']=0
        rule=frappe._dict(spec,name='TEST',company=self.f.company.name)
        rule.parameters=[frappe._dict(parameter_name=k,value=v) for k,v in spec['parameters'].items()]
        rule.slabs=[frappe._dict(r) for r in rule.slabs]
        c=frappe._dict(annual_projected_taxable_income=1210000,new_regime=1,surcharge_rate=0,
            previous_employer_tds=0,tds_deducted_ytd=0,months_remaining=12)
        result=calculate_rule(rule,c,frappe._dict(rule_overrides=[]),'TEST','2026-04-01','2026-04-30',
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual(result.amount,5330)

    def test_fixed_tds_override_precedes_profile_and_regime(self):
        person=self.employee(48000)
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':person.name})
        assignment.update(dict(tds_override_method='Fixed Monthly Amount',tds_override_amount=700))
        assignment.save()
        for code in ('TDS_NEW','TDS_OLD'):
            self.rule('Fixed '+code,code,'500')
        _,slips=self.generate()
        self.assertEqual(slips[0].tds_amount,700)
        self.assertEqual(slips[0].tds_applicable,1)
        self.assertEqual(slips[0].total_deduction,700)

    def test_current_salary_esi_mode_can_be_selected(self):
        from frappe.utils import add_days
        person=self.employee(21000,esi=1)
        self.rule('Configurable ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':person.name})
        revision=frappe.copy_doc(assignment)
        revision.update(dict(from_date=add_days(self.f.period_start,15),to_date=None,
            monthly_gross=22000,base_salary=22000,change_reason='Test selectable ESI basis'))
        revision.insert()
        self.settings(esi_coverage_mode='Current Salary')
        _,slips=self.generate()
        self.assertGreater(slips[0].gross_pay,21000)
        self.assertEqual(slips[0].total_deduction,0)

    def test_starter_setup_preserves_existing_approved_rule(self):
        from sr_hrms.setup.india_payroll import _ensure_rule
        self.rule('Existing TDS','TDS','500')
        name=frappe.db.get_value('Payroll Rule',dict(company=self.f.company.name,template_code='TDS'))
        before=frappe.get_doc('Payroll Rule',name).as_dict()
        found=_ensure_rule(self.f.company.name,self.f.period_start,dict(template_code='TDS',formula='999'))
        self.assertEqual(found.name,name)
        self.assertEqual(frappe.get_doc('Payroll Rule',name).as_dict(),before)
