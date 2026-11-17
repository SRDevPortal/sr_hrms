from unittest.mock import patch
import frappe
from frappe.utils import add_months, today
from sr_hrms.services import payroll_wizard as w, employee_gateway as g
from sr_hrms.tests.attendance.test_scoped_period import TestScopedPeriod
from sr_hrms.tests.shared.factories import close_attendance_period, create_company, create_company_masters, create_employee, create_user, assign_company

class TestPayrollWizard(TestScopedPeriod):
    def args(self):
        return dict(company=self.f.company.name, month=str(self.f.period_start), employees=[self.first.name])

    def test_full_guide_close_preview_generate_and_replay(self):
        user=create_user('HR HRO');assign_company(user,self.f.company);frappe.set_user(user.name)
        args=self.args(); before=frappe.db.count('Payroll Entry')
        r=w.review(**args);self.assertFalse(r['issues']);self.assertEqual(r['status'],'Not started')
        self.assertEqual(frappe.db.count('Payroll Entry'),before)
        with patch('frappe.enqueue'):
            result=w.confirm_attendance(**args,token=r['token'])
        p=frappe.get_doc('Attendance Period',result['period'])
        # Drain the actual day workers, without enqueueing external jobs.
        from sr_hrms.services.attendance.period_processing import process_day
        with patch('frappe.enqueue'):
            while p.status=='Processing':
                process_day(p.name,p.processing_run,str(p.next_processing_date));p.reload()
        self.assertEqual(p.status,'Closed',p.processing_error)
        r=w.review(**args);self.assertFalse(r['issues'])
        data=w.calculate(**args,token=r['token']);self.assertFalse(data['issues'])
        self.assertEqual(len(data['rows']),1);self.assertEqual(data['rows'][0]['employee'],self.first.name)
        self.assertEqual(frappe.db.count('Salary Slip',{'payroll_entry':data['payroll_entry']}),0)
        with self.assertRaisesRegex(frappe.ValidationError,'Salary setup changed'):w.generate(data['payroll_entry'],'stale')
        generated=w.generate(data['payroll_entry'],data['token']);self.assertEqual(len(generated['created']),1)
        slip=g.get_doc('Salary Slip',generated['created'][0])
        self.assertAlmostEqual(slip.net_pay,data['rows'][0]['net'],places=2)
        self.assertEqual(slip.status,'Draft')
        self.assertEqual(w.generate(data['payroll_entry'],data['token'])['created'],[])
        self.assertTrue(w.review(**args)['existing_payroll'])
        self.assertEqual(frappe.db.count('Salary Slip',{'employee':self.other.name}),0)

    def test_stale_confirmation_and_missing_profile_block_writes(self):
        args=self.args();r=w.review(**args)
        name=frappe.db.get_value('Attendance',{'employee':self.first.name},'name')
        frappe.db.set_value('Attendance',name,'attendance_status','Absent')
        with self.assertRaisesRegex(frappe.ValidationError,'changed'):w.confirm_attendance(**args,token=r['token'])
        with patch.object(w,'calculate_employee_payroll_detail',side_effect=frappe.ValidationError('Missing Payroll Profile')):
            r=w.review(**args);self.assertIn('Missing Payroll Profile',r['issues'])
            with self.assertRaises(frappe.ValidationError):w.confirm_attendance(**args,token=r['token'])
        self.assertFalse(frappe.db.exists('Attendance Period',{'company':self.f.company.name}))

    def test_scope_mismatch_does_not_close_other_employees(self):
        p=self.period([self.first.name,self.other.name]);r=w.review(**self.args())
        self.assertTrue(any('already saved separately' in x for x in r['issues']))
        with self.assertRaises(frappe.ValidationError):w.confirm_attendance(**self.args(),token=r['token'])
        self.assertEqual(p.reload().status,'Open')

    def test_selection_permissions_and_invalid_input(self):
        args=self.args()
        for names in ([],[self.first.name,self.first.name],['does-not-exist']):
            with self.assertRaises((frappe.ValidationError,frappe.PermissionError)):w.review(**dict(args,employees=names))
        company=create_company('Wizard foreign');person=create_employee(company,create_company_masters(company))
        with self.assertRaises(frappe.PermissionError):w.review(**dict(args,employees=[person.name]))
        frappe.set_user('Guest')
        try:
            for method in (w.review,w.confirm_attendance,w.calculate):
                with self.assertRaises(frappe.PermissionError):method(**args,**({} if method==w.review else {'token':'x'}))
        finally:frappe.set_user('Administrator')

    def test_closed_reuse_and_calculate_requires_closed(self):
        p=self.period([self.first.name]);r=w.review(**self.args())
        with self.assertRaisesRegex(frappe.ValidationError,'still processing'):w.calculate(**self.args(),token=r['token'])
        close_attendance_period(p);r=w.review(**self.args())
        self.assertEqual(w.confirm_attendance(**self.args(),token=r['token'])['attendance_coverage'][self.first.name],[p.name])
        self.assertEqual(frappe.db.count('Attendance Period',{'company':p.company}),1)

    def test_future_month_and_missing_attendance_are_visible(self):
        r=w.review(**dict(self.args(),month=add_months(today(),1)))
        self.assertTrue(any('not ended' in x for x in r['issues']))
        self.assertTrue(r['employees'][0]['missing_dates'])

    def test_pending_exception_blocks_and_duplicate_is_linked(self):
        a=frappe.db.get_value('Attendance',{'employee':self.first.name},'name')
        frappe.db.set_value('Attendance',a,'processing_status','Exception')
        r=w.review(**self.args());self.assertTrue(r['issues'])
        frappe.db.set_value('Attendance',a,'processing_status','Processed')
        p=self.period([self.first.name]);close_attendance_period(p)
        entry=self.payroll(p)
        r=w.review(**self.args());self.assertEqual(r['existing_payroll'][0]['name'],entry.name)

    def test_employee_choices_respect_company_and_employment(self):
        rows=w.eligible_employees(self.f.company.name,self.f.period_start)
        self.assertEqual({r['value'] for r in rows},{self.first.name,self.other.name})

    def test_resume_existing_draft_without_duplicate(self):
        p=self.period([self.first.name]);close_attendance_period(p)
        entry=self.payroll()
        args=dict(self.args(),payroll_entry=entry.name)
        r=w.review(**args);self.assertFalse(r['issues'])
        data=w.calculate(**args,token=r['token'])
        self.assertEqual(data['payroll_entry'],entry.name)
        self.assertEqual(len(data['rows']),1)
        self.assertEqual(data['rows'][0]['employee'],self.first.name)
        with self.assertRaises(frappe.ValidationError):w.review(**args)

    def test_mixed_closed_selection_suggests_remaining_without_changing_data(self):
        p=self.period([self.first.name]);close_attendance_period(p)
        args=dict(self.args(),employees=[self.first.name,self.other.name])
        r=w.review(**args)
        self.assertEqual(r['pending_employees'],[self.other.name])
        self.assertFalse(r['suggested_employees'])
        self.assertEqual(len(r['employees']),2)
        self.assertFalse(r['issues'])
        self.assertEqual(r['attendance_coverage'][self.first.name],[p.name])
        self.assertFalse(any('overlaps' in issue for issue in r['issues']))
        self.assertEqual(p.reload().status,'Closed')
        next_review=w.review(**dict(args,employees=r['pending_employees']))
        self.assertFalse(next_review['issues'])
        self.assertFalse(next_review['suggested_employees'])
        self.assertEqual(frappe.db.count('Payroll Entry',{'company':self.f.company.name}),0)

    def test_conflict_covering_all_selected_has_no_empty_continue_action(self):
        self.period([self.first.name,self.other.name])
        r=w.review(**self.args())
        self.assertTrue(r['issues'])
        self.assertFalse(r['suggested_employees'])
