import unittest
from unittest.mock import patch

import frappe
from sr_hrms.services import payroll_center as pc
from sr_hrms.tests.payroll import test_payroll
from sr_hrms.tests.shared.base import FrappeTestCase


class CenterUnits(unittest.TestCase):
    def test_auto_alert(self):
        marks = [frappe._dict(employee=i, attendance_date='2026-10-01', source='Automatic',
                    attendance_status='Absent' if i<8 else 'Present') for i in range(10)]
        self.assertEqual(pc.attendance_summary(marks, 80)[1][0]['count'],8)
        self.assertFalse(pc.attendance_summary(marks, 81)[1])
        marks[0].source='Manual'
        self.assertFalse(pc.attendance_summary(marks, 80)[1])

    def test_prior_zero_and_change(self):
        self.assertTrue(pc.compare_pay(dict(net_pay=110), dict(net_pay=100), 10)['review'])
        self.assertFalse(pc.compare_pay(dict(net_pay=91), dict(net_pay=100), 10)['review'])
        self.assertTrue(pc.compare_pay(dict(net_pay=20), dict(net_pay=0), 10)['review'])
        self.assertFalse(pc.compare_pay(dict(net_pay=12), None, 10))

    def test_route(self):
        opts=frappe._dict(chain=[('a','Design',0),('b',None,101),('c',None,100),('a',None,0)])
        self.assertEqual(pc._routing(opts,[frappe._dict(department='Design',expected=dict(net_pay=100))]),['a','c'])

    def test_spreadsheet(self):
        for value in ['=1','+1','@x','  -1']:
            self.assertTrue(pc._cell(value).startswith("'"))

    def test_payment_hold(self):
        record=frappe._dict(status='Submitted')
        info=dict(rows=[frappe._dict(employee='A',payment='Pending',payment_hold=True)])
        with self.assertRaises(frappe.ValidationError):
            pc._payment(record,{},info,'A','Paid','blocked')

    def test_bad_month(self):
        for month in [None,'2026-13','2026-00','12/2026',{}]:
            with self.assertRaises(frappe.ValidationError):
                pc.dates(month)


class CenterIntegration(FrappeTestCase):
    def setUp(self):
        f=self.f=test_payroll.TestPayroll(methodName='runTest')
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.emp=f._employee_with_payroll()
        self.owner=f.company.name
        self.month=str(f.period_start)[:7]
        self.ids=[self.emp.name]
        for module in (pc,pc.checks):
            p=patch.object(module,'site_company',return_value=self.owner)
            p.start()
            self.addCleanup(p.stop)
        self.payment=frappe.db.get_value('Employee Payroll Profile',{'employee':self.emp.name})
        frappe.db.set_value('Employee Payroll Profile',self.payment,'payment_mode','Cash')

    def create(self):
        from sr_hrms.tests.shared.factories import close_attendance_period
        doc=frappe.get_doc(dict(doctype='Attendance Period',company=self.owner,period_name=frappe.generate_hash(),
            from_date=self.f.period_start,to_date=self.f.period_end,employee_scope='Selected Employees',
            scope_employees=[dict(employee=self.emp.name)])).insert()
        close_attendance_period(doc)
        review=pc.review(self.month,self.ids)
        self.assertFalse(review['issues'],review['issues'])
        self.name=pc.proceed(self.month,self.ids,review['token'],'calculate','Verified')['name']

    def step(self,step,**kwargs):
        info=pc.detail(self.name)
        return pc.action(self.name,info['token'],step,'Test evidence',**kwargs)

    def test_full_batch(self):
        self.create()
        old=pc.detail(self.name)
        self.assertFalse(old['issues'],old['issues'])
        self.step('generate')
        with self.assertRaises(frappe.ValidationError):
            pc.action(self.name,old['token'],'generate')
        with self.assertRaises(frappe.ValidationError):
            pc.guard(self.name,self.owner)
        self.step('submit')
        with self.assertRaises(frappe.ValidationError):
            self.step('lock')
        for target in ('Processing','Failed','Pending','Paid'):
            self.step('payment',employee=self.emp.name,target=target)
        self.step('lock')
        self.assertEqual(pc.detail(self.name)['status'],'Paid/Locked')

    def test_recalculate(self):
        self.create()
        self.step('generate')
        frappe.db.set_value('Employee Payroll Profile',self.payment,'remarks','new')
        self.assertTrue(pc.detail(self.name)['stale'])
        with self.assertRaises(frappe.ValidationError):
            self.step('submit')
        self.step('correct')
        self.assertEqual(pc.detail(self.name)['status'],'Calculated')
        self.step('generate')
        self.step('submit')
        new=self.step('reverse')['name']
        self.assertEqual(pc.detail(new)['status'],'Calculated')
        self.assertEqual(pc.detail(self.name)['status'],'Reversed')

    def test_access(self):
        frappe.set_user('Guest')
        try:
            with self.assertRaises(frappe.PermissionError):
                pc.overview(self.month)
        finally:
            frappe.set_user('Administrator')

    def test_pending(self):
        info=pc.review(self.month,self.ids)
        self.assertEqual(info['status'],'Not started')
        with self.assertRaises(frappe.ValidationError):
            pc.proceed(self.month,self.ids,'old','close','Seen')
        with self.assertRaises(frappe.ValidationError):
            pc.review(self.month,self.ids*2)

    def test_bank_file_and_duplicate(self):
        frappe.db.set_value('Employee Payroll Profile', self.payment, 'payment_mode','Bank Transfer')
        from frappe.utils.password import set_encrypted_password
        set_encrypted_password('Employee',self.emp.name,'00123456789',fieldname='custom_sr_bank_account_number')
        frappe.db.set_value('Employee',self.emp.name,'custom_sr_ifsc','TEST0001234')
        self.create()
        self.step('generate')
        self.step('submit')
        before=pc.detail(self.name)
        with patch.object(frappe.local,'response',frappe._dict()) as response:
            pc.bank_file(self.name,before['token'])
            self.assertIn(b'00123456789',response.filecontent)
        latest=pc.detail(self.name)
        self.assertEqual(latest['rows'][0].payment,'File generated')
        with self.assertRaises(frappe.ValidationError):
            pc.bank_file(self.name,latest['token'])
        with self.assertRaises(frappe.ValidationError):
            self.step('reverse')
        self.step('payment',employee=self.emp.name,target='Failed')
        self.step('payment',employee=self.emp.name,target='Pending')

    def test_approval_required(self):
        cfg=frappe._dict(center_rules=True,approval_steps=[frappe._dict(approver='Administrator')])
        with patch.object(pc,'settings_for',return_value=cfg):
            with self.assertRaises(frappe.ValidationError):
                pc.guard_creation(frappe._dict(company=self.owner,payroll_type='Regular'))
            self.create()
            with self.assertRaises(frappe.ValidationError):
                self.step('generate')
            with self.assertRaises(frappe.PermissionError):
                self.step('approve')

    def test_month_cutoff_and_selection(self):
        with patch.object(pc,'today',return_value=self.f.period_end):
            with self.assertRaises(frappe.ValidationError):
                pc.review(self.month,self.ids)
        with patch.object(pc,'settings_for',return_value=frappe._dict(center_rules=True,all_together=True)):
            with self.assertRaises(frappe.ValidationError):
                pc.review(self.month,['not-an-employee'])

    def test_hold_and_repair(self):
        cfg=frappe._dict(center_rules=True,hold_bank=True,payroll_checks=True)
        frappe.db.set_value('Employee Payroll Profile',self.payment,'payment_mode','Bank Transfer')
        with patch.object(pc,'settings_for',return_value=cfg),patch.object(pc.checks,'settings_for',return_value=cfg):
            self.create()
            self.step('generate')
            self.step('submit')
            with self.assertRaises(frappe.ValidationError):
                self.step('payment',employee=self.emp.name,target='Paid')
            from frappe.utils.password import set_encrypted_password
            set_encrypted_password('Employee',self.emp.name,'00123456789',fieldname='custom_sr_bank_account_number')
            frappe.db.set_value('Employee',self.emp.name,'custom_sr_ifsc','TEST0001234')
            self.step('payment',employee=self.emp.name,target='Paid')
            self.step('lock')


    def test_two_independent_approvers(self):
        from sr_hrms.tests.shared.factories import create_user, assign_company
        managers=[create_user('HR HRO') for _ in range(2)]
        for manager in managers:
            assign_company(manager,self.f.company)
        cfg=frappe._dict(center_rules=True,approval_steps=[frappe._dict(approver=m.name) for m in managers])
        with patch.object(pc,'settings_for',return_value=cfg):
            self.create()
            try:
                frappe.set_user(managers[1].name)
                with self.assertRaises(frappe.PermissionError):
                    self.step('approve')
                for manager in managers:
                    frappe.set_user(manager.name)
                    self.assertEqual(pc.detail(self.name)['next_approver'],manager.name)
                    self.step('approve')
            finally:
                frappe.set_user('Administrator')
            self.assertFalse(pc.detail(self.name)['next_approver'])
            self.step('generate')


    def test_overview_avoids_write_locks(self):
        original = frappe.db.sql
        def read_only(query, *args, **kwargs):
            self.assertNotIn('FOR UPDATE', str(query).upper())
            return original(query, *args, **kwargs)

        with patch.object(frappe.db, 'sql', side_effect=read_only):
            data = pc.overview(self.month)
        self.assertTrue(data['rows'][0].expected)


    def test_last_day_draft_and_next_day_submit(self):
        from datetime import datetime, timedelta
        last = self.f.period_end
        stamp = datetime.combine(last, datetime.min.time())
        cfg = frappe._dict(center_rules=True, last_day_run=True)
        with patch('frappe.utils.data.now_datetime', return_value=stamp) as clock, \
             patch.object(pc.checks, 'settings_for', return_value=cfg):
            self.assertTrue(pc.overview(self.month)['last_day'])
            self.create()
            self.step('generate')
            self.assertFalse(pc.detail(self.name)['can_submit'])
            with self.assertRaises(frappe.ValidationError):
                self.step('submit')
            clock.return_value = stamp + timedelta(days=1)
            self.step('submit')
            self.assertEqual(pc.detail(self.name)['status'], 'Submitted')

    def test_upcoming_joiner_preview_respects_last_day_setting(self):
        from datetime import timedelta

        end = self.f.period_end
        as_of = end - timedelta(days=2)
        frappe.db.set_value('Employee', self.emp.name, 'date_of_joining', end)
        with patch.object(pc, 'today', return_value=as_of), patch.object(pc.checks, 'today', return_value=as_of):
            for enabled in (False, True):
                config = frappe._dict(last_day_run=enabled)
                with patch.object(pc.checks, 'center_config', return_value=config):
                    row = pc.overview(self.month)['rows'][0]
                    self.assertEqual(row.preview_date, end if enabled else end + timedelta(days=1))
                    self.assertEqual(row.joined, end)
                    self.assertNotIn(row.preview_note, row.warnings)
                    self.assertIsNone(row.expected)
                    self.assertEqual(row.result, 'Blocked' if row.errors else 'Review' if row.warnings else 'Upcoming')

    def test_unelapsed_days_are_neither_absent_nor_unpaid(self):
        from datetime import timedelta
        as_of = self.f.period_start + timedelta(days=12)
        with patch.object(pc.checks, 'today', return_value=as_of):
            row = pc.overview(self.month)['rows'][0]
            self.assertEqual(row.pending_days, (self.f.period_end - as_of).days + 1)
            self.assertEqual(row.days['absent_days'], 0)
            self.assertEqual(row.days['unpaid_days'], 0)
            self.assertEqual(row.projected['gross_pay'], 100000)
            self.assertLess(row.expected['gross_pay'], row.projected['gross_pay'])


class PayrollSafeguards(unittest.TestCase):
    def test_company_bank_format_is_optional(self):
        cfg = frappe._dict(bank_controls=True, bank_min=9, bank_max=18, bank_numeric=True, bank_ifsc=True)
        for account in ('1', 'A-1', '1'*100, '0'*10, '12345678', '1'*19, 'A123456789'):
            self.assertTrue(pc.checks.bank_errors(account, 'TEST0001234', True, cfg))
        for account in ('000000001','1'*18):
            self.assertFalse(pc.checks.bank_errors(account, 'TEST0001234', True, cfg))
        self.assertTrue(pc.checks.bank_errors('000000001', '', True, cfg))
        cfg.bank_ifsc = False
        self.assertFalse(pc.checks.bank_errors('000000001', '', True, cfg))
        self.assertFalse(pc.checks.bank_errors('00112233', 'TEST0001234'))

    def test_month_lengths_and_config_isolation(self):
        for month in ('2027-02', '2028-02', '2026-11', '2026-12'):
            start, end = pc.dates(month)
            cfg = frappe._dict(center_rules=True, last_day_run=True)
            with patch.object(pc.checks, 'settings_for', side_effect=lambda c: cfg if c == 'Enabled' else None), \
                 patch.object(pc.checks, 'today', return_value=end):
                self.assertTrue(pc.checks.last_day_enabled('Enabled', end))
                self.assertFalse(pc.checks.last_day_enabled('Other', end))
                self.assertFalse(pc.checks.last_day_enabled('Enabled', start))
                self.assertEqual(pc.checks.cutoff('Enabled',end),end)

    def test_exported_payment_needs_failure_before_retry(self):
        row = frappe._dict(employee='A',payment='File generated',payment_hold=False)
        for target in ('On hold', 'Pending'):
            with self.assertRaises(frappe.ValidationError):
                pc._payment(frappe._dict(status='Submitted'), {}, dict(rows=[row]), 'A', target, 'test')


class OverviewPaging(unittest.TestCase):
    def test_mixed_roster(self):
        start, end = pc.dates('2026-12')
        for step in (1, 8, 1000):
            roster = [frappe._dict(status='Active' if i % step == 0 else 'Pending Onboarding')
                      for i in range(664)]
            offset = pages = 0
            while offset < len(roster):
                size = pc._page_size(roster, offset, start, end)
                self.assertTrue(0 < size <= 200)
                self.assertLessEqual(sum(r.status == 'Active' for r in roster[offset:offset+size]), 25)
                offset += size
                pages += 1
            self.assertEqual(offset, len(roster))
            self.assertEqual(pages, 27 if step == 1 else 4)

    def test_policy_scope_restores_and_isolates(self):
        from sr_hrms.services import hr_policy
        with patch('frappe.db.exists', return_value=False), patch('frappe.get_all', return_value=[]) as lookup:
            with hr_policy.preview_policy_scope('A'):
                self.assertIsNone(hr_policy.policy_for('A', '2026-12-01'))
                lookup.assert_not_called()
                hr_policy.policy_for('B', '2026-12-01')
                self.assertEqual(lookup.call_count, 1)
            hr_policy.policy_for('A', '2026-12-01')
            self.assertEqual(lookup.call_count, 2)
        with patch('frappe.db.exists', return_value=True), patch('frappe.get_all', return_value=[]) as lookup:
            with hr_policy.preview_policy_scope('A'):
                hr_policy.policy_for('A', '2026-12-01')
                lookup.assert_called_once()
