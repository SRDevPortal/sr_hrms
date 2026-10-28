import frappe
from unittest.mock import patch
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_user
from sr_hrms.setup.starter_policies import ensure_starter_templates, prepare


class TestStarterPolicies(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company = create_company('Starter policy test')

    def test_templates_are_unassigned_and_hr_policy_is_draft(self):
        rows = ensure_starter_templates(self.company.name)
        self.assertEqual(len(rows), 7)
        policy = frappe.get_doc('HR Policy Settings', rows['hr_policy'])
        self.assertEqual(policy.status, 'Draft')
        self.assertEqual(policy.attendance_benefit_workflow, 'Automatic Approval')
        self.assertEqual(policy.weekly_off_benefit, 'Comp-off leave')
        for dt in ('Leave Allocation','Work Schedule Assignment','Shift Assignment'):
            self.assertFalse(frappe.db.exists(dt, {'company': self.company.name}))
        for length in (5,6):
            schedule = frappe.get_doc('Work Schedule', rows[f'schedule_{length}'])
            self.assertEqual(sum(day.is_working_day for day in schedule.schedule_days), length)
            self.assertFalse(schedule.schedule_days[-1].is_working_day)
        leave = frappe.get_doc('Leave Policy', rows['leave_policy'])
        self.assertEqual(leave.leave_policy_details[0].monthly_earned_leave, 1.5)

    def test_replay_preserves_edits_and_renamed_labels(self):
        first = ensure_starter_templates(self.company.name)
        doc = frappe.get_doc('Attendance Policy', first['attendance'])
        doc.policy_name = 'Company reviewed attendance'
        doc.minimum_hours_present = 7
        doc.save()
        second = ensure_starter_templates(self.company.name)
        self.assertEqual(first, second)
        self.assertEqual(frappe.db.get_value('Attendance Policy', first['attendance'], 'minimum_hours_present'), 7)
        self.assertEqual(frappe.db.count('HR Policy Settings', {'company':self.company.name}), 1)

    def test_company_isolation(self):
        first = ensure_starter_templates(self.company.name)
        other = create_company('Other starter')
        second = ensure_starter_templates(other.name)
        self.assertTrue(set(first.values()).isdisjoint(second.values()))

    def test_template_can_activate_and_replay_does_not_reset_it(self):
        rows = ensure_starter_templates(self.company.name)
        policy = frappe.get_doc('HR Policy Settings', rows['hr_policy'])
        self.assertEqual(frappe.utils.getdate(policy.effective_from).day, 1)
        policy.activate_policy()
        ensure_starter_templates(self.company.name)
        policy.reload()
        self.assertEqual(policy.status, 'Active')
        self.assertTrue(policy.snapshot)

    def test_non_admin_cannot_prepare_templates(self):
        user = create_user('Employee HRO')
        frappe.set_user(user.name)
        try:
            with self.assertRaises(frappe.PermissionError):
                prepare()
        finally:
            frappe.set_user('Administrator')

    def test_prompt_named_shift_on_fresh_setup_and_retry(self):
        meta = frappe.get_meta('Shift Type')
        with patch.object(meta, 'autoname', 'prompt'):
            first = ensure_starter_templates(self.company.name)
            self.assertEqual(first['shift'], f'Starter - 09:00 to 17:00 [{self.company.name}]')
            self.assertEqual(first, ensure_starter_templates(self.company.name))

    def test_retry_recovers_templates_without_registry(self):
        from sr_hrms.setup.starter_policies import KEY
        first = ensure_starter_templates(self.company.name)
        # A failed install may have created records before saving its registry.
        frappe.defaults.set_default(KEY, '{}', parent=self.company.name)
        second = ensure_starter_templates(self.company.name)
        self.assertEqual(first, second)
        self.assertEqual(frappe.db.count('Shift Type', {'company': self.company.name}), 1)
