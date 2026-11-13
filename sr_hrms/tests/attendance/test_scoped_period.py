"""Selected-employee closing must never lock, process or pay unrelated staff."""
from unittest.mock import patch
import frappe
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, close_attendance_period
from sr_hrms.tests.payroll.test_payroll import TestPayroll
from sr_hrms.services.attendance.rules import ensure_period_is_open


class TestScopedPeriod(FrappeTestCase):
    def setUp(self):
        self.f=TestPayroll(methodName='runTest');self.f.setUp()
        self.first=self.f._employee_with_payroll(first_name='Selected')
        self.other=self.f._employee_with_payroll(first_name='Unselected')

    def period(self, names, **values):
        doc=dict(doctype='Attendance Period',company=self.f.company.name,period_name=frappe.generate_hash(),
            from_date=self.f.period_start,to_date=self.f.period_end,employee_scope='Selected Employees',
            scope_employees=[dict(employee=name) for name in names])
        doc.update(values)
        return frappe.get_doc(doc).insert()

    def payroll(self, period=None, **values):
        args=dict(doctype='Payroll Entry',company=self.f.company.name,start_date=self.f.period_start,
            end_date=self.f.period_end,attendance_period=period.name if period else None)
        args.update(values)
        return gateway.get_doc(args).insert()

    def test_real_close_and_payroll_are_isolated_and_disjoint_runs_work(self):
        before=frappe.get_all('Attendance',filters={'employee':self.other.name},fields=['name','modified','attendance_status','processing_status'],order_by='name')
        period=self.period([self.first.name]);close_attendance_period(period)
        self.assertEqual(period.status,'Closed')
        after=frappe.get_all('Attendance',filters={'employee':self.other.name},fields=['name','modified','attendance_status','processing_status'],order_by='name')
        self.assertEqual(before,after)
        with self.assertRaises(frappe.ValidationError):ensure_period_is_open(self.f.company.name,self.f.period_start,employee=self.first.name)
        ensure_period_is_open(self.f.company.name,self.f.period_start,employee=self.other.name)
        from sr_hrms.api.manual_attendance import get_rows
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            response=get_rows(self.f.period_start)
        self.assertFalse(response['closed'])
        rows={r['employee']:r for r in response['rows']}
        self.assertIn('closed',rows[self.first.name]['blocked'])
        self.assertFalse(rows[self.other.name]['blocked'])
        entry=self.payroll(period);slips=entry.generate_salary_slips()
        self.assertEqual(len(slips),1)
        self.assertEqual(gateway.get_doc('Salary Slip',slips[0]).employee,self.first.name)
        self.assertEqual(entry.generate_salary_slips(),[])
        with self.assertRaises(frappe.ValidationError):self.payroll(period)
        with self.assertRaises(frappe.ValidationError):self.payroll()
        second=self.period([self.other.name]);close_attendance_period(second)
        other_entry=self.payroll(second)
        self.assertEqual([gateway.get_doc('Salary Slip',name).employee for name in other_entry.generate_salary_slips()],[self.other.name])
        self.assertEqual(frappe.db.count('Salary Slip',{'employee':self.first.name}),1)
        self.assertEqual(frappe.db.count('Salary Slip',{'employee':self.other.name}),1)

    def test_scope_validation_and_overlap(self):
        for names in ([],[self.first.name,self.first.name]):
            with self.assertRaises(frappe.ValidationError):self.period(names)
        foreign_company=create_company('Foreign scope')
        foreign=create_employee(foreign_company,create_company_masters(foreign_company))
        with self.assertRaises(frappe.PermissionError):self.period([foreign.name])
        self.period([self.first.name])
        with self.assertRaises(frappe.ValidationError):self.period([self.first.name,self.other.name])
        with self.assertRaises(frappe.ValidationError):self.period([],employee_scope='Company')
        self.period([self.other.name])

    def test_default_payroll_cannot_use_partial_close_and_scope_cannot_be_forged(self):
        period=self.period([self.first.name]);close_attendance_period(period)
        entry=self.payroll()
        with self.assertRaisesRegex(frappe.ValidationError,'covering Attendance Period'):entry.calculate_salary_days()
        entry.attendance_period=period.name;entry.save();entry.calculate_salary_days()
        entry.append('employees',dict(employee=self.other.name))
        with self.assertRaisesRegex(frappe.ValidationError,'outside'):entry.generate_salary_slips()
        entry.reload();entry.employee=self.other.name
        with self.assertRaises(frappe.ValidationError):entry.save()
        with self.assertRaisesRegex(frappe.ValidationError,'outside'):
            gateway.get_doc(dict(doctype='Salary Slip',company=self.f.company.name,
                employee=self.other.name,payroll_entry=entry.name,
                start_date=self.f.period_start,end_date=self.f.period_end)).insert()
        period.reload();period.scope_employees=[]
        with self.assertRaises(frappe.ValidationError):period.save()
        period.reload();period.append('scope_employees',dict(employee=self.other.name))
        with self.assertRaises(frappe.ValidationError):period.save()

    def test_outside_exception_and_backdate_guard_do_not_leak_into_scope(self):
        name=frappe.db.get_value('Attendance',{'employee':self.other.name},'name')
        frappe.db.set_value('Attendance',name,'processing_status','Exception')
        period=self.period([self.first.name]);close_attendance_period(period)
        self.assertEqual(period.status,'Closed')
        self.assertEqual(frappe.db.get_value('Attendance',name,'processing_status'),'Exception')
        fresh=create_employee(self.f.company,self.f.masters)
        from sr_hrms.services.initial_policy_setup import validate_initial_assignment
        validate_initial_assignment(self.f.company.name,[fresh.name],self.f.period_start)
        with self.assertRaises(frappe.ValidationError):validate_initial_assignment(self.f.company.name,[self.first.name],self.f.period_start)

    def test_payroll_cannot_reference_open_or_foreign_period(self):
        period=self.period([self.first.name])
        entry=self.payroll(period)
        with self.assertRaisesRegex(frappe.ValidationError,'Close the selected'):entry.generate_salary_slips()
        other_company=create_company('Other period company')
        other=frappe.get_doc(dict(doctype='Attendance Period',company=other_company.name,period_name='Other',
            from_date=self.f.period_start,to_date=self.f.period_end)).insert()
        entry.attendance_period=other.name
        with self.assertRaises(frappe.ValidationError):entry.save()

    def test_unselected_employee_can_still_be_manually_marked(self):
        period=self.period([self.first.name]);close_attendance_period(period)
        from sr_hrms.api.manual_attendance import review_changes
        row=frappe.get_doc('Attendance',{'employee':self.other.name,'attendance_status':'Present'})
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            result=review_changes(row.attendance_date,[dict(employee=self.other.name,modified=str(row.modified),
                status='Absent',reason='Unselected employee remains editable')],save=1)
        self.assertEqual(result['saved'],1)

    def test_replacement_preserves_selected_employees(self):
        period=self.period([self.first.name]);close_attendance_period(period)
        entry=self.payroll(period)
        entry.generate_salary_slips();entry.submit_payroll()
        entry.reverse_payroll(reason='Scoped replacement regression')
        replacement=gateway.get_doc('Payroll Entry',entry.create_replacement())
        self.assertEqual(replacement.attendance_period,period.name)
        replacement.attendance_period=None
        with self.assertRaisesRegex(frappe.ValidationError,'preserve'):
            replacement.save()
        replacement.reload()
        slips=replacement.generate_salary_slips()
        self.assertEqual([gateway.get_doc('Salary Slip',name).employee for name in slips],[self.first.name])
