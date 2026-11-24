"""Compatibility for User lifecycle saves on older Frappe v15 releases."""
import frappe
from frappe.utils import cint


def sync_enabled(user, method=None):
    """Synchronize only the authorized User's notification enable flag.

    Older User.check_enable_disable calls toggle_notifications without passing
    ignore_permissions. Notification Settings is owner-only, so an authorized
    HR onboarding operation can fail on its nested save. Do not grant a role
    permission or impersonate Administrator: first enforce the parent User
    permission (including its server-side ignore_permissions flag), then save
    only this dependent setting in the same transaction.

    after_insert also handles a disabled onboarding User whose newly created
    Notification Settings otherwise defaults to enabled. No commit here.
    """
    user.check_permission("create" if user.is_new() else "write")
    if not user.name or not frappe.db.exists("Notification Settings", user.name):
        return
    settings = frappe.get_doc("Notification Settings", user.name)
    enabled = cint(user.enabled)
    if cint(settings.enabled) != enabled:
        settings.enabled = enabled
        settings.save(ignore_permissions=True)
