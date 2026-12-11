"""Isolated October rehearsal: ten employees, actual attendance and payslips."""
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_employee, create_company_masters
from sr_hrms.tests.leave.test_requested_company_policy import TestRequestedCompanyPolicy
from sr_hrms.tests.payroll.test_payroll import TestPayroll


def money(value):
    return float(Decimal(str(value)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))


class TestBharatOctoberUAT(FrappeTestCase):
    revised_rules = False
    time_based_marking = False
    calculate_absent_from_times = False
    def test_ten_employees_full_october_with_annexure_and_policy_cases(self):
        fixture=TestRequestedCompanyPolicy(methodName='runTest')
        with patch('sr_hrms.tests.leave.test_policy_settlement.today',return_value='2026-11-13'):
            fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        f=fixture.f
        f.rate_patch.stop()  # Use actual effective salary assignments, never a mocked daily rate.
        self.assertEqual(str(f.start),'2026-10-01')
        self.assertEqual(str(f.end),'2026-10-31')
        # Existing unrelated staff intentionally lack salary/roster setup. A scoped
        # close/payroll must leave them untouched and must not require their setup.
        frappe.db.set_value('Employee',f.employee.name,dict(custom_sr_status='Active',
            status='Active',date_of_joining=f.start,custom_sr_original_joining_date=f.start))
        original_version=f.version
        def version(mode,**values):
            if self.time_based_marking:values['attendance_time_based_marking']=1
            if self.revised_rules:
                values.update(sl_threshold_minutes=120,sl_free_threshold_minutes=90,half_day_hours=4)
            values.update(daily_divisor='Calendar Days',daily_salary_basis='Monthly Gross',
                attendance_hr_controls=1,attendance_hr_short_approval='HR direct approval')
            return original_version(mode,**values)
        f.version=version
        groups=['Doctors','HR','OPD','Exceptional','Marketing Paid','Marketing Organic','Sales','Sales','Doctors','HR']
        profiles=[];templates={}
        for group in groups:
            if group not in templates:
                p=fixture.profile(group,automatic=True);templates[group]=p
                for shift in p.shifts.values():
                    ap=frappe.get_doc('Attendance Policy',shift.attendance_policy)
                    ap.half_day_before_short_leave=1;ap.save()
                    if self.revised_rules:
                        ap.minimum_hours_half_day=4
                        ap.maximum_half_day_hours=5
                        ap.half_day_gap_treatment='Half Day'
                        ap.save()
            else:
                source=templates[group]
                employee=create_employee(f.company,create_company_masters(f.company),first_name='October '+group)
                p=frappe._dict(source);p.employee=employee
                gateway.get_doc(dict(doctype='Work Schedule Assignment',employee=employee.name,
                    work_schedule=p.schedule.name,from_date=f.start,status='Active')).insert()
                gateway.get_doc(dict(doctype='Leave Policy Assignment',employee=employee.name,
                    leave_policy=p.leave_policy.name,from_date=f.start,status='Active')).insert()
                p.allocation=None
                if group!='Sales':p.allocation=gateway.get_doc(dict(doctype='Leave Allocation',employee=employee.name,
                    leave_type=f.leave.name,leave_period=f.period.name,from_date=f.start,to_date=f.period.to_date,allocated_leaves=0)).insert()
                a=frappe.get_doc(dict(doctype='HR Policy Assignment',company=f.company.name,policy=p.policy.name,
                    from_date=f.start,assignment_type='Policy Group',members=[dict(employee=employee.name)])).insert()
                a.activate_assignment(date_override=1,reason='Fresh isolated October UAT')
            frappe.db.set_value('Employee',p.employee.name,dict(date_of_joining=f.start,
                custom_sr_original_joining_date=f.start,custom_sr_status='',status='Active',user_id=None))
            profiles.append(p)
        proxy=TestPayroll(methodName='runTest');proxy.company=f.company
        definitions=[('Basic','BHBASIC','Earning','annual_ctc / 24','',0),
            ('HRA','BHHRA','Earning','annual_ctc / 48','',0),
            ('Other','BHOA','Earning','monthly_gross - basic - hra','',0),
            ('Employer PF','BHEPF','Employer Contribution','min(annual_ctc / 12 * .09, 3000)','EPF_EMPLOYER',0),
            ('Employer ESI','BHERSI','Employer Contribution','annual_ctc / 12 * .0325','ESI_EMPLOYER',0),
            ('Employee PF','BHPF','Employee Deduction','min(annual_ctc / 12 * .09, 3000)','EPF_EMPLOYEE',3000),
            ('Employee ESI','BHESI','Employee Deduction','annual_ctc / 12 * .0075','ESI_EMPLOYEE',0)]
        components={}
        for label,abbr,category,formula,template,cap in definitions:
            deduction=category=='Employee Deduction';earning=category=='Earning'
            component=proxy._component('October '+label,'Deduction' if deduction else 'Earning',abbr=abbr,
                is_basic=int(label=='Basic'),is_pf=int(label=='Employee PF'))
            rule=gateway.get_doc(dict(doctype='Payroll Rule',company=f.company.name,rule_name='October '+label,
                salary_component=component.name,category=category,effective_from=f.start,
                calculation_method='Formula',formula=formula,result_period='Monthly',proration_method='Attendance',
                maximum_amount=cap,template_code=template,
                condition_expression='esi_eligibility_wages <= 21000' if template.startswith('ESI_') else '',affects_gross=int(earning),affects_net_pay=int(earning or deduction),
                affects_ctc=int(not deduction),affects_taxable_income=int(earning),change_reason='October UAT')).insert()
            rule.activate();components[label]=component.name
        gateway.get_doc(dict(doctype='Company Payroll Settings',company=f.company.name,
            proration_basis='Calendar Days',maker_checker_required=0)).insert()
        variants=[(1,1,20000,17550),(1,0,20000,18200),(0,1,20000,19350),(0,0,25000,25000)]
        structures={}
        for i,p in enumerate(profiles):
            pf,esi,ctc,gross=variants[i%4]
            if (pf,esi) not in structures:
                earnings=['Basic','HRA','Other']+(['Employer PF'] if pf else [])+(['Employer ESI'] if esi else [])
                deductions=(['Employee PF'] if pf else [])+(['Employee ESI'] if esi else [])
                def rows(labels,kind):return [dict(salary_component=components[label],component_type=kind,rule_mode='Approved Payroll Rule') for label in labels]
                structures[pf,esi]=gateway.get_doc(dict(doctype='Salary Structure',company=f.company.name,
                    structure_name=f'October {pf} {esi}',is_active='Yes',currency='INR',
                    earnings=rows(earnings,'Earning'),deductions=rows(deductions,'Deduction'))).insert()
            assignment=gateway.get_doc(dict(doctype='Salary Structure Assignment',employee=p.employee.name,
                salary_structure=structures[pf,esi].name,from_date=f.start,salary_basis='Annual CTC',annual_ctc=ctc*12,
                manage_payroll_profile=1,pf_override_method='Company Rule' if pf else 'Not Applicable',
                payroll_esi_applicable=esi,payroll_tds_applicable=0,payroll_professional_tax_applicable=0)).insert()
            self.assertEqual(assignment.monthly_gross,gross)
        from sr_hrms.services.leave_accrual import accrue_policy
        for policy in {p.leave_policy.name for p in profiles}:accrue_policy(policy,as_of=f.start)
        leave=gateway.get_doc(dict(doctype='Leave Application',employee=profiles[9].employee.name,
            leave_type=f.leave.name,from_date='2026-10-02',to_date='2026-10-02',reason='October paid leave UAT')).insert()
        leave.submit_for_approval();leave.approve()
        from sr_hrms.api.attendance_decisions import review
        short_dates={'2026-10-01','2026-10-02','2026-10-05'}
        for i,p in enumerate(profiles):
            for offset in range(31):
                day=getdate(add_days(f.start,offset));stamp=str(day)
                holiday=day in (getdate(fixture.festival),getdate(fixture.national))
                if (not fixture.row(p,day).is_working_day and i!=7) or (holiday and p.group!='Sales'):continue
                if i==9 and stamp in ('2026-10-01','2026-10-02'):continue
                if i==8 and stamp in short_dates:
                    args=dict(employee=p.employee.name,date=stamp,action='Short Leave',minutes=90,reason='October HR manual short leave')
                    with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=f.company.name):
                        preview=review(**args);review(**args,save=1,quote=preview['quote'])
                    continue
                minutes=None;late=0
                if i in (0,6) and stamp in short_dates:minutes=450
                if i==0 and stamp=='2026-10-06':minutes=449
                if i==0 and stamp=='2026-10-08':minutes=300
                if i==0 and stamp=='2026-10-09':minutes=299 if self.calculate_absent_from_times else 240
                if i==2 and stamp=='2026-10-01':minutes=300
                if i==1 and stamp=='2026-10-01':late=15;minutes=510
                fixture.punch(p,day,minutes=minutes,late=late)
                if self.time_based_marking:
                    from sr_hrms.api.manual_attendance import review_changes
                    attendance=frappe.get_doc('Attendance',{'employee':p.employee.name,'attendance_date':day})
                    change=dict(employee=p.employee.name,status='Present',modified=str(attendance.modified),reason='HR presence confirmation using recorded punches')
                    with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=f.company.name):
                        preview=review_changes(stamp,[change])
                        self.assertFalse(preview.get('errors'),preview)
                        saved=review_changes(stamp,[change],save=1,quote=preview['quote'])
                        self.assertEqual(saved['saved'],1)
            print('OCTOBER_ATTENDANCE_READY',i+1,p.group,flush=True)
        if self.revised_rules:
            for stamp in ('2026-10-08','2026-10-09'):
                self.assertEqual(frappe.db.get_value('Attendance',{'employee':profiles[0].employee.name,
                    'attendance_date':stamp},'attendance_status'),'Half Day')
            self.assertEqual(frappe.db.get_value('Short Leave Request',{'employee':profiles[0].employee.name,
                'attendance_date':'2026-10-06','status':'Approved'},'deduction_days'),.25)
        from sr_hrms.api.manual_attendance import get_rows
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=f.company.name):
            visible=get_rows('2026-10-12')['rows']
        selected_names={p.employee.name for p in profiles}
        self.assertEqual(len([row for row in visible if row['employee'] in selected_names]),10)
        if self.calculate_absent_from_times:
            from sr_hrms.api.manual_attendance import review_changes
            employee=profiles[0].employee.name
            attendance=gateway.get_doc('Attendance',{'employee':employee,'attendance_date':'2026-10-09'})
            change=dict(employee=employee,modified=str(attendance.modified),status='Calculate from times',
                reason='UAT calculated absence retains actual work evidence',
                manual_in='2026-10-09 10:00:00',manual_out='2026-10-09 14:59:00')
            with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=f.company.name):
                preview=review_changes('2026-10-09',[change])
                self.assertFalse(preview['errors'],preview)
                self.assertEqual(preview['preview'][0]['new']['status'],'Absent')
                self.assertEqual(review_changes('2026-10-09',[change],save=1,quote=preview['quote'])['saved'],1)
            attendance.reload()
            self.assertAlmostEqual(attendance.working_hours,299/60,places=5)
            self.assertEqual(attendance.attendance_status,'Absent')
        # Drain actual attendance close workers; no direct status/lock bypass.
        from sr_hrms.tests.shared.factories import close_attendance_period
        period=frappe.get_doc(dict(doctype='Attendance Period',company=f.company.name,period_name='October selected UAT',
            from_date=f.start,to_date=f.end,employee_scope='Selected Employees',
            scope_employees=[dict(employee=p.employee.name) for p in profiles])).insert()
        close_attendance_period(period)
        entry=gateway.get_doc(dict(doctype='Payroll Entry',company=f.company.name,start_date=f.start,end_date=f.end,
            attendance_period=period.name)).insert()
        slips=entry.generate_salary_slips();self.assertEqual(len(slips),10)
        self.assertEqual(frappe.db.count('Attendance',{'company':f.company.name,'attendance_date':['between',[f.start,f.end]]}),310)
        self.assertFalse(frappe.db.exists('Attendance',{'employee':f.employee.name}))
        self.assertFalse(frappe.db.exists('Salary Slip',{'employee':f.employee.name}))
        losses=[1.5,0,.5,0,0,0,.25,0,0,1]
        encashed=[.75,1.5,1.5,0,1.5,1.5,0,0,1.25,.5]
        if self.revised_rules:
            losses[0]=1
            encashed[0]=1
        results=[]
        for i,p in enumerate(profiles):
            slip=gateway.get_doc('Salary Slip',{'payroll_entry':entry.name,'employee':p.employee.name})
            pf,esi,ctc,gross=variants[i%4];factor=Decimal(str(31-losses[i]))/31
            base_gross=sum(money(Decimal(str(x))*factor) for x in [ctc*.5,ctc*.25,gross-ctc*.75])
            premium=money(gross/31)*5 if p.group=='Sales' else 0
            encash=money(gross/31*encashed[i])
            expected_gross=money(base_gross+premium+encash)
            pf_amount=money(Decimal(str(min(ctc*.09,3000)))*factor) if pf else 0
            esi_amount=money(Decimal(str(ctc*.0075))*factor) if esi else 0
            employer=money((money(Decimal(str(min(ctc*.09,3000)))*factor) if pf else 0)+(money(Decimal(str(ctc*.0325))*factor) if esi else 0))
            row=dict(code=f'BH-OCT-UAT-{i+1:02d}',group=p.group,employee=p.employee.name,salary_slip=slip.name,
                ctc=ctc,monthly_gross=gross,unpaid_equivalent_days=losses[i],encashed_days=encashed[i],
                expected_gross=expected_gross,actual_gross=slip.gross_pay,expected_net=money(expected_gross-pf_amount-esi_amount),
                actual_net=slip.net_pay,expected_employer=employer,actual_employer=slip.employer_contribution_total,
                expected_premium=money(premium),expected_encashment=encash)
            results.append(row);print('OCTOBER_RECONCILE',json.dumps(row),flush=True)
        report=dict(site=frappe.local.site,isolated_local=True,period_start=str(f.start),period_end=str(f.end),
            attendance_records=310,payroll_entry=entry.name,rows=results)
        filename=('bharat-october-calculated-absent-reconciliation.json' if self.calculate_absent_from_times else
            'bharat-october-time-marking-reconciliation.json' if self.time_based_marking else
            'bharat-october-revised-local-reconciliation.json' if self.revised_rules else 'bharat-october-local-reconciliation.json')
        path=Path(__file__).resolve().parents[2]/'tmp'/filename
        path.write_text(json.dumps(report,indent=2))
        for row in results:
            with self.subTest(employee=row['code']):
                self.assertAlmostEqual(row['actual_gross'],row['expected_gross'],places=2)
                self.assertAlmostEqual(row['actual_net'],row['expected_net'],places=2)
                self.assertAlmostEqual(row['actual_employer'],row['expected_employer'],places=2)
        self.assertEqual(entry.generate_salary_slips(),[])
        self.assertEqual(frappe.db.count('Salary Slip',{'payroll_entry':entry.name}),10)
        entry.submit_payroll()
        for name in slips:self.assertEqual(gateway.get_doc('Salary Slip',name).status,'Submitted')
        report['submitted']=True;report['duplicate_generation_created']=0
        path.write_text(json.dumps(report,indent=2))


class TestBharatRevisedOctoberUAT(TestBharatOctoberUAT):
    revised_rules = True

    def test_ten_employees_full_october_with_annexure_and_policy_cases(self):
        super().test_ten_employees_full_october_with_annexure_and_policy_cases()


class TestBharatTimeMarkingUAT(TestBharatOctoberUAT):
    time_based_marking=True

    def test_ten_employees_full_october_with_annexure_and_policy_cases(self):
        super().test_ten_employees_full_october_with_annexure_and_policy_cases()


class TestBharatCalculatedAbsentUAT(TestBharatOctoberUAT):
    calculate_absent_from_times=True

    def test_ten_employees_full_october_with_annexure_and_policy_cases(self):
        super().test_ten_employees_full_october_with_annexure_and_policy_cases()
