"""Rollback-only integration coverage for the older Frappe notification guard."""
import unittest
from unittest.mock import patch

import frappe

from sr_hrms.services.user_notifications import sync_enabled


class UserNotificationIntegrationTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.savepoint("notification_sync_uat")
        self.users = []
        for label in ("editor", "target"):
            email = "notification-" + label + "-" + frappe.generate_hash(length=10) + "@example.invalid"
            frappe.get_doc(dict(doctype="User", name=email, email=email,
                first_name=label, enabled=1, user_type="System User",
                send_welcome_email=0)).db_insert()
            self.users.append(email)
        self.editor, self.target = self.users
        frappe.get_doc(dict(doctype="Notification Settings", name=self.target,
            enabled=1, enable_email_notifications=0)).insert(ignore_permissions=True)
        frappe.set_user(self.editor)

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="notification_sync_uat")
        for user in self.users:
            frappe.clear_cache(user=user)

    def test_old_framework_failure_then_scoped_fix(self):
        from frappe.desk.doctype.notification_settings.notification_settings import toggle_notifications
        # This is the nested call made by older User.check_enable_disable.
        with self.assertRaises(frappe.PermissionError):
            toggle_notifications(self.target, enable=0)
        user = frappe.get_doc("User", self.target)
        user.enabled = 0
        # Employee onboarding has already authorized this specific parent save.
        user.flags.ignore_permissions = True
        sync_enabled(user)
        user.check_enable_disable()
        self.assertEqual(frappe.db.get_value("Notification Settings", self.target, "enabled"), 0)
        self.assertEqual(frappe.db.get_value("Notification Settings", self.target, "enable_email_notifications"), 0)
        user.enabled = 1
        sync_enabled(user)
        user.check_enable_disable()
        self.assertEqual(frappe.db.get_value("Notification Settings", self.target, "enabled"), 1)
        # No general cross-user settings permission was introduced.
        settings = frappe.get_doc("Notification Settings", self.target)
        settings.enable_email_notifications = 1
        with self.assertRaises(frappe.PermissionError):
            settings.save()

    def test_unprivileged_parent_is_denied_before_child_write(self):
        user = frappe.get_doc("User", self.target)
        user.enabled = 0
        with self.assertRaises(frappe.PermissionError):
            sync_enabled(user)
        self.assertEqual(frappe.db.get_value("Notification Settings", self.target, "enabled"), 1)

    def test_hooks_cover_initial_settings_and_repeat_user_saves(self):
        from sr_hrms import hooks
        handler = "sr_hrms.services.user_notifications.sync_enabled"
        self.assertIn(handler, hooks.doc_events["User"]["before_validate"])
        self.assertIn(handler, hooks.doc_events["User"]["after_insert"])

    def test_disabled_user_insert_creates_disabled_settings(self):
        from copy import deepcopy
        # Simulate the refreshed hook cache after deployment, preserving other
        # installed applications' hooks and the normal User controller.
        events = deepcopy(frappe.get_doc_hooks())
        handler = "sr_hrms.services.user_notifications.sync_enabled"
        for event in ("before_validate", "after_insert"):
            handlers = events.setdefault("User", {}).setdefault(event, [])
            if handler not in handlers:
                handlers.append(handler)
        email = "notification-new-" + frappe.generate_hash(length=10) + "@example.invalid"
        self.users.append(email)
        with patch.object(frappe, "get_doc_hooks", return_value=events), \
                patch("frappe.sendmail") as mail, patch("frappe.enqueue"), \
                patch("frappe.core.doctype.user.user.throttle_user_creation"):
            user = frappe.get_doc(dict(doctype="User", email=email,
                first_name="TEST notification onboarding", enabled=0,
                user_type="System User", send_welcome_email=0))
            user.insert(ignore_permissions=True)
            self.assertEqual(frappe.db.get_value("Notification Settings", email, "enabled"), 0)
            user.first_name = "TEST repeat save"
            user.save(ignore_permissions=True)
            self.assertEqual(frappe.db.get_value("User", email, "enabled"), 0)
            mail.assert_not_called()
