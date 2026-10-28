import unittest
import frappe
from frappe.utils import today,add_days
from sr_hrms.services import employee_requests as r
from sr_hrms.tests.test_performance import PerformanceTests

class EmployeeRequestTests(unittest.TestCase):
    def setUp(self):
        self.fixture=PerformanceTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.emp=self.fixture.employee;self.user=self.fixture.user;self.approver=self.fixture.hr
        self.emp.db_set('status','Active')
        r.save_settings(dict(loan_approver=self.approver,transfer_approver=self.approver,hr_approver='Administrator',max_loan=10000,max_installments=12),r.settings()['revision'])
    def loan(self,**kwargs):
        v=dict(employee=self.emp.name,kind='Loan',amount=1000,installments=3,reason='Synthetic loan');v.update(kwargs)
        return r.create(v)
    def cheque(self):
        return dict(cheque_number='001234',cheque_bank='Test Bank',cheque_holder=self.emp.employee_name,cheque_received_date=today(),cheque_received_consent=1)
    def action(self,doc,action,**kwargs):
        if action=='approve' and doc['kind']=='Loan' and doc['status']=='Pending HR':kwargs=dict(self.cheque(),**kwargs)
        return r.act(doc['name'],doc['revision'],action,dict(note='Synthetic decision',**kwargs))
    def approve(self,doc):
        frappe.set_user(self.approver);doc=self.action(doc,'approve');self.assertEqual(doc['status'],'Pending HR');frappe.set_user('Administrator');return self.action(doc,'approve')
    def test_loan_lifecycle_and_exact_schedule(self):
        frappe.set_user(self.user);doc=self.loan();doc=self.approve(doc)
        doc=self.action(doc,'disburse',reference='TEST-PAY',date=today())
        from decimal import Decimal
        self.assertEqual(sum(Decimal(x['amount']) for x in doc['details']['schedule']),Decimal('1000'))
        doc=self.action(doc,'repay',reference='TEST-1',date=today(),amount=300)
        self.assertEqual(doc['details']['balance'],'700.00')
        doc=self.action(doc,'repay',reference='TEST-2',date=today(),amount=700)
        self.assertEqual(doc['status'],'Disbursed')
        self.assertNotIn('repay',doc['actions'])
        doc=self.action(doc,'return_cheque',date=today(),reference='HANDOVER-1',return_consent=1)
        self.assertNotIn('acknowledge_cheque',doc['actions'])
        frappe.set_user(self.user)
        doc=self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)
        self.assertEqual(doc['status'],'Closed')
        self.assertEqual(doc['details']['cheque_acknowledgement']['actor'],self.user)

    def test_scheduler_applies_due_transfer_once_and_restores_user(self):
        doc=self.approve(self.transfer())
        frappe.set_user(self.user)
        r.apply_due_transfers()
        self.assertEqual(frappe.session.user,self.user)
        result=r.get(doc['name'])
        self.assertEqual(result['status'],'Completed')
        self.emp.reload();self.assertEqual(self.emp.department,result['details']['to_department'])
        r.apply_due_transfers()
        self.assertEqual(r.get(doc['name'])['revision'],result['revision'])

    def test_scheduler_skips_future_and_unapproved(self):
        doc=self.transfer();r.apply_due_transfers()
        self.assertEqual(r.get(doc['name'])['status'],'Pending TL')
        self.action(doc,'cancel')
        doc=self.approve(self.transfer(add_days(today(),2)));r.apply_due_transfers()
        self.assertEqual(r.get(doc['name'])['status'],'Approved')

    def test_scheduler_conflict_is_visible_and_not_retried_endlessly(self):
        doc=self.approve(self.transfer());self.emp.db_set('department',None)
        r.apply_due_transfers();result=r.get(doc['name'])
        self.assertEqual(result['status'],'Approved')
        self.assertTrue(result['details']['application_error'])
        r.apply_due_transfers();self.assertEqual(r.get(doc['name'])['revision'],result['revision'])
        self.emp.db_set('department',doc['details']['from_department'])
        result=self.action(result,'apply')
        self.assertEqual(result['status'],'Completed')
        self.assertNotIn('application_error',result['details'])

    def test_scheduler_rolls_back_employee_when_persistence_fails(self):
        from unittest.mock import patch
        doc=self.approve(self.transfer());original=self.emp.department
        with patch.object(r,'persist',side_effect=RuntimeError('Synthetic persistence failure')):
            r.apply_due_transfers()
        self.emp.reload();self.assertEqual(self.emp.department,original)
        result=r.get(doc['name']);self.assertEqual(result['status'],'Approved')
        self.assertTrue(result['details']['application_error'])

    def test_scheduler_skips_cancelled_and_blocks_inactive_employee(self):
        doc=self.approve(self.transfer());self.action(doc,'cancel');r.apply_due_transfers()
        self.assertEqual(r.get(doc['name'])['status'],'Cancelled')
        doc=self.approve(self.transfer());self.emp.db_set('status','Left')
        r.apply_due_transfers();result=r.get(doc['name'])
        self.assertEqual(result['status'],'Approved')
        self.assertTrue(result['details']['application_error'])
    def test_authorization_and_stale_revision(self):
        doc=self.loan()
        for user in [self.fixture.other,'Guest']:
            frappe.set_user(user)
            with self.assertRaises(frappe.PermissionError):r.get(doc['name'])
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'approve')
        doc=self.action(doc,'cancel')
        with self.assertRaises(frappe.ValidationError):r.act(doc['name'],doc['revision']-1,'cancel',dict(note='stale'))
    def test_limits_duplicates_and_invalid_amounts(self):
        for amount in [-1,0,'NaN','Infinity',10001]:
            with self.assertRaises(frappe.ValidationError):self.loan(amount=amount)
        with self.assertRaises(frappe.ValidationError):self.loan(installments=13)
        self.loan()
        with self.assertRaises(frappe.ValidationError):self.loan()
    def test_receipt_replay_overpayment_and_dates(self):
        doc=self.approve(self.loan());doc=self.action(doc,'disburse',reference='TEST-PAY',date=today())
        for amount,date in [(1001,today()),(10,add_days(today(),1))]:
            with self.assertRaises(frappe.ValidationError):self.action(doc,'repay',reference='X',date=date,amount=amount)
        doc=self.action(doc,'repay',reference='TEST-1',date=today(),amount=100)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'repay',reference='TEST-1',date=today(),amount=100)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'cancel')
    def test_direct_mutation_and_settings_permissions(self):
        doc=self.loan();native=frappe.get_doc(r.REQUEST,doc['name']);native.status='Approved'
        with self.assertRaises(frappe.PermissionError):native.save(ignore_permissions=True)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):r.save_settings({},0)
        visible=r.overview();self.assertIsNone(visible['settings']);self.assertEqual(len(visible['rows']),1)
    def transfer(self,date=None):
        target=frappe.get_doc(dict(doctype='Department',department_name='Synthetic transfer '+frappe.generate_hash(length=8),company=self.emp.company,is_group=0)).insert(ignore_permissions=True)
        return r.create(dict(employee=self.emp.name,kind='Department Transfer',department=target.name,effective_date=date or today(),reason='Synthetic transfer'))
    def test_transfer_applies_only_after_approval_and_preserves_history(self):
        doc=self.transfer()
        with self.assertRaises(frappe.PermissionError):self.action(doc,'apply')
        original=self.emp.department;doc=self.approve(doc);doc=self.action(doc,'apply')
        self.assertEqual(doc['status'],'Completed');self.emp.reload();self.assertEqual(self.emp.department,doc['details']['to_department'])
        self.assertEqual(doc['details']['from_department'],original)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'apply')
    def test_future_transfer_and_changed_department(self):
        doc=self.approve(self.transfer(add_days(today(),3)))
        with self.assertRaises(frappe.ValidationError):self.action(doc,'apply')
        self.action(doc,'cancel');doc=self.approve(self.transfer())
        self.emp.db_set('department',None)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'apply')
    def test_self_approval_and_disabled_approver(self):
        r.save_settings(dict(loan_approver=self.user,transfer_approver=self.user,hr_approver='Administrator',max_loan=10000,max_installments=12),r.settings()['revision'])
        with self.assertRaises(frappe.ValidationError):self.loan()
        frappe.db.set_value('User',self.user,'enabled',0)
        with self.assertRaises(frappe.ValidationError):self.loan()

    def test_open_loan_blocks_exit_until_resolved(self):
        doc=self.loan()
        with self.assertRaises(frappe.ValidationError):r.assert_exit_ready(self.emp.name)
        self.action(doc,'cancel');r.assert_exit_ready(self.emp.name)

    def test_ctc_mismatch_and_numeric_validation(self):
        from sr_hrms.services.appointments import validate_ctc
        validate_ctc(dict(annual_ctc='INR 3,12,000',monthly_ctc='26000'))
        for annual,monthly in [('400000','36000'),('NaN','1'),('-12','-1')]:
            with self.assertRaises(frappe.ValidationError):validate_ctc(dict(annual_ctc=annual,monthly_ctc=monthly))

    def test_reassign_revokes_previous_approver_and_notifies_new(self):
        doc=self.loan();new=self.fixture.make_user('HR HRO')
        doc=self.action(doc,'reassign',approver=new)
        frappe.set_user(self.approver)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'approve')
        frappe.set_user(new);doc=self.action(doc,'approve');self.assertEqual(doc['status'],'Pending HR')
        self.assertTrue(frappe.db.exists('Notification Log',dict(for_user=new,subject='Loan request: Pending Finance')))

    def test_sequential_finance_then_hr_and_no_stage_bypass(self):
        doc=self.loan()
        self.assertEqual(doc['status'],'Pending Finance')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'approve')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'disburse',reference='X',date=today())
        frappe.set_user(self.approver);doc=self.action(doc,'approve')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'approve')
        frappe.set_user('Administrator');doc=self.action(doc,'approve')
        self.assertEqual([a['stage'] for a in doc['details']['approvals']],['Finance','HR'])
        self.assertEqual(doc['status'],'Approved')

    def test_designation_only_transfer_and_tl_hr_sequence(self):
        role=frappe.get_doc(dict(doctype='Designation',designation_name='Synthetic role '+frappe.generate_hash(length=8))).insert(ignore_permissions=True)
        doc=r.create(dict(employee=self.emp.name,kind='Department Transfer',designation=role.name,effective_date=today(),reason='Promotion test'))
        self.assertEqual(doc['status'],'Pending TL');original=self.emp.department
        doc=self.approve(doc);doc=self.action(doc,'apply');self.emp.reload()
        self.assertEqual(self.emp.designation,role.name);self.assertEqual(self.emp.department,original)
        self.assertEqual([a['stage'] for a in doc['details']['approvals']],['TL','HR'])

    def test_hr_rejection_stops_application_and_same_approver_blocked(self):
        doc=self.transfer();frappe.set_user(self.approver);doc=self.action(doc,'approve')
        frappe.set_user('Administrator');doc=self.action(doc,'reject')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'apply')
        with self.assertRaises(frappe.ValidationError):r.save_settings(dict(loan_approver=self.approver,transfer_approver=self.approver,hr_approver=self.approver,max_loan=10000,max_installments=12),r.settings()['revision'])

    def test_precision_and_fractional_installments_are_rejected(self):
        for amount in ['1000.005','1.001','1e-3']:
            with self.assertRaises(frappe.ValidationError):self.loan(amount=amount)
        for count in ['2.9','NaN','Infinity']:
            with self.assertRaises(frappe.ValidationError):self.loan(installments=count)
        self.assertEqual(str(r.money('1000.00')),'1000.00')

    def test_notifications_are_in_dashboard_and_replay_safe(self):
        doc=self.loan()
        filters=dict(reference_doctype=r.REQUEST,reference_name=doc['name'],recipient=self.approver)
        rows=frappe.get_all('HR Message',filters=filters,fields=['name','email_status','message'])
        self.assertEqual(len(rows),1);self.assertEqual(rows[0].email_status,'Skipped')
        self.assertIn(doc['name'],rows[0].message)
        self.assertTrue(frappe.db.exists('Notification Log',rows[0].name))
        self.assertEqual(frappe.db.get_value('Notification Log',rows[0].name,'link'),'/app/employee-requests?request='+doc['name'])

    def test_pagination_search_and_counts_preserve_scope(self):
        from unittest.mock import patch
        baseline = r.overview(page_length=1)
        doc=self.loan()
        self.action(doc,'cancel');second=self.loan()
        first=r.overview(page_length=1);next_page=r.overview(start=1,page_length=1)
        self.assertEqual(first['total'],baseline['total']+2)
        self.assertEqual(first['stats']['pending'],baseline['stats']['pending']+1)
        self.assertNotEqual(first['rows'][0]['name'],next_page['rows'][0]['name'])
        found=r.overview(search=doc['name']);self.assertEqual(found['total'],1)
        self.assertEqual(found['rows'][0]['name'],doc['name'])
        frappe.set_user(self.fixture.other)
        self.assertEqual(r.overview(search=doc['name'])['total'],0)

    def test_configurable_email_routes_each_approval_stage(self):
        from unittest.mock import patch
        cfg=r.settings();cfg['email_notifications']=1
        r.save_settings(cfg,cfg['revision'])
        with patch('sr_hrms.services.people_notifications.queue_email') as mail:
            doc=self.loan()
            self.assertEqual(mail.call_args.args[0].recipient,self.approver)
            frappe.set_user(self.approver);doc=self.action(doc,'approve')
            self.assertEqual(mail.call_args.args[0].recipient,'Administrator')
            frappe.set_user('Administrator');doc=self.action(doc,'approve')
            self.assertEqual(mail.call_args.args[0].recipient,self.user)
            self.assertEqual(mail.call_count,3)

    def test_approval_failure_rolls_back_and_retry_records_one_decision(self):
        from unittest.mock import patch
        doc = self.loan()
        frappe.set_user(self.approver)
        frappe.db.savepoint('request_approval_failure')
        with patch('sr_hrms.services.people_notifications.send_once', side_effect=RuntimeError('Synthetic queue outage')):
            with self.assertRaises(RuntimeError):
                self.action(doc, 'approve')
        # Match the request transaction boundary: an HTTP exception rolls back.
        frappe.db.rollback(save_point='request_approval_failure')
        stored = r.get(doc['name'])
        self.assertEqual(stored['revision'], doc['revision'])
        self.assertEqual(stored['status'], 'Pending Finance')
        self.assertEqual(stored['details']['approvals'], [])
        applied = self.action(stored, 'approve')
        self.assertEqual(applied['status'], 'Pending HR')
        self.assertEqual(len(applied['details']['approvals']), 1)
        with self.assertRaises(frappe.ValidationError):
            self.action(stored, 'approve')
        self.assertEqual(len(r.get(doc['name'])['details']['approvals']), 1)

    def test_security_cheque_required_and_cannot_be_overwritten(self):
        doc=self.loan();frappe.set_user(self.approver)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'record_cheque',**self.cheque())
        doc=self.action(doc,'approve')
        self.assertEqual(doc['status'],'Pending HR')
        self.assertNotIn('security_cheque',doc['details'])
        frappe.set_user('Administrator')
        with self.assertRaises(frappe.ValidationError):r.act(doc['name'],doc['revision'],'approve',dict(note='Missing cheque'))
        for number in ('123', 'ABCDEF', '1234567'):
            values=self.cheque();values['cheque_number']=number
            with self.assertRaises(frappe.ValidationError):r.act(doc['name'],doc['revision'],'record_cheque',dict(note='Invalid',**values))
        values=self.cheque();values['cheque_received_consent']=0
        with self.assertRaises(frappe.ValidationError):r.act(doc['name'],doc['revision'],'record_cheque',dict(note='No consent',**values))
        doc=self.action(doc,'record_cheque',**self.cheque())
        self.assertEqual(doc['details']['security_cheque']['number'],'001234')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'record_cheque',**self.cheque())

    def test_cheque_return_and_acknowledgement_guards(self):
        doc=self.approve(self.loan());doc=self.action(doc,'disburse',date=today(),reference='PAY')
        with self.assertRaises(frappe.PermissionError):self.action(doc,'return_cheque',date=today(),reference='RETURN',return_consent=1)
        doc=self.action(doc,'repay',date=today(),reference='FULL',amount=1000)
        with self.assertRaises(frappe.ValidationError):r.assert_exit_ready(self.emp.name)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'return_cheque',date=add_days(today(),1),reference='RETURN',return_consent=1)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'return_cheque',date=today(),reference='RETURN',return_consent=0)
        doc=self.action(doc,'return_cheque',date=today(),reference='RETURN',return_consent=1)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=0)
        with self.assertRaises(frappe.ValidationError):self.action(doc,'acknowledge_cheque',signature='Someone else',consent=1)
        stale=doc;doc=self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)
        with self.assertRaises(frappe.ValidationError):self.action(stale,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)
        with self.assertRaises(frappe.PermissionError):self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)

    def test_cancelled_loan_still_returns_cheque_before_exit(self):
        doc=self.approve(self.loan());doc=self.action(doc,'cancel')
        self.assertIn('return_cheque',doc['actions'])
        with self.assertRaises(frappe.ValidationError):r.assert_exit_ready(self.emp.name)
        doc=self.action(doc,'return_cheque',date=today(),reference='CANCEL-RETURN',return_consent=1)
        frappe.set_user(self.user)
        doc=self.action(doc,'acknowledge_cheque',signature=self.emp.employee_name,consent=1)
        self.assertEqual(doc['status'],'Cancelled')
        frappe.set_user('Administrator');r.assert_exit_ready(self.emp.name)

    def test_legacy_pending_hr_cannot_skip_cheque(self):
        import json
        doc=self.loan()
        stored=frappe.get_doc(r.REQUEST,doc['name']);stored.status='Pending HR';stored.approver='Administrator';r.save(stored)
        doc=r.get(doc['name'])
        with self.assertRaises(frappe.ValidationError):r.act(doc['name'],doc['revision'],'approve',dict(note='Missing cheque'))
        doc=self.action(doc,'record_cheque',**self.cheque())
        frappe.set_user('Administrator');doc=self.action(doc,'approve');self.assertEqual(doc['status'],'Approved')
