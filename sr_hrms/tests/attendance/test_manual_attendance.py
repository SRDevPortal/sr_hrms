import frappe
from sr_hrms.services import employee_gateway
from unittest.mock import patch
from frappe.utils import add_days, today, getdate, get_datetime
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user
from sr_hrms.api.manual_attendance import get_rows, review_changes
from sr_hrms.services.attendance.processor import process_employee_attendance


class TestManualAttendance(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company=create_company('Manual table')
        self.employee=create_employee(self.company,create_company_masters(self.company))
        self.day=add_days(today(),-1)
        self.policy=employee_gateway.get_doc(dict(doctype='Attendance Policy',company=self.company.name,
            policy_name=frappe.generate_hash(length=8),minimum_hours_present=8,minimum_hours_half_day=4,full_day_work_percentage=70)).insert()
        self.shift=employee_gateway.get_doc(dict(doctype='Shift Type',company=self.company.name,shift_name=frappe.generate_hash(length=8),
            attendance_policy=self.policy.name,start_time='09:00',end_time='18:00')).insert()
        self.schedule=employee_gateway.get_doc(dict(doctype='Work Schedule',company=self.company.name,schedule_name=frappe.generate_hash(length=8),
            schedule_type='Weekly',cycle_length_weeks=1,default_shift_type=self.shift.name,
            schedule_days=[dict(day_of_week=d,cycle_week_number=1,is_working_day=1,expected_working_hours=8,shift_type=self.shift.name)
            for d in ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday']])).insert()
        employee_gateway.get_doc(dict(doctype='Work Schedule Assignment',employee=self.employee.name,work_schedule=self.schedule.name,
            from_date=self.employee.current_company_joining_date,status='Active')).insert()
        # Administrator must still explicitly resolve the fixture company.
        self.scope_patch=patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.company.name)
        self.scope_patch.start()

    def tearDown(self):
        self.scope_patch.stop()
        frappe.set_user('Administrator')

    def change(self,**kw):
        result=dict(employee=self.employee.name,modified=None,status='Present',reason='HR HRO verified attendance',manual_in='',manual_out='')
        result.update(kw)
        return result

    def test_malformed_times_return_row_errors_without_saving_or_notifying(self):
        bad_values = ['not-a-date', self.day+' 25:00:00', '2026-02-30 10:00:00',
                      '17:00:00', self.day, self.day+' 10:00:00+05:30', {'time': '10:00'}, 123]
        with patch('frappe.sendmail') as email, patch('sr_hrms.services.people_notifications.send_once') as notify:
            for field, label in [('manual_in', 'IN'), ('manual_out', 'OUT')]:
                for value in bad_values:
                    for save in (0, 1):
                        with self.subTest(field=field, value=value, save=save):
                            args=self.change(manual_in=self.day+' 09:00:00', manual_out=self.day+' 18:00:00')
                            args[field]=value
                            result=review_changes(self.day, [args], save)
                            self.assertEqual(result['saved'], 0)
                            self.assertEqual(result['errors'][0]['employee'], self.employee.name)
                            self.assertIn('valid '+label+' date and time', result['errors'][0]['message'])
            self.assertFalse(employee_gateway.exists('Attendance', {'employee': self.employee.name}))
            email.assert_not_called(); notify.assert_not_called()

    def test_invalid_time_prevents_partial_batch_save(self):
        second=create_employee(self.company, create_company_masters(self.company))
        employee_gateway.get_doc(dict(doctype='Work Schedule Assignment', employee=second.name,
            work_schedule=self.schedule.name, from_date=second.current_company_joining_date, status='Active')).insert()
        valid=self.change(manual_in=self.day+' 09:00:00', manual_out=self.day+' 18:00:00')
        invalid=dict(valid, employee=second.name, manual_out='not-a-date')
        result=review_changes(self.day, [valid, invalid], 1)
        self.assertEqual(result['saved'], 0)
        self.assertEqual(result['errors'][0]['employee'], second.name)
        for employee in (self.employee.name, second.name):
            self.assertFalse(employee_gateway.exists('Attendance', {'employee': employee}))

    def test_calculated_absent_preserves_times_and_does_not_allow_explicit_absent(self):
        self.policy.update(dict(minimum_hours_present=9, minimum_hours_half_day=5,
            full_day_work_percentage=0, duration_comparison='Exact duration'))
        self.policy.save()
        args=self.change(status='Calculate from times',manual_in=self.day+' 10:00:00',
            manual_out=self.day+' 14:59:00')
        preview=review_changes(self.day,[args])
        self.assertFalse(preview['errors'],preview)
        self.assertEqual(preview['preview'][0]['new']['status'],'Absent')
        self.assertEqual(review_changes(self.day,[args],1)['saved'],1)
        doc=employee_gateway.get_doc('Attendance',{'employee':self.employee.name,'attendance_date':self.day})
        self.assertEqual(doc.attendance_status,'Absent')
        self.assertAlmostEqual(doc.working_hours,299/60,places=5)
        self.assertEqual(str(doc.manual_in_time),self.day+' 10:00:00')
        self.assertEqual(str(doc.manual_out_time),self.day+' 14:59:00')
        process_employee_attendance(self.employee.name,self.day)
        self.assertEqual(doc.reload().attendance_status,'Absent')
        explicit={**args,'status':'Absent','modified':str(doc.modified)}
        self.assertTrue(review_changes(self.day,[explicit],1)['errors'])
        self.assertFalse(employee_gateway.exists('Employee Checkin',{'employee':self.employee.name}))

    def test_calculated_five_and_nine_hour_boundaries(self):
        self.policy.update(dict(minimum_hours_present=9,minimum_hours_half_day=5,
            full_day_work_percentage=0,duration_comparison='Exact duration'))
        self.policy.save()
        for end,expected in [('15:00:00','Half Day'),('19:00:00','Present')]:
            result=review_changes(self.day,[self.change(status='Calculate from times',
                manual_in=self.day+' 10:00:00',manual_out=self.day+' '+end)])
            self.assertFalse(result['errors'],result)
            self.assertEqual(result['preview'][0]['new']['status'],expected)

    def native_employee(self, status='Active', **values):
        # Represent an imported standard Employee with no managed lifecycle/login.
        frappe.db.set_value('Employee', self.employee.name,
            dict(custom_sr_status='', status=status, user_id=None, **values))

    def test_native_active_without_login_is_visible_and_can_mark_attendance(self):
        self.native_employee()
        rows=get_rows(self.day)['rows']
        self.assertEqual([r['employee'] for r in rows],[self.employee.name])
        self.assertEqual(review_changes(self.day,[self.change()],1)['saved'],1)
        self.assertFalse(frappe.db.get_value('Employee',self.employee.name,'user_id'))
        self.assertFalse(frappe.db.get_value('Employee',self.employee.name,'custom_sr_status'))

    def test_native_nonactive_hidden_and_direct_marking_rejected(self):
        for status in ('Inactive','Suspended'):
            self.native_employee(status)
            self.assertFalse(get_rows(self.day)['rows'])
            self.assertTrue(review_changes(self.day,[self.change()],1)['errors'])
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.employee.name}))

    def test_managed_lifecycle_takes_priority_over_native_active(self):
        for status in ('Pending Onboarding','Suspended'):
            frappe.db.set_value('Employee',self.employee.name,dict(status='Active',custom_sr_status=status))
            self.assertFalse(get_rows(self.day)['rows'])
            self.assertTrue(review_changes(self.day,[self.change()],1)['errors'])
        for status in ('Active','On Leave'):
            frappe.db.set_value('Employee',self.employee.name,'custom_sr_status',status)
            self.assertEqual(len(get_rows(self.day)['rows']),1)

    def test_native_exit_date_and_future_joining_are_respected(self):
        self.native_employee('Left',relieving_date=self.day)
        self.assertEqual(len(get_rows(self.day)['rows']),1)
        frappe.db.set_value('Employee',self.employee.name,'relieving_date',add_days(self.day,-1))
        self.assertFalse(get_rows(self.day)['rows'])
        self.assertTrue(review_changes(self.day,[self.change()],1)['errors'])
        self.native_employee(date_of_joining=add_days(self.day,1),relieving_date=None)
        self.assertFalse(get_rows(self.day)['rows'])

    def test_native_foreign_company_employee_stays_hidden(self):
        other=create_company('Foreign native attendance')
        person=create_employee(other,create_company_masters(other))
        frappe.db.set_value('Employee',person.name,dict(status='Active',custom_sr_status='',user_id=None))
        self.assertNotIn(person.name,[r['employee'] for r in get_rows(self.day)['rows']])
        with self.assertRaises(frappe.PermissionError):review_changes(self.day,[self.change(employee=person.name)],1)

    def test_today_status_can_be_saved_before_checkout_without_inventing_hours(self):
        day = today()
        for status in ['Present', 'Half Day']:
            change = self.change(status=status)
            existing = employee_gateway.get_value('Attendance', {'employee':self.employee.name,'attendance_date':day}, 'name')
            if existing:
                change['modified'] = str(employee_gateway.get_doc('Attendance',existing).modified)
            result = review_changes(day,[change],1)
            self.assertEqual(result['saved'],1)
            doc = employee_gateway.get_doc('Attendance',employee_gateway.get_value('Attendance',{'employee':self.employee.name,'attendance_date':day},'name'))
            self.assertEqual(doc.attendance_status,status)
            self.assertFalse(doc.manual_out_time)
            self.assertEqual(doc.working_hours,0)
        self.assertFalse(employee_gateway.exists('Employee Checkin',{'employee':self.employee.name}))

    def test_today_checkout_later_than_current_time_can_be_marked_by_hr(self):
        day=today()
        change=self.change(manual_in=day+' 10:06:00',manual_out=day+' 23:59:00')
        result=review_changes(day,[change],1)
        self.assertEqual(result['errors'],[])
        self.assertEqual(result['saved'],1)
        record=employee_gateway.get_doc('Attendance',employee_gateway.get_value(
            'Attendance',{'employee':self.employee.name,'attendance_date':day},'name'))
        self.assertEqual(str(record.manual_out_time),day+' 23:59:00')
        self.assertEqual(record.source,'Manual')
        self.assertFalse(employee_gateway.exists('Employee Checkin',{'employee':self.employee.name}))

    def test_preview_then_save_preserves_punches_and_processing(self):
        changes=[self.change()]
        self.assertEqual(review_changes(self.day,changes)['preview'][0]['new']['status'],'Present')
        self.assertFalse(employee_gateway.exists('Attendance',{'employee':self.employee.name}))
        self.assertEqual(review_changes(self.day,changes,1)['saved'],1)
        record=employee_gateway.get_doc('Attendance',employee_gateway.get_value('Attendance',{'employee':self.employee.name},'name'))
        self.assertEqual(record.source,'Manual')
        self.assertEqual(record.processing_status,'Manual Override')
        self.assertEqual(process_employee_attendance(self.employee.name,self.day),'skipped')
        self.assertFalse(employee_gateway.exists('Employee Checkin',{'employee':self.employee.name}))
        self.assertTrue(employee_gateway.exists('Comment',{'reference_doctype':'Attendance','reference_name':record.name}))
        self.assertEqual(review_changes(self.day,changes,1)['saved'],0)
        self.assertEqual(employee_gateway.count('Attendance',{'employee':self.employee.name}),1)

    def test_hours_threshold_and_break_deduction(self):
        for end,breaks,status in [('14:35:59',0,'Half Day'),('14:36:00',0,'Present'),('15:00:00',30,'Half Day')]:
            result=review_changes(self.day,[self.change(status='Calculate from times',manual_in=str(self.day)+' 09:00:00',
                manual_out=str(self.day)+' '+end,break_minutes=breaks)])
            self.assertEqual(result['preview'][0]['new']['status'],status)

    def test_recorded_pair_reused_without_inventing_times(self):
        original = frappe.get_all
        punches = [frappe._dict(time=str(self.day)+' 09:00:00', log_type='IN'),
                   frappe._dict(time=str(self.day)+' 18:00:00', log_type='OUT')]
        def query(doctype, *args, **kwargs):
            return punches if doctype == 'Employee Checkin' else original(doctype, *args, **kwargs)
        with patch('sr_hrms.api.manual_attendance.frappe.get_all', side_effect=query):
            result = review_changes(self.day, [self.change(status='Calculate from times')])
            self.assertEqual(result['preview'][0]['new']['working_hours'], 9)
            self.assertIn('09:00:00', result['preview'][0]['new']['manual_in'])
            punches.pop()
            self.assertTrue(review_changes(self.day, [self.change(status='Calculate from times')])['errors'])

    def test_future_and_permissions(self):
        with self.assertRaises(frappe.ValidationError): get_rows(add_days(today(),1))
        user=create_user('Employee HRO');frappe.set_user(user.name)
        with self.assertRaises(frappe.PermissionError): get_rows(self.day)
        with self.assertRaises(frappe.PermissionError): review_changes(self.day,[self.change()],1)

    def test_invalid_rows_do_not_partially_save(self):
        invalid=self.change(reason='')
        self.assertTrue(review_changes(self.day,[invalid],1)['errors'])
        self.assertFalse(employee_gateway.exists('Attendance',{'employee':self.employee.name}))

    def test_two_employee_batch_reviews_and_saves_together(self):
        second = create_employee(self.company, create_company_masters(self.company))
        employee_gateway.get_doc(dict(doctype='Work Schedule Assignment', employee=second.name,
            work_schedule=self.schedule.name, from_date=second.current_company_joining_date,
            status='Active')).insert()
        changes = [self.change(employee=person, manual_in=str(self.day)+' 09:00:00',
            manual_out=str(self.day)+' 18:00:00', break_minutes=60)
            for person in (self.employee.name, second.name)]
        changes[1]['reason'] = ''
        self.assertTrue(review_changes(self.day, changes, 1)['errors'])
        for person in (self.employee.name, second.name):
            self.assertFalse(employee_gateway.exists('Attendance', {'employee': person}))
        changes[1]['reason'] = 'HR verified batch attendance'
        preview = review_changes(self.day, changes)['preview']
        self.assertEqual(len(preview), 2)
        self.assertTrue(all(row['new']['status'] == 'Present' and row['new']['working_hours'] == 8
                            for row in preview))
        self.assertEqual(review_changes(self.day, changes, 1)['saved'], 2)
        for person in (self.employee.name, second.name):
            self.assertEqual(employee_gateway.count('Attendance', {'employee': person}), 1)
        with self.assertRaises(frappe.ValidationError): review_changes(self.day,[self.change(),self.change()],1)

    def test_leave_off_day_and_closed_period_protection(self):
        with patch('sr_hrms.api.manual_attendance._approved_leave',return_value=frappe._dict(name='leave')):
            self.assertTrue(review_changes(self.day,[self.change()],1)['errors'])
        for row in self.schedule.schedule_days:
            if row.day_of_week==getdate(self.day).strftime('%A'):
                row.is_working_day=0;row.expected_working_hours=0
        self.schedule.save()
        self.assertTrue(review_changes(self.day,[self.change()],1)['errors'])
        with patch('sr_hrms.api.manual_attendance.ensure_period_is_open',side_effect=frappe.ValidationError('Closed')):
            with self.assertRaises(frappe.ValidationError): review_changes(self.day,[self.change()],1)

    def test_foreign_employee_denied(self):
        other=create_company('Foreign manual')
        person=create_employee(other,create_company_masters(other))
        with self.assertRaises(frappe.PermissionError): review_changes(self.day,[self.change(employee=person.name)],1)

    def test_locked_record_and_closed_period_are_read_only(self):
        review_changes(self.day,[self.change()],1)
        name=employee_gateway.get_value('Attendance',{'employee':self.employee.name},'name')
        frappe.db.set_value('Attendance',name,'processing_status','Locked')
        row=get_rows(self.day)['rows'][0]
        self.assertIn('locked',row['blocked'])
        self.assertTrue(review_changes(self.day,[self.change(modified=row['modified'])],1)['errors'])
        period=employee_gateway.get_doc(dict(doctype='Attendance Period',company=self.company.name,period_name='Manual closed',
            from_date=self.day,to_date=self.day)).insert()
        frappe.db.set_value('Attendance Period',period.name,'status','Closed')
        self.assertTrue(get_rows(self.day)['closed'])
        with self.assertRaises(frappe.ValidationError):review_changes(self.day,[self.change()],1)
    def test_missing_date_and_malformed_batches(self):
        for date in (None, ''):
            with self.assertRaises(frappe.ValidationError): review_changes(date, [self.change()], 1)
        for rows in ([], [None], ['bad'], [{}], [{'employee': []}], [self.change()] * 201):
            with self.subTest(rows=str(rows)[:80]):
                with self.assertRaises(frappe.ValidationError): review_changes(self.day, rows, 1)

    def test_nonfinite_breaks_and_invalid_time_pairs(self):
        for breaks in ('nan', 'inf', '-inf', -1, 540):
            result = review_changes(self.day, [self.change(manual_in=str(self.day)+' 09:00:00',
                manual_out=str(self.day)+' 18:00:00', break_minutes=breaks)], 1)
            self.assertTrue(result['errors'])
        for start, end in [('09:00:00', ''), ('18:00:00', '09:00:00'), ('09:00:00', '09:00:00')]:
            result = review_changes(self.day, [self.change(manual_in=str(self.day)+' '+start,
                manual_out=str(self.day)+' '+end if end else '')], 1)
            self.assertTrue(result['errors'])
        self.assertFalse(employee_gateway.exists('Attendance', {'employee': self.employee.name}))

    def test_overnight_interval_and_stale_save(self):
        change=self.change(status='Calculate from times',manual_in=str(self.day)+' 22:00:00',
            manual_out=str(add_days(self.day,1))+' 06:00:00',break_minutes=30)
        self.assertEqual(review_changes(self.day,[change],1)['saved'],1)
        self.assertTrue(review_changes(self.day,[change],1)['errors'])
        row=get_rows(self.day)['rows'][0]
        self.assertEqual(row['working_hours'],7.5)
