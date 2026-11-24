"""Scoped compatibility regression tests; runnable without a live site."""
import unittest
from unittest.mock import Mock, patch

from sr_hrms.services import user_notifications as notifications


class NotificationSyncTests(unittest.TestCase):
    def setUp(self):
        self.user = Mock(name="User")
        self.user.name = "onboarding@example.invalid"
        self.user.enabled = 0
        self.user.is_new.return_value = False
        self.settings = Mock(enabled=1)
        self.runtime = patch.object(notifications, "frappe").start()
        self.addCleanup(patch.stopall)
        self.runtime.db.exists.return_value = True
        self.runtime.get_doc.return_value = self.settings

    def test_disabled_login_syncs_only_own_settings(self):
        notifications.sync_enabled(self.user)
        self.user.check_permission.assert_called_once_with("write")
        self.runtime.get_doc.assert_called_once_with("Notification Settings", self.user.name)
        self.assertEqual(self.settings.enabled, 0)
        self.settings.save.assert_called_once_with(ignore_permissions=True)
        self.runtime.db.commit.assert_not_called()

    def test_unauthorized_user_cannot_mutate_dependent_settings(self):
        self.user.check_permission.side_effect = PermissionError("User denied")
        with self.assertRaises(PermissionError):
            notifications.sync_enabled(self.user)
        self.runtime.get_doc.assert_not_called()
        self.settings.save.assert_not_called()

    def test_insert_checks_create_permission(self):
        self.user.is_new.return_value = True
        notifications.sync_enabled(self.user, "after_insert")
        self.user.check_permission.assert_called_once_with("create")

    def test_unchanged_settings_are_not_saved(self):
        self.settings.enabled = 0
        notifications.sync_enabled(self.user)
        self.settings.save.assert_not_called()

    def test_missing_settings_are_left_to_framework_creation(self):
        self.runtime.db.exists.return_value = False
        notifications.sync_enabled(self.user)
        self.runtime.get_doc.assert_not_called()

    def test_enabling_login_syncs_notifications(self):
        self.user.enabled = 1
        self.settings.enabled = 0
        notifications.sync_enabled(self.user)
        self.assertEqual(self.settings.enabled, 1)
        self.settings.save.assert_called_once_with(ignore_permissions=True)

    def test_validation_errors_propagate(self):
        self.settings.save.side_effect = ValueError("invalid setting")
        with self.assertRaises(ValueError):
            notifications.sync_enabled(self.user)


if __name__ == "__main__":
    unittest.main()
