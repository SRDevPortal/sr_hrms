"""Ten synthetic employees, independently reconciled monthly CTC payroll."""
import json
from pathlib import Path
import frappe
from frappe.utils import getdate, date_diff
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit, money
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.tests.shared.factories import create_comp_off_attendance


class TestTenCTCEmployees(FrappeTestCase):
    def test_ten_employee_ctc_payroll(self):
        audit = TestSeniorPayrollAudit(methodName='runTest'); audit.setUp()
        f = audit.f
        leave, policy = audit.policy()
        employees = [f._employee_with_payroll(first_name=name, last_name='CTC Test') for name in
                     ('Aarav','Diya','Ishaan','Ananya','Kabir','Meera','Arjun','Riya','Vihaan','Kavya')]
        f.structure.earnings[1].formula = 'base_salary * 0.25'
        other = f._component('Other Allowance','Earning',abbr='OTHER',depends_on_payment_days=1)
        f.structure.append('earnings',dict(salary_component=other.name,component_type='Earning',
                                         formula='base_salary - basic - hra'))
        f.structure.save()
        def rule(label, code, formula, employer=False, attendance=False):
            component = f._component(label,'Earning' if employer else 'Deduction',abbr=code.replace('_',''))
            record = gateway.get_doc(dict(doctype='Payroll Rule',company=f.company.name,
                rule_name=label, salary_component=component.name,template_code=code,
                category='Employer Contribution' if employer else 'Employee Deduction',
                effective_from=f.period_start,calculation_method='Formula',formula=formula,
                proration_method='Attendance' if attendance else 'None',affects_gross=0,
                affects_net_pay=0 if employer else 1,affects_ctc=1 if employer else 0,
                affects_taxable_income=0,change_reason='Synthetic CTC verification')).insert()
            record.activate()
            f.structure.append('earnings' if employer else 'deductions',dict(salary_component=component.name,
                component_type='Earning' if employer else 'Deduction',rule_mode='Approved Payroll Rule'))
            f.structure.save();return component.name
        employer_pf=rule('Employer PF','EPF_EMPLOYER','basic * 0.12',True,True)
        employer_esi=rule('Employer ESI','ESI_EMPLOYER','gross * 0.0325 if gross <= 21000 else 0',True)
        employee_esi=rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        audit.ot_component()
        rows=[]; settings={}
        descriptions=('Full attendance, PF + ESI','PF off, ESI on','PF on, ESI off','PF and ESI off',
                      'PF + ESI, 2 hours approved OT','PF + ESI, half-day','PF + ESI, one absence',
                      'PF + ESI, one LWP day','PF + ESI, paid comp-off leave',
                      'Fixed employee PF 1800, TDS 500, 1 hour OT')
        days_in_month=date_diff(f.period_end,f.period_start)+1
        for index,employee in enumerate(employees):
            pf=index not in (1,3); esi=index not in (2,3)
            profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
            profile.update(dict(esi_applicable=int(esi),tds_applicable=int(index==9),tds_monthly_amount=500 if index==9 else 0))
            profile.save()
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.update(dict(from_date=f.period_start,salary_basis='Annual CTC',annual_ctc=252000,
                pf_override_method='Fixed Employee Contribution' if index==9 else 'Percentage of Basic' if pf else 'Not Applicable',
                pf_override_rate=12,pf_override_amount=1800))
            assignment.save()
            days=[getdate(row.attendance_date) for row in gateway.get_all('Attendance',
                filters={'employee':employee.name},fields=['attendance_date'],order_by='attendance_date')]
            if index in (4,9):
                audit.ot(employee,days[0],minutes=120 if index==4 else 60,approved=120 if index==4 else 60)
            if index in (5,6):
                att=gateway.get_doc('Attendance',{'employee':employee.name,'attendance_date':days[0]})
                att.attendance_status='Half Day' if index==5 else 'Absent';att.save()
            if index==7:
                lwp=gateway.get_doc(dict(doctype='Leave Type',company=f.company.name,leave_type_name='CTC unpaid',is_leave_without_pay=1)).insert()
                app=gateway.get_doc(dict(doctype='Leave Application',employee=employee.name,leave_type=lwp.name,
                    from_date=days[0],to_date=days[0],reason='CTC audit LWP')).insert()
                app.submit_for_approval();app.approve()
            if index==8:
                off=getdate(f._first_weekly_off());create_comp_off_attendance(employee,off)
                benefit=frappe.get_doc(dict(doctype='Holiday Work Request',company=f.company.name,
                    employee=employee.name,work_date=off,comp_off_days=1,reason='CTC audit')).insert()
                benefit.submit_for_approval();benefit.approve()
                day=next(d for d in days if d>off)
                app=gateway.get_doc(dict(doctype='Leave Application',employee=employee.name,leave_type=leave.name,
                    from_date=day,to_date=day,use_comp_off=1,reason='CTC paid comp-off')).insert()
                app.submit_for_approval();app.approve()
            settings[employee.name]=(index,assignment.monthly_gross,pf,esi)
        entry=f._payroll_entry();slips=entry.generate_salary_slips();self.assertEqual(len(slips),10)
        for name in slips:
            slip=gateway.get_doc('Salary Slip',name)
            index,base,pf,esi=settings[slip.employee]
            basic=money(base*.5);hra=money(base*.25);other_amount=money(base-basic-hra)
            er_pf=money(basic*.12) if pf else 0
            er_esi=money(base*.0325) if esi else 0
            self.assertEqual(money(base+er_pf+er_esi),21000)
            lost=.5 if index==5 else 1 if index in (6,7) else 0
            factor=(days_in_month-lost)/days_in_month
            ot=250 if index==4 else 125 if index==9 else 0
            expected_gross=money(basic*factor)+money(hra*factor)+money(other_amount*factor)+ot
            expected_pf=money(1800*factor) if index==9 else money(basic*.12*factor) if pf else 0
            expected_esi=money(expected_gross*.0075) if esi else 0
            expected_er_pf=money(basic*.12*factor) if pf else 0
            expected_er_esi=money(expected_gross*.0325) if esi else 0
            tds=500 if index==9 else 0
            print('CTC_RECONCILE '+json.dumps(dict(index=index,gross=base,basic=basic,factor=factor,
                expected_employer=money(expected_er_pf+expected_er_esi),actual_employer=slip.employer_contribution_total,
                lines=[dict(component=r.salary_component,amount=r.amount,explanation=r.calculation_explanation)
                       for r in slip.earnings if r.salary_component in (employer_pf,employer_esi)])),flush=True)
            with self.subTest(user=employees[index].first_name):
                self.assertEqual(slip.gross_pay,money(expected_gross))
                self.assertEqual(slip.net_pay,money(expected_gross-expected_pf-expected_esi-tds))
                self.assertEqual(slip.employer_contribution_total,money(expected_er_pf+expected_er_esi))
                self.assertEqual(slip.pf_employer_contribution,expected_er_pf)
            if index==8:self.assertEqual(slip.comp_off_used,1)
            rows.append(dict(user=employees[index].first_name,scenario=descriptions[index],employee=slip.employee,
                salary_slip=slip.name,monthly_ctc=21000,monthly_gross=base,basic=basic,hra=hra,other=other_amount,
                unpaid_days=lost,ot=ot,paid_gross=slip.gross_pay,employee_pf=expected_pf,employee_esi=expected_esi,
                tds=tds,employer_pf=expected_er_pf,employer_esi=expected_er_esi,net=slip.net_pay,
                actual_period_cost=slip.total_ctc))
        rows.sort(key=lambda row:next(i for i,e in enumerate(employees) if e.name==row['employee']))
        report=dict(period_start=str(f.period_start),period_end=str(f.period_end),month_days=days_in_month,
                    site=frappe.local.site,synthetic=True,rows=rows)
        path=Path(__file__).resolve().parents[2]/'tmp'/'ten-employee-payroll-results.json'
        path.write_text(json.dumps(report,indent=2))
        print('TEN_EMPLOYEE_PAYROLL '+json.dumps(report),flush=True)
