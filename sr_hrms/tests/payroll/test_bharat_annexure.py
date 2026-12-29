"""Reconcile the supplied CTC/net examples through generated salary slips."""
import frappe
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_payroll import TestPayroll


class TestBharatAnnexure(FrappeTestCase):
    def test_four_annexure_variants_preserve_ctc_and_net(self):
        f=TestPayroll(methodName='runTest');f.setUp()
        definitions=[
            ('Basic','BHBASIC','Earning','annual_ctc / 24','',0),
            ('HRA','BHHRA','Earning','annual_ctc / 48','',0),
            ('Other','BHOA','Earning','monthly_gross - basic - hra','',0),
            ('Employer PF','BHEPF','Employer Contribution','min(annual_ctc / 12 * .09, 3000)','EPF_EMPLOYER',0),
            ('Employer ESI','BHERSI','Employer Contribution','annual_ctc / 12 * .0325','ESI_EMPLOYER',0),
            ('Employee PF','BHPF','Employee Deduction','min(annual_ctc / 12 * .09, 3000)','EPF_EMPLOYEE',3000),
            ('Employee ESI','BHESI','Employee Deduction','annual_ctc / 12 * .0075','ESI_EMPLOYEE',0)]
        components={}
        for label,abbr,category,formula,template,cap in definitions:
            deduction=category=='Employee Deduction';earning=category=='Earning'
            component=f._component('Annexure '+label,'Deduction' if deduction else 'Earning',abbr=abbr,
                is_basic=int(label=='Basic'),is_pf=int(label=='Employee PF'))
            rule=gateway.get_doc(dict(doctype='Payroll Rule',company=f.company.name,rule_name='Annexure '+label,
                salary_component=component.name,category=category,effective_from=f.period_start,
                calculation_method='Formula',formula=formula,result_period='Monthly',proration_method='Attendance',
                maximum_amount=cap,template_code=template,
                condition_expression='esi_eligibility_wages <= 21000' if template.startswith('ESI_') else '',affects_gross=int(earning),
                affects_net_pay=int(earning or deduction),affects_ctc=int(not deduction),
                affects_taxable_income=int(earning),change_reason='Synthetic annexure reconciliation')).insert()
            rule.activate();components[label]=component.name
        expected={}
        for pf,esi,ctc,gross,net,employer in [(1,1,20000,17550,15600,2450),(1,0,20000,18200,16400,1800),
                                            (0,1,20000,19350,19200,650),(0,0,25000,25000,25000,0),
                                            (1,0,27000,24570,22140,2430),(1,0,60000,57000,54000,3000)]:
            employee=f._employee_with_payroll(original_joining_date=f.period_start,
                                              current_company_joining_date=f.period_start)
            earnings=['Basic','HRA','Other']+(['Employer PF'] if pf else [])+(['Employer ESI'] if esi else [])
            deductions=(['Employee PF'] if pf else [])+(['Employee ESI'] if esi else [])
            def rows(labels,kind):
                return [dict(salary_component=components[label],component_type=kind,rule_mode='Approved Payroll Rule') for label in labels]
            structure=gateway.get_doc(dict(doctype='Salary Structure',company=f.company.name,
                structure_name=f'Annexure {pf} {esi} {ctc}',is_active='Yes',currency='INR',
                earnings=rows(earnings,'Earning'),deductions=rows(deductions,'Deduction'))).insert()
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.update(dict(from_date=f.period_start,salary_structure=structure.name,salary_basis='Annual CTC',annual_ctc=ctc*12,
                manage_payroll_profile=1,pf_override_method='Company Rule' if pf else 'Not Applicable',
                payroll_esi_applicable=esi,payroll_tds_applicable=0,payroll_professional_tax_applicable=0))
            assignment.save()
            self.assertEqual(assignment.monthly_gross,gross)
            expected[employee.name]=(gross,net,employer,ctc)
        slips=f._payroll_entry().generate_salary_slips()
        self.assertEqual(len(slips),6)
        for name in slips:
            slip=gateway.get_doc('Salary Slip',name)
            with self.subTest(employee=slip.employee):
                self.assertEqual((slip.gross_pay,slip.net_pay,slip.employer_contribution_total,slip.total_ctc),expected[slip.employee])
