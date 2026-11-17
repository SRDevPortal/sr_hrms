import json
from unittest.mock import patch
import frappe
from sr_hrms.tests.attendance.test_scoped_period import TestScopedPeriod
from sr_hrms.tests.shared.factories import close_attendance_period
from sr_hrms.services import payroll_wizard as w, employee_gateway as g
from sr_hrms.services.payroll_coverage import FIELD, mapping, discover

class TestCombinedPayroll(TestScopedPeriod):
    def args(self):return dict(company=self.f.company.name,month=str(self.f.period_start),employees=[self.first.name,self.other.name])
    def close_both(self):
        p=self.period([self.first.name]);q=self.period([self.other.name]);close_attendance_period(p);close_attendance_period(q);return p,q
    def test_combined_preview_and_slips_and_duplicate_guard(self):
        p,q=self.close_both();r=w.review(**self.args());self.assertFalse(r['issues']);self.assertEqual(r['status'],'Closed')
        self.assertEqual(set(r['attendance_coverage']),{self.first.name,self.other.name})
        result=w.calculate(**self.args(),token=r['token']);self.assertFalse(result['issues']);self.assertEqual(len(result['rows']),2)
        entry=g.get_doc('Payroll Entry',result['payroll_entry']);self.assertFalse(entry.attendance_period)
        generated=w.generate(entry.name,result['token']);self.assertEqual(len(generated['created']),2)
        self.assertEqual(w.generate(entry.name,result['token'])['created'],[])
        self.assertTrue(w.review(**self.args())['existing_payroll'])
        with self.assertRaises(frappe.ValidationError):self.payroll(p)
        self.assertEqual(p.reload().status,'Closed');self.assertEqual(q.reload().status,'Closed')
    def test_subset_of_closed_group_can_run_independently(self):
        p=self.period([self.first.name,self.other.name]);close_attendance_period(p)
        results=[]
        for person in [self.first,self.other]:
            args=dict(self.args(),employees=[person.name]);r=w.review(**args);self.assertFalse(r['issues'])
            results.append(w.calculate(**args,token=r['token']))
        self.assertNotEqual(results[0]['payroll_entry'],results[1]['payroll_entry'])
        self.assertEqual([len(r['rows']) for r in results],[1,1])
    def test_reopened_coverage_and_forged_rows_block_generation(self):
        p,q=self.close_both();r=w.review(**self.args());result=w.calculate(**self.args(),token=r['token'])
        entry=g.get_doc('Payroll Entry',result['payroll_entry'])
        entry.set(FIELD,json.dumps({self.first.name:[p.name]}))
        with self.assertRaises(frappe.ValidationError):entry.save()
        entry.reload();entry.employees.pop()
        with self.assertRaises(frappe.ValidationError):entry.generate_salary_slips()
        q.reopen_period(reason='UAT coverage must remain closed')
        entry.reload()
        with self.assertRaises(frappe.ValidationError):entry.generate_salary_slips()
    def test_forged_employee_period_and_missing_days_rejected(self):
        p=self.period([self.first.name]);close_attendance_period(p)
        entry=w._entry(self.f.company.name,self.f.period_start,self.f.period_end)
        entry.set(FIELD,json.dumps({self.other.name:[p.name]}))
        with self.assertRaises(frappe.ValidationError):entry.insert()
        self.assertEqual(set(discover(self.f.company.name,self.f.period_start,self.f.period_end,[self.first.name,self.other.name])),{self.first.name})
    def test_closed_plus_new_only_queues_new_employee(self):
        p=self.period([self.first.name]);close_attendance_period(p)
        r=w.review(**self.args());self.assertFalse(r['issues']);self.assertEqual(r['pending_employees'],[self.other.name])
        with patch('frappe.enqueue'):
            queued=w.confirm_attendance(**self.args(),token=r['token'])
        q=frappe.get_doc('Attendance Period',queued['period'])
        self.assertEqual([row.employee for row in q.scope_employees],[self.other.name]);self.assertEqual(p.reload().status,'Closed')
