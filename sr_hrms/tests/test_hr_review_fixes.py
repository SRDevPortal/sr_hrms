"""Behavior regressions for the HR review: queue scale, audit and reminders."""
from unittest.mock import patch
import frappe
from frappe.utils import today, add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee
from sr_hrms.api.absence import request_page
from sr_hrms.services import people_notifications


class TestHRReviewFixes(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')

    def test_pending_queue_survives_more_than_fifty_newer_records(self):
        data = [frappe._dict(name=f'request-{i:03}', employee='emp', employee_name='Test',
            from_date=today(), to_date=today(), status='Approved' if i else 'Pending Approval',
            reason='Review test', creation=f'2026-10-{min(i+1,22):02} 10:00:00', request_type='Work From Home') for i in range(65)]
        def listing(dt, filters, fields, limit_page_length, **kwargs):
            if dt == 'Leave Application':
                return [frappe._dict(total=0)] if 'count(name) as total' in fields else []
            rows = data
            status = filters.get('status')
            if isinstance(status, str): rows = [r for r in rows if r.status == status]
            elif status: rows = [r for r in rows if r.status != status[1]]
            if 'count(name) as total' in fields: return [frappe._dict(total=len(rows))]
            return sorted(rows, key=lambda r:(r.creation, r.name), reverse=True)[:limit_page_length]
        with patch('sr_hrms.api.absence.allowed_company', return_value='company'), patch('sr_hrms.api.absence.employee_gateway.get_list', side_effect=listing):
            first = request_page()
            self.assertEqual(first['total'], 65)
            self.assertEqual(first['rows'][0].name, 'request-000')
            pages = [request_page(start=start)['rows'] for start in (0,25,50)]
            self.assertEqual(len({r.name for page in pages for r in page}), 65)
            self.assertEqual(request_page(status='Pending Approval')['total'], 1)

    def test_queue_rejects_invalid_dates_and_status(self):
        with patch('sr_hrms.api.absence.allowed_company', return_value='company'):
            with self.assertRaises(frappe.ValidationError): request_page(status='SQL')
            with self.assertRaises(frappe.ValidationError): request_page(from_date='2026-10-22',to_date='2026-10-01')

    def _request(self):
        company = create_company('HR review')
        person = create_employee(company, create_company_masters(company))
        req = frappe.get_doc(dict(doctype='Employee Profile Change Request', employee=person.name,
            change_category='Contact', request_field='Personal email', proposed_value='updated@example.test',
            requested_change='Update personal email', reason='New contact address')).insert()
        req.submit_for_review()
        req.approve()
        return person, req

    def test_structured_profile_apply_is_audited_and_idempotent(self):
        person, req = self._request()
        req.apply_change()
        self.assertEqual(frappe.db.get_value('Employee', person.name, 'personal_email'), 'updated@example.test')
        version = req.applied_version
        self.assertTrue(version)
        req.apply_change()
        self.assertEqual(req.applied_version, version)
        changes = frappe.parse_json(frappe.db.get_value('Version', version, 'data'))
        self.assertEqual(changes['changed'][0][0], 'personal_email')
        self.assertEqual(changes['profile_change_request'], req.name)

    def test_profile_apply_rejects_stale_value(self):
        person, req = self._request()
        frappe.db.set_value('Employee', person.name, 'personal_email', 'newer@example.test')
        with self.assertRaises(frappe.ValidationError): req.apply_change()
        self.assertEqual(frappe.db.get_value('Employee', person.name, 'personal_email'), 'newer@example.test')

    def test_profile_apply_uses_persisted_values(self):
        person, req = self._request()
        req.proposed_value = 'forged@example.test'
        req.apply_change()
        self.assertEqual(frappe.db.get_value('Employee', person.name, 'personal_email'), 'updated@example.test')

    def test_submitted_profile_details_cannot_change_during_workflow(self):
        _, req = self._request()
        req.proposed_value = 'tampered@example.test'
        req.flags.workflow_action = True
        with self.assertRaises(frappe.ValidationError): req.save()

    def test_probation_and_contract_reminders_have_advance_notice(self):
        person=frappe._dict(name='test-person', doctype='Employee', status='Active', full_name='Test Person',
            probation_end_date=add_days(today(),7), contract_end_date=add_days(today(),14))
        with patch.object(people_notifications,'hr_users',return_value=['hr@example.test']), patch.object(people_notifications,'send_once') as send:
            people_notifications.notify_employee_dates(person)
            self.assertEqual(send.call_count, 2)
            subjects=[call.args[2] for call in send.call_args_list]
            self.assertIn('Probation ends in 7 days',subjects)
            self.assertIn('Contract ends in 14 days',subjects)
