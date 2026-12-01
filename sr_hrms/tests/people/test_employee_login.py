import json
from unittest.mock import patch

import frappe
from sr_hrms.services import employee_gateway
from frappe.tests.utils import FrappeTestCase
from frappe.utils.password import check_password

from sr_hrms.single_company import save_user
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee


class TestEmployeeLogin(FrappeTestCase):
    def setUp(self):
        # These rollback-only fixtures create many users in a few seconds.
        # Keep the production creation throttle active outside this test case.
        throttle = patch('frappe.core.doctype.user.user.throttle_user_creation')
        throttle.start()
        self.addCleanup(throttle.stop)
        frappe.set_user('Administrator')
        self.previous_company = frappe.conf.get('hro_company')
        frappe.conf.hro_company = None
        self.company = create_company('Automatic employee login')
        self.masters = create_company_masters(self.company)
        frappe.conf.hro_company = self.company.name
        self.users = {}
        for role in ('HR HRO', 'Admin HRO', 'Employee HRO'):
            email = f'login-{role.lower().replace(chr(32), chr(45))}-{frappe.generate_hash(length=8)}@example.com'
            save_user(email, f'Login test {role}', role, password='UnchangedTest@2026!')
            self.users[role] = email
        frappe.set_user(self.users['HR HRO'])

    def tearDown(self):
        frappe.set_user('Administrator')
        frappe.conf.hro_company = self.previous_company

    def email(self):
        return f'new-{frappe.generate_hash(length=10)}@example.com'

    def legacy_user(self):
        email = self.email()
        actor = frappe.session.user
        try:
            frappe.set_user('Administrator')
            with patch('sr_hrms.services.employee_login.provision_user_employee'):
                save_user(email, 'Legacy employee', password='LegacyTest@2026!')
        finally:
            frappe.set_user(actor)
        return email

    def test_existing_user_sync_preview_selection_and_repeat(self):
        from sr_hrms.api.user_employee_sync import preview, sync
        frappe.set_user(self.users['Admin HRO'])
        selected, unselected = self.legacy_user(), self.legacy_user()
        eligible = {row.name for row in preview()['users']}
        self.assertTrue({selected, unselected}.issubset(eligible))
        self.assertNotIn(self.users['Employee HRO'], eligible)
        self.assertNotIn(self.users['HR HRO'], eligible)
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': selected}))
        result = sync([selected, selected])
        self.assertEqual(result['counts']['created'], 1)
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': unselected}))
        self.assertEqual(employee_gateway.get_value('Employee HRO', {'user_id': selected}, 'status'), 'Pending Onboarding')
        self.assertEqual(sync([selected])['counts']['skipped'], 1)
        self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': selected}), 1)
        frappe.set_user('Administrator')
        save_user(unselected, 'Legacy employee', enabled=0)
        frappe.set_user(self.users['Admin HRO'])
        self.assertEqual(sync([unselected, self.users['HR HRO'], 'Guest'])['counts']['skipped'], 3)

    def test_existing_user_sync_requires_admin(self):
        from sr_hrms.api.user_employee_sync import preview, sync
        for user in (self.users['Employee HRO'],):
            frappe.set_user(user)
            with self.assertRaises(frappe.PermissionError):
                preview()
            with self.assertRaises(frappe.PermissionError):
                sync([self.users['Employee HRO']])

    def raven_sync_candidate(self, photo):
        if 'raven' not in frappe.get_installed_apps():
            self.skipTest('Raven integration is not installed')
        frappe.set_user('Administrator')
        frappe.db.set_single_value('Raven Settings', 'auto_add_system_users', 0)
        email = self.legacy_user()
        employee_gateway.set_value('User', email, {'hro_role': '', 'user_image': photo})
        frappe.db.set_single_value('Raven Settings', 'auto_add_system_users', 1)
        frappe.set_user(self.users['Admin HRO'])
        return email

    def test_sync_missing_public_and_private_photos_preserves_user_and_creates_raven(self):
        from sr_hrms.api.user_employee_sync import sync
        for prefix in ('/files/', '/private/files/'):
            with self.subTest(prefix=prefix):
                source = prefix + 'missing-avatar-' + frappe.generate_hash(length=12) + '.png'
                email = self.raven_sync_candidate(source)
                errors = []
                with patch.object(frappe, 'log_error', side_effect=lambda **kwargs: errors.append(frappe.get_traceback())):
                    result = sync([email])
                self.assertEqual(result['counts']['created'], 1, '\n'.join(errors))
                self.assertIn('source file is missing', result['results'][0]['reason'])
                self.assertEqual(employee_gateway.get_value('User', email, 'user_image'), source)
                self.assertEqual(employee_gateway.get_value('User', email, 'hro_role'), 'Employee HRO')
                raven = employee_gateway.get_doc('Raven User', email)
                self.assertFalse(raven.user_image)
                self.assertFalse(employee_gateway.exists('File', {'attached_to_doctype': 'Raven User', 'attached_to_name': email}))
                self.assertEqual(sync([email])['counts']['skipped'], 1)
                self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': email}), 1)

    def test_sync_no_photo_succeeds_without_warning(self):
        from sr_hrms.api.user_employee_sync import sync
        email = self.raven_sync_candidate(None)
        result = sync([email])
        self.assertEqual(result['counts']['created'], 1)
        self.assertNotIn('reason', result['results'][0])
        self.assertTrue(employee_gateway.exists('Raven User', email))

    def test_sync_does_not_swallow_unrelated_file_or_permission_errors(self):
        if 'raven' not in frappe.get_installed_apps():
            self.skipTest('Raven integration is not installed')
        from sr_hrms.api.user_employee_sync import sync
        from raven.raven.doctype.raven_user.raven_user import RavenUser
        for failure in (FileNotFoundError(2, 'Missing unrelated file', '/unrelated/config.json'),
                        PermissionError('Photo access denied')):
            email = self.raven_sync_candidate('/files/missing-avatar.png')
            with patch.object(RavenUser, 'update_photo_from_user', side_effect=failure):
                self.assertEqual(sync([email])['counts']['failed'], 1)
            self.assertFalse(employee_gateway.get_value('User', email, 'hro_role'))
            self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': email}))
            self.assertFalse(employee_gateway.exists('Raven User', email))

    def test_missing_photo_handling_is_scoped_to_sync(self):
        if 'raven' not in frappe.get_installed_apps():
            self.skipTest('Raven integration is not installed')
        from sr_hrms.services.raven_user import HRORavenUser
        from raven.raven.doctype.raven_user.raven_user import RavenUser
        failure = FileNotFoundError(2, 'Missing photo', '/files/missing.png')
        doc = HRORavenUser({'doctype': 'Raven User', 'user': self.users['Employee HRO']})
        with patch.object(RavenUser, 'update_photo_from_user', side_effect=failure):
            with self.assertRaises(FileNotFoundError):
                doc.update_photo_from_user()

    def test_sync_preserves_successful_storage_provider_photo_copy(self):
        from sr_hrms.api.user_employee_sync import sync
        email = self.raven_sync_candidate('/files/storage-managed-photo.png')
        from raven.raven.doctype.raven_user.raven_user import RavenUser
        def copy_photo(doc):
            doc.user_image = '/private/files/copied-avatar.png'
        with patch.object(RavenUser, 'update_photo_from_user', autospec=True, side_effect=copy_photo) as copy:
            result = sync([email])
        copy.assert_called_once()
        self.assertEqual(result['counts']['created'], 1)
        self.assertNotIn('reason', result['results'][0])
        self.assertEqual(employee_gateway.get_value('Raven User', email, 'user_image'), '/private/files/copied-avatar.png')

    def test_blank_role_users_appear_in_both_previews_and_manage_users(self):
        from sr_hrms.api.user_employee_sync import preview, sync
        from sr_hrms.api.bulk_employee_sync import candidate_users
        from sr_hrms.single_company import get_users
        frappe.set_user(self.users['Admin HRO'])
        blank, null, disabled, privileged = [self.legacy_user() for _ in range(4)]
        for email, role in ((blank, ''), (null, None), (disabled, ''), (privileged, '')):
            employee_gateway.set_value('User', email, 'hro_role', role)
        employee_gateway.set_value('User', disabled, 'enabled', 0)
        frappe.set_user('Administrator')
        privileged_user = employee_gateway.get_doc('User', privileged)
        privileged_user.hro_role = 'HR HRO'
        privileged_user.save()
        employee_gateway.set_value('User', privileged, 'hro_role', '')
        frappe.set_user(self.users['Admin HRO'])
        visible = {row.name for row in get_users()}
        interactive = {row.name for row in preview()['users']}
        bulk = set(candidate_users())
        self.assertTrue({blank, null}.issubset(visible & interactive & bulk))
        self.assertTrue({disabled, privileged, 'Administrator', 'Guest'}.isdisjoint(interactive | bulk))
        self.assertEqual(sync([blank])['counts']['created'], 1)
        self.assertEqual(sync([blank])['counts']['skipped'], 1)
        self.assertNotIn(blank, {row.name for row in preview()['users']})

    def test_existing_account_enrollment_requires_admin_and_system_manager(self):
        frappe.set_user(self.users['Admin HRO'])
        email = self.legacy_user()
        employee_gateway.set_value('User', email, 'hro_role', '')
        with self.assertRaises(frappe.PermissionError):
            save_user(email, 'Existing user', 'HR HRO')
        frappe.set_user('Administrator')
        admin = employee_gateway.get_doc('User', self.users['Admin HRO'])
        admin.add_roles('System Manager')
        target = employee_gateway.get_doc('User', email)
        target.add_roles('System Manager')
        employee_gateway.set_value('User', email, 'hro_role', '')
        frappe.set_user(admin.name)
        with self.assertRaises(frappe.ValidationError):
            save_user(email, 'Existing user')
        save_user(email, 'Existing user', 'HR HRO')
        updated = employee_gateway.get_doc('User', email)
        self.assertEqual(updated.hro_role, 'HR HRO')
        self.assertIn('System Manager', {row.role for row in updated.roles})

    def test_sync_preserves_other_app_roles_and_does_not_enroll_unselected_users(self):
        from sr_hrms.api.user_employee_sync import preview, sync
        frappe.set_user(self.users['Admin HRO'])
        selected, unselected = self.legacy_user(), self.legacy_user()
        frappe.set_user('Administrator')
        employee_gateway.get_doc('User', selected).add_roles('Sales User')
        for email in (selected, unselected):
            employee_gateway.set_value('User', email, 'hro_role', '')
        frappe.set_user(self.users['Admin HRO'])
        self.assertIn(selected, {row.name for row in preview()['users']})
        self.assertFalse(employee_gateway.get_value('User', selected, 'hro_role'))
        self.assertEqual(sync([selected])['counts']['created'], 1)
        updated = employee_gateway.get_doc('User', selected)
        self.assertEqual(updated.hro_role, 'Employee HRO')
        self.assertIn('Sales User', {row.role for row in updated.roles})
        self.assertFalse(employee_gateway.get_value('User', unselected, 'hro_role'))
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': unselected}))

    def test_sync_rejects_invalid_selection_before_creating_profiles(self):
        from sr_hrms.api.user_employee_sync import sync
        frappe.set_user(self.users['Admin HRO'])
        email = self.legacy_user()
        for selection in ([], [email] * 101, [None], {'user': email}):
            with self.subTest(selection_type=type(selection).__name__):
                with self.assertRaises(frappe.ValidationError):
                    sync(selection)
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': email}))

    def test_system_manager_without_admin_hro_cannot_assign_hro_roles(self):
        frappe.set_user(self.users['Admin HRO'])
        target = self.legacy_user()
        frappe.set_user('Administrator')
        manager = employee_gateway.get_doc('User', self.users['Employee HRO'])
        manager.add_roles('System Manager')
        frappe.set_user(manager.name)
        with self.assertRaises(frappe.PermissionError):
            save_user(target, 'Unauthorized promotion', 'Admin HRO')
        self.assertEqual(employee_gateway.get_value('User', target, 'hro_role'), 'Employee HRO')

    def test_existing_user_sync_rolls_back_failed_row_and_continues(self):
        from sr_hrms.api.user_employee_sync import sync
        from sr_hrms.services.employee_login import provision_user_employee
        frappe.set_user(self.users['Admin HRO'])
        failed, succeeded = self.legacy_user(), self.legacy_user()
        def provision(user):
            result = provision_user_employee(user)
            if user.name == failed:
                raise frappe.ValidationError('Simulated failure after Employee HRO insertion')
            return result
        with patch('sr_hrms.api.user_employee_sync.provision_user_employee', side_effect=provision):
            result = sync([failed, succeeded])
        self.assertEqual(result['counts']['created'], 1)
        self.assertEqual(result['counts']['failed'], 1)
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': failed}))
        self.assertTrue(employee_gateway.exists('Employee HRO', {'user_id': succeeded}))

    def create(self, **values):
        return create_employee(self.company, self.masters, **values)

    def test_hr_syncs_legacy_user_and_repeat_does_not_duplicate(self):
        from sr_hrms.api.user_employee_sync import sync
        frappe.set_user(self.users['Admin HRO'])
        email = self.legacy_user()
        employee_gateway.set_value('User', email, 'hro_role', '')
        frappe.set_user(self.users['HR HRO'])
        self.assertEqual(sync([email])['counts']['created'], 1)
        self.assertEqual(employee_gateway.get_value('User', email, 'hro_role'), 'Employee HRO')
        self.assertEqual(sync([email, email])['counts']['skipped'], 1)
        self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': email}), 1)
        self.assertNotIn('Admin HRO', frappe.get_roles(email))

    def test_hr_sync_reuses_unlinked_email_match(self):
        from sr_hrms.api.user_employee_sync import sync
        email = self.users['Employee HRO']
        name = employee_gateway.get_value('Employee HRO', {'user_id': email})
        employee_gateway.set_value('Employee HRO', name, 'user_id', None)
        self.assertEqual(sync([email])['counts']['linked'], 1)
        self.assertEqual(employee_gateway.get_value('Employee HRO', {'user_id': email}), name)

    def test_bulk_sync_processes_more_than_one_thousand_in_batches(self):
        from sr_hrms.api import bulk_employee_sync as bulk
        state = dict(total=1001, processed=0, created=0, linked=0, skipped=0, failed=0, errors=[])
        def sync_batch(users):
            self.assertLessEqual(len(users), 50)
            return {'counts': {'created': len(users), 'linked': 0, 'skipped': 0, 'failed': 0},
                    'results': [{'status': 'created'} for u in users]}
        with patch.object(bulk, 'sync', side_effect=sync_batch) as worker, \
             patch.object(bulk, 'store') as progress, patch.object(frappe.db, 'commit') as commit:
            bulk.run([str(i) for i in range(1001)], state)
            self.assertEqual(worker.call_count, 21)
            self.assertEqual(commit.call_count, 21)
            result = progress.call_args.args[0]
            self.assertEqual(result['processed'], 1001)
            self.assertEqual(result['status'], 'completed')

    def test_employee_cannot_call_bulk_sync_endpoints(self):
        from sr_hrms.api import bulk_employee_sync as bulk
        frappe.set_user(self.users['Employee HRO'])
        for endpoint in (bulk.preview, bulk.start, bulk.status):
            with self.assertRaises(frappe.PermissionError):
                endpoint()

    def test_sync_reports_conflicting_email_without_creating_duplicate(self):
        from sr_hrms.api.user_employee_sync import sync
        frappe.set_user(self.users['Admin HRO'])
        email = self.legacy_user()
        existing = employee_gateway.get_value('Employee HRO', {'user_id': self.users['Employee HRO']})
        employee_gateway.set_value('Employee HRO', existing, 'login_email', email)
        frappe.set_user(self.users['HR HRO'])
        self.assertEqual(sync([email])['counts']['failed'], 1)
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': email}))
        self.assertEqual(employee_gateway.count('Employee HRO', {'login_email': email}), 1)

    def test_hr_save_creates_employee_only_login_without_sending_email(self):
        email = self.email()
        with patch('frappe.sendmail') as sendmail:
            employee = self.create(login_email=f' {email.upper()} ', first_name='Riya')
        sendmail.assert_not_called()
        self.assertEqual(employee.user_id, email)
        self.assertEqual(employee.login_email, email)
        user = employee_gateway.get_doc('User', email)
        self.assertEqual(user.hro_role, 'Employee HRO')
        self.assertEqual({r.role for r in user.roles}, {'Employee HRO'})
        self.assertEqual(user.send_welcome_email, 0)
        employee.onload()
        created = employee.get_onload().created_employee_login
        self.assertEqual(created['email'], email)
        self.assertNotIn('initial_password', created)
        with self.assertRaises(frappe.AuthenticationError):
            check_password(email, 'Riya@123')
        employee.reload()
        employee.first_name = 'Updated'
        employee.save()
        self.assertEqual(employee_gateway.count('User', {'name':email}), 1)
        fresh = employee_gateway.get_doc('Employee HRO', employee.name)
        fresh.onload()
        self.assertFalse(fresh.get_onload())

    def test_existing_employee_account_links_without_password_reset(self):
        employee = employee_gateway.get_doc('Employee HRO', {'user_id': self.users['Employee HRO']})
        self.assertEqual(employee.status, 'Pending Onboarding')
        self.assertEqual(employee.user_id,self.users['Employee HRO'])
        self.assertFalse(employee.flags.get('created_employee_login'))
        self.assertEqual(check_password(self.users['Employee HRO'],'UnchangedTest@2026!'),self.users['Employee HRO'])

    def test_user_first_creates_one_incomplete_employee_and_resave_is_idempotent(self):
        from sr_hrms.services.employee_login import provision_user_employee
        frappe.set_user('Administrator')
        user = employee_gateway.get_doc('User', self.users['Employee HRO'])
        employee = employee_gateway.get_doc('Employee HRO', {'user_id': user.name})
        self.assertEqual(employee.company, self.company.name)
        for field in ('date_of_birth', 'department', 'designation', 'current_company_joining_date'):
            self.assertFalse(employee.get(field))
        save_user(user.name, user.first_name, 'Employee HRO')
        self.assertEqual(provision_user_employee(user), employee.name)
        self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': user.name}), 1)
        employee.status = 'Active'
        with self.assertRaises(frappe.MandatoryError):
            employee.save()

    def test_administrative_users_do_not_create_staff_records(self):
        for role in ('HR HRO', 'Admin HRO'):
            self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': self.users[role]}))

    def test_name_email_password_defaults_to_employee_and_system_admin_can_promote_to_hr(self):
        frappe.set_user('Administrator')
        email = self.email()
        result = save_user(email, 'Default employee', password='TestDefault@2026!')
        self.assertEqual(result['user_type'], 'Employee HRO')
        employee = employee_gateway.get_value('Employee HRO', {'user_id': email}, 'name')
        self.assertTrue(employee)
        save_user(email, 'Default employee', user_type='HR HRO')
        result = save_user(email, 'Updated name')
        self.assertEqual(result['user_type'], 'HR HRO')
        self.assertEqual(employee_gateway.get_value('Employee HRO', {'user_id': email}, 'name'), employee)
        self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': email}), 1)

    def test_hr_cannot_create_users_through_simplified_admin_endpoint(self):
        with self.assertRaises(frappe.PermissionError):
            save_user(self.email(), 'Not allowed', password='TestDefault@2026!')

    def test_disabled_user_does_not_create_employee(self):
        frappe.set_user('Administrator')
        email = self.email()
        save_user(email, 'Disabled account', 'Employee HRO', enabled=0, password='DisabledTest@2026!')
        self.assertFalse(employee_gateway.exists('Employee HRO', {'user_id': email}))

    def test_pending_employee_can_be_completed_by_hr(self):
        employee = employee_gateway.get_doc('Employee HRO', {'user_id': self.users['Employee HRO']})
        employee.update(dict(status='Active', date_of_birth='1995-01-01', gender='Prefer not to say',
                             department=self.masters.department.name, designation=self.masters.designation.name,
                             employment_type=self.masters.employment_type.name,
                             current_company_joining_date='2026-10-01'))
        employee.save()
        self.assertEqual(employee.status, 'Active')
        self.assertEqual(employee_gateway.count('Employee HRO', {'user_id': employee.user_id}), 1)

    def test_pending_employee_is_excluded_from_payroll(self):
        from sr_hrms.services.payroll import calculate_salary_slip
        employee = employee_gateway.get_value('Employee HRO', {'user_id': self.users['Employee HRO']}, 'name')
        entry = employee_gateway.get_doc(dict(doctype='Payroll Entry', company=self.company.name,
                                     start_date='2026-10-01', end_date='2026-10-31'))
        self.assertNotIn(employee, [row.name for row in entry._employees_for_payroll()])
        entry.employee = employee
        with self.assertRaises(frappe.ValidationError):
            entry._employees_for_payroll()
        with self.assertRaises(frappe.ValidationError):
            calculate_salary_slip(employee_gateway.get_doc(dict(doctype='Salary Slip', employee=employee)))

    def test_duplicate_and_privileged_accounts_are_rejected_for_hr(self):
        email = self.email()
        self.create(login_email=email)
        with self.assertRaises(frappe.ValidationError):
            self.create(login_email=email)
        for role in ('HR HRO','Admin HRO'):
            with self.assertRaises(frappe.PermissionError):
                self.create(login_email=self.users[role])

    def test_disabled_login_is_not_reenabled_by_employee_save(self):
        frappe.set_user('Administrator')
        save_user(self.users['Employee HRO'], 'Disabled employee', 'Employee HRO', enabled=0)
        frappe.set_user(self.users['HR HRO'])
        with self.assertRaises(frappe.ValidationError):
            self.create(login_email=self.users['Employee HRO'])
        self.assertEqual(employee_gateway.get_value('User',self.users['Employee HRO'],'enabled'),0)

    def test_invalid_employee_does_not_create_an_orphan_login(self):
        email = self.email()
        with self.assertRaises(frappe.ValidationError):
            self.create(login_email=email, date_of_birth='2999-01-01')
        self.assertFalse(employee_gateway.exists('User',email))
        for invalid_email in ('', 'invalid-email', 'a@example.com,b@example.com'):
            with self.assertRaises(frappe.ValidationError):
                self.create(login_email=invalid_email)

    def test_hr_cannot_relink_employee_or_change_login_email(self):
        employee = self.create(login_email=self.email())
        original = employee.user_id
        employee.user_id = self.users['Admin HRO']
        with self.assertRaisesRegex(frappe.ValidationError, 'Change Linked Login'):
            employee.save()
        self.assertEqual(employee_gateway.get_value('Employee HRO', employee.name, 'user_id'), original)
        employee.reload()
        employee.login_email = self.email()
        with self.assertRaises(frappe.ValidationError):
            employee.save()

    def test_failed_user_insert_rolls_back_with_employee_transaction(self):
        email = self.email()
        frappe.db.savepoint('employee_login_failure')
        with patch('frappe.core.doctype.user.user.User.after_insert', create=True, side_effect=frappe.ValidationError('test account failure')):
            with self.assertRaises(frappe.ValidationError):
                self.create(login_email=email)
        frappe.db.rollback(save_point='employee_login_failure')
        self.assertFalse(employee_gateway.exists('User',email))
        self.assertFalse(employee_gateway.exists('Employee HRO',{'login_email':email}))
        # The narrowly scoped account-creation exception must be cleared on failure.
        with self.assertRaises(frappe.PermissionError):
            save_user(self.email(), 'Forbidden', 'Employee HRO', password='TestPassword@2026!')

    def test_privileged_hr_staff_link_requires_system_admin_review(self):
        frappe.set_user(self.users['Admin HRO'])
        with self.assertRaises(frappe.PermissionError):
            self.create(login_email=self.users['HR HRO'])
        frappe.set_user('Administrator')
        employee = self.create(login_email=self.users['HR HRO'])
        self.assertEqual(employee.user_id,self.users['HR HRO'])
        self.assertEqual(employee_gateway.get_doc('User',self.users['HR HRO']).hro_role,'HR HRO')

    def test_single_joining_date_controls_both_stored_dates(self):
        employee = self.create(login_email=self.email(), original_joining_date=None,
                               current_company_joining_date='2025-08-01')
        employee.reload()
        self.assertEqual(str(employee.original_joining_date),'2025-08-01')
        employee.current_company_joining_date = '2025-09-01'
        employee.original_joining_date = '2030-01-01'
        employee.save()
        employee.reload()
        self.assertEqual(employee.original_joining_date,employee.current_company_joining_date)
        self.assertEqual(str(employee.original_joining_date),'2025-09-01')
        from sr_hrms.services.employee_repository import fieldname
        self.assertEqual(frappe.get_meta('Employee').get_field(fieldname('current_company_joining_date')).label,'Joining Date')
        self.assertTrue(frappe.get_meta('Employee').get_field(fieldname('original_joining_date')).hidden)

    def test_address_dates_are_not_required_or_used_for_validation(self):
        employee = self.create(login_email=self.email(), addresses=[{
            'address_type':'Current', 'address_line_1':'Test address', 'city':'Delhi',
            'state':'Delhi', 'country':'India', 'valid_from':'2026-10-01', 'valid_to':'2020-01-01'}])
        self.assertEqual(len(employee.addresses),1)
        for name in ('valid_from','valid_to'):
            field = employee_gateway.get_meta('SR Employee Address').get_field(name)
            self.assertTrue(field.hidden)
            self.assertFalse(field.reqd)
