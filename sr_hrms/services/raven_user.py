"""Keep optional Raven avatar copying from blocking an authorized HRMS sync."""
from pathlib import Path

import frappe
from raven.raven.doctype.raven_user.raven_user import RavenUser

from sr_hrms.single_company import _employee_sync_user


class HRORavenUser(RavenUser):
    def update_photo_from_user(self):
        user = _employee_sync_user.get()
        if user is None or user.name != self.user:
            return super().update_photo_from_user()

        source = user.get('user_image') or ''
        # Let the installed file/storage provider try first, including S3.
        # Only a missing local source avatar is recoverable here.
        if not source.startswith(('/files/', '/private/files/')) or self.user_image:
            return super().update_photo_from_user()
        source_file = frappe.get_doc({
            'doctype': 'File', 'file_url': source, 'file_name': source.rsplit('/', 1)[-1],
        })
        expected_path = Path(source_file.get_full_path()).resolve()
        savepoint = 'hro_optional_raven_photo'
        frappe.db.savepoint(savepoint)
        previous_photo = self.user_image
        try:
            return super().update_photo_from_user()
        except FileNotFoundError as exc:
            if not exc.filename or Path(exc.filename).resolve() != expected_path:
                raise
            frappe.db.rollback(save_point=savepoint)
            self.user_image = previous_photo
            user.flags.hro_missing_photo = True
            frappe.logger('sr_hrms').warning(
                'Employee sync continued without Raven photo for user %s: source file missing', self.user
            )
