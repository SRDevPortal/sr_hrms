"""Real payroll and clearance integration, isolated transactional company fixtures."""
from unittest.mock import patch
import frappe
from frappe.utils import today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.people.test_employee_exit import TestEmployeeExit
from sr_hrms.tests.test_performance import PerformanceTests
from sr_hrms.services import clearance as c, exit_completion as e, employee_gateway


class ExitCompletionE2ETests(FrappeTestCase):
    def test_payroll_to_four_approvals_payment_and_relieving(self):
        source=TestEmployeeExit();source.setUp()
        frappe.conf.hro_company=source.fixture.company.name
        users=[PerformanceTests().make_user('HR HRO') for _ in range(4)]
        cfg=dict(c.DEFAULTS,email_notifications=0,final_reviewer='Administrator',settlement_approver='Administrator',
            letter_signatory='Synthetic HR',letter_designation='HR',letter_after='Payment',
            departments=[dict(department='Authority '+str(i),kind='Assets' if i==2 else 'Finance' if i==3 else 'General',
                mandatory=1,approver=u,checklist='Synthetic handover checked') for i,u in enumerate(users)])
        c.save_settings(cfg,c.settings()['revision'])
        with patch.object(frappe,'sendmail') as mail:
            doc=c.create(source.employee.name,str(source.exit.last_working_date),'Synthetic complete exit')
            doc=c.act(doc['name'],doc['revision'],'handover',values=dict(note='Assets and work returned'))
            for i,user in enumerate(users):
                frappe.set_user(user)
                doc=c.act(doc['name'],doc['revision'],'clear',str(i),dict(note='Reviewed',checks=['Synthetic handover checked']))
            frappe.set_user('Administrator')
            doc=c.act(doc['name'],doc['revision'],'finalize',values=dict(note='HR review',formalities=[True]*4))
            with self.assertRaises(frappe.ValidationError):e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Too early',signature='Synthetic HR',consent=1))
            entry=source.fixture._payroll_entry()
            entry.employee=source.employee.name;entry.save()
            self.assertEqual(entry.calculate_salary_days(),[source.employee.name])
            slips=entry.generate_salary_slips();entry.submit_payroll()
            frappe.set_user(users[0])
            doc=e.act(doc['name'],doc['revision'],'save_settlement',dict(note='Reviewed calculation',salary_slip=slips[0],items=[dict(description='Test adjustment',category='Earning',amount=2000,notes='Documented synthetic calculation'),dict(description='Test advance',category='Deduction',amount=500,notes='Documented synthetic recovery')]))
            frappe.set_user('Administrator')
            doc=e.act(doc['name'],doc['revision'],'approve_settlement',dict(note='Independent approval'))
            self.assertEqual(doc['exit_completion']['status'],'Settlement Approved')
            slip=employee_gateway.get_doc('Salary Slip',slips[0])
            self.assertEqual(doc['exit_completion']['net_payable'],slip.net_pay+1500)
            doc=e.act(doc['name'],doc['revision'],'confirm_payment',dict(note='Synthetic evidence only - no real money moved',payment_reference='TEST-NO-TRANSFER',payment_date=today()))
            self.assertEqual(doc['exit_completion']['status'],'Completed')
            self.assertEqual(employee_gateway.get_doc('Employee HRO',source.employee.name).status,'Exited')
            doc=e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Reviewed synthetic letter',signature='Synthetic HR',consent=1))
            self.assertEqual(doc['exit_completion']['letter_status'],'Issued')
            from sr_hrms.services.profile_documents import overview
            self.assertTrue(any(row['label']=='Relieving Letter' for row in overview(source.employee.name)['letters']))
            mail.assert_not_called()
