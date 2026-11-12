"""Independent payroll audit assertions; synthetic companies and rollback runner only."""
import json
from decimal import Decimal, ROUND_HALF_UP
from unittest.mock import patch
import frappe
from frappe.utils import add_days, getdate, date_diff
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll import test_payroll as fixtures
from sr_hrms.tests.shared.factories import create_comp_off_attendance
from sr_hrms.services import employee_gateway as gateway


def money(value):
    return float(Decimal(str(value)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))


class TestSeniorPayrollAudit(FrappeTestCase):
    def setUp(self):
        self.f=fixtures.TestPayroll(methodName='runTest');self.f.setUp()

    def employee(self, gross=21000, esi=1, ctc=False):
        employee=self.f._employee_with_payroll()
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(monthly_gross=gross,base_salary=gross,pf_override_method='Not Applicable',
                          salary_basis='Annual CTC' if ctc else 'Monthly Gross',annual_ctc=gross*12))
        assignment.save()
        profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
        profile.esi_applicable=esi;profile.save()
        return employee

    def rule(self,label,code,formula,employer=False):
        component=self.f._component(label,'Earning' if employer else 'Deduction',abbr='AER' if employer else 'AEE')
        rule=gateway.get_doc(dict(doctype='Payroll Rule',company=self.f.company.name,
            rule_name=label+' audit',salary_component=component.name,template_code=code,
            category='Employer Contribution' if employer else 'Employee Deduction',
            effective_from=self.f.period_start,calculation_method='Formula',formula=formula,
            proration_method='None',affects_gross=0,affects_net_pay=0 if employer else 1,
            affects_ctc=1 if employer else 0,affects_taxable_income=0,change_reason='Isolated audit')).insert()
        rule.activate()
        self.f.structure.append('earnings' if employer else 'deductions',dict(
            salary_component=component.name,component_type='Earning' if employer else 'Deduction',
            rule_mode='Approved Payroll Rule'))
        self.f.structure.save()
        return component

    def generate(self):
        entry=self.f._payroll_entry()
        return entry,[gateway.get_doc('Salary Slip',name) for name in entry.generate_salary_slips()]

    def trace(self,**values):
        print('PAYROLL_PROBE '+json.dumps(dict(test=self._testMethodName,**values),default=str),flush=True)

    def test_esi_not_applicable_must_not_deduct(self):
        self.employee(21000,esi=0)
        component=self.rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        _,slips=self.generate();slip=slips[0]
        amount=sum(r.amount for r in slip.deductions if r.salary_component==component.name)
        self.trace(esi_applicable=0,expected_esi=0,actual_esi=amount,gross=slip.gross_pay,net=slip.net_pay)
        self.assertEqual(amount,0,'ESI not-applicable employee must not be charged by the standard ESI rule')

    def test_esi_boundary_and_employer_split(self):
        expected={}
        for gross in (20999,21000,21001):
            employee=self.employee(gross)
            expected[employee.name]=(gross,money(gross*.0075) if gross<=21000 else 0,
                                      money(gross*.0325) if gross<=21000 else 0)
        self.rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        self.rule('Employer ESI','ESI_EMPLOYER','gross * 0.0325 if gross <= 21000 else 0',True)
        _,slips=self.generate()
        self.assertEqual(len(slips),3)
        for slip in slips:
            gross,deduction,employer=expected[slip.employee]
            self.trace(input_gross=gross,gross=slip.gross_pay,deduction=slip.total_deduction,
                       employer=slip.employer_contribution_total,net=slip.net_pay)
            with self.subTest(gross=gross):
                self.assertEqual(slip.gross_pay,gross)
                self.assertEqual(slip.total_deduction,deduction)
                self.assertEqual(slip.employer_contribution_total,employer)
                self.assertEqual(slip.net_pay,money(gross-deduction))

    def test_annual_ctc_must_include_employer_contributions(self):
        self.employee(21000,ctc=True)
        # A fixed employer cost isolates CTC accounting from rule ordering.
        self.rule('Employer contribution','AUDIT_EMPLOYER','682.5',True)
        _,slips=self.generate();slip=slips[0]
        self.trace(monthly_ctc=21000,gross=slip.gross_pay,employer=slip.employer_contribution_total,
                   actual_cost=slip.gross_pay+slip.employer_contribution_total)
        self.assertEqual(money(slip.gross_pay+slip.employer_contribution_total),21000,
                         'Annual CTC must not become gross plus extra employer costs')

    def test_monthly_gross_preserves_employer_cost_on_top(self):
        self.employee(21000)
        self.rule('Employer contribution','AUDIT_EMPLOYER','682.5',True)
        _,slips=self.generate()
        self.assertEqual(slips[0].gross_pay,21000)
        self.assertEqual(slips[0].total_ctc,21682.5)

    def test_ctc_below_configured_employer_cost_is_rejected(self):
        employee=self.employee(21000)
        self.rule('Employer contribution','AUDIT_EMPLOYER','25000',True)
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(from_date=self.f.period_start,salary_basis='Annual CTC',annual_ctc=252000))
        with self.assertRaisesRegex(frappe.ValidationError,'cannot reconcile this CTC'):
            assignment.save()

    def test_absence_does_not_create_esi_eligibility_above_ceiling(self):
        employee=self.employee(21001)
        self.rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        row=gateway.get_doc('Attendance',{'employee':employee.name})
        row.attendance_status='Absent';row.save()
        _,slips=self.generate()
        self.assertLess(slips[0].gross_pay,21000)
        self.assertEqual(slips[0].total_deduction,0)

    def policy(self,**values):
        leave=gateway.get_doc(dict(doctype='Leave Type',company=self.f.company.name,
            leave_type_name='Audit paid '+frappe.generate_hash(length=6))).insert()
        lp=gateway.get_doc(dict(doctype='Leave Policy',company=self.f.company.name,
            policy_name='Audit leave policy',leave_policy_details=[dict(leave_type=leave.name,annual_allocation=12)])).insert()
        gateway.get_doc(dict(doctype='Leave Period',company=self.f.company.name,
            period_name='Audit leave period',from_date=self.f.period_start,to_date=self.f.period_end)).insert()
        cfg=dict(doctype='HR Policy Settings',company=self.f.company.name,policy_title='Payroll audit policy',
            effective_from=self.f.period_start,leave_policy=lp.name,comp_off_benefit='Comp-off leave',
            comp_off_credit_mode='Application + HR Approval',ot_payroll_enabled=1,
            ot_approval_mode='HR Approval Required',ot_min_minutes=0,ot_round_minutes=15,ot_rounding='Down')
        cfg.update(values);policy=frappe.get_doc(cfg).insert()
        with patch('sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today',return_value=self.f.period_start):
            policy.activate_policy()
        return leave,policy

    def ot(self,employee,day,minutes=75,approved=60):
        row=gateway.get_doc('Attendance',{'employee':employee.name,'attendance_date':day})
        # Recorded OT must be backed by actual work, including the normal shift.
        row.working_hours=8+minutes/60
        row.overtime_minutes=minutes;row.save()
        request=frappe.get_doc(dict(doctype='Overtime Approval',company=self.f.company.name,
            employee=employee.name,attendance_date=day,approved_minutes=approved,reason='Audit recorded OT')).insert()
        request.submit_for_approval();request.approve('Verified for audit')
        return request

    def ot_component(self):
        component=self.f._component('Audit OT','Earning',depends_on_payment_days=0,abbr='AUDOT')
        self.f.structure.append('earnings',dict(salary_component=component.name,component_type='Earning',
            formula='overtime_hours * 125',depends_on_payment_days=0))
        self.f.structure.save();return component

    def test_combined_ot_comp_off_lwp_half_day_payslip(self):
        employee=self.employee(31000)
        leave,_=self.policy()
        days=[getdate(r.attendance_date) for r in frappe.get_all('Attendance',
            filters={'employee':employee.name},fields=['attendance_date'],order_by='attendance_date')]
        self.ot(employee,days[0]);ot_component=self.ot_component()
        off=getdate(self.f._first_weekly_off());create_comp_off_attendance(employee,off)
        benefit=frappe.get_doc(dict(doctype='Holiday Work Request',company=self.f.company.name,
            employee=employee.name,work_date=off,comp_off_days=1,reason='Audit earned credit')).insert()
        benefit.submit_for_approval();benefit.approve()
        after=[d for d in days if d>off]
        app=gateway.get_doc(dict(doctype='Leave Application',employee=employee.name,
            leave_type=leave.name,from_date=after[0],to_date=after[0],use_comp_off=1,reason='Audit credit usage')).insert()
        app.submit_for_approval();app.approve()
        lwp=gateway.get_doc(dict(doctype='Leave Type',company=self.f.company.name,
            leave_type_name='Audit unpaid',is_leave_without_pay=1)).insert()
        app=gateway.get_doc(dict(doctype='Leave Application',employee=employee.name,
            leave_type=lwp.name,from_date=after[1],to_date=after[1],reason='Audit unpaid day')).insert()
        app.submit_for_approval();app.approve()
        row=gateway.get_doc('Attendance',{'employee':employee.name,'attendance_date':after[2]})
        row.attendance_status='Half Day';row.save()
        entry,slips=self.generate();slip=slips[0]
        month=date_diff(self.f.period_end,self.f.period_start)+1
        expected=money(15500*(month-1.5)/month)*2+125
        self.trace(month_days=month,paid_leave=slip.paid_leave_days,lwp=slip.leave_without_pay_days,
                   half_days=slip.half_day_count,comp_off_used=slip.comp_off_used,
                   gross=slip.gross_pay,expected_gross=expected,net=slip.net_pay)
        self.assertEqual(slip.paid_leave_days,1);self.assertEqual(slip.leave_without_pay_days,1)
        self.assertEqual(slip.half_day_count,1);self.assertEqual(slip.comp_off_used,1)
        self.assertEqual(sum(r.amount for r in slip.earnings if r.salary_component==ot_component.name),125)
        self.assertEqual(slip.gross_pay,expected);self.assertEqual(slip.net_pay,expected)
        before=(slip.gross_pay,slip.net_pay,len(slip.earnings));slip.save();slip.reload()
        self.assertEqual((slip.gross_pay,slip.net_pay,len(slip.earnings)),before)

    def test_ot_without_earning_component_blocks_salary(self):
        employee=self.employee();self.policy()
        day=frappe.db.get_value('Attendance',{'employee':employee.name},'attendance_date')
        self.ot(employee,day)
        entry=self.f._payroll_entry()
        with self.assertRaisesRegex(frappe.ValidationError,'overtime_hours earning rule'):
            entry.generate_salary_slips()

    def test_ot_does_not_remove_existing_esi_eligibility(self):
        # ESIC FAQ: overtime counts for contribution, not coverage wage ceiling.
        employee=self.employee(21000,esi=1);self.policy();self.ot_component()
        day=frappe.db.get_value('Attendance',{'employee':employee.name},'attendance_date')
        self.ot(employee,day)
        component=self.rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        _,slips=self.generate();slip=slips[0]
        amount=sum(r.amount for r in slip.deductions if r.salary_component==component.name)
        self.trace(base_wages=21000,gross_with_ot=slip.gross_pay,esi=amount)
        self.assertEqual(slip.gross_pay,21125)
        self.assertGreater(amount,0,'OT must not switch an already-covered employee out of ESI')

    def test_unreviewed_ot_blocks_attendance_closure(self):
        employee=self.employee();self.policy();self.ot_component()
        row=gateway.get_doc('Attendance',{'employee':employee.name})
        row.working_hours=9
        row.overtime_minutes=60;row.save()
        with self.assertRaisesRegex(frappe.ValidationError,'Review recorded overtime'):
            self.f._payroll_entry()

    def test_forged_browser_owner_cannot_bypass_payroll_self_approval(self):
        from sr_hrms.tests.shared.factories import create_user,assign_company
        from frappe.handler import run_doc_method
        from types import SimpleNamespace
        self.employee();entry,_=self.generate()
        hr=create_user('HR HRO');assign_company(hr,self.f.company)
        # Isolate the role boundary: the persisted payroll belongs to this HR.
        entry.db_set('owner',hr.name);entry.reload();frappe.set_user(hr.name)
        entry.mark_reviewed('Audit owner restriction')
        with self.assertRaises(frappe.PermissionError):entry.approve_payroll()
        payload=entry.as_dict();payload['owner']='Administrator'
        rejected=False
        try:
            with patch.object(frappe.local,'request',SimpleNamespace(method='POST'),create=True):
                run_doc_method(docs=frappe.as_json(payload),method='approve_payroll',args={})
        except (frappe.PermissionError,frappe.ValidationError):rejected=True
        stored=frappe.db.get_value('Payroll Entry',entry.name,['owner','status','approved_by'],as_dict=True)
        self.trace(forged_owner_rejected=rejected,persisted_owner=stored.owner,
                   status=stored.status,approved_by=stored.approved_by,actual_creator=hr.name)
        self.assertTrue(rejected,'Server must check stored creator, not browser-supplied owner')
        self.assertEqual(stored.owner,hr.name)
        self.assertEqual(stored.status,'Reviewed')
