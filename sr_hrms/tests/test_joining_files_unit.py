"""Exercise the v15 URL privacy regression and storage postconditions without a bench."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class File:
    def __init__(self, values, store):
        self.__dict__.update(values)
        self.store = store
        self.file_url = values.get('file_url')

    def insert(self, **kwargs):
        # Frappe v15.79 File.set_is_private, before the storage writer.
        if self.file_url:
            self.is_private = int(self.file_url.startswith('/private'))
        self.file_url = 'https://private-storage.invalid/' + self.file_name
        self.name = str(len(self.store))
        self.store.append(self)
        return self

    def reload(self):
        return self

    def get_content(self):
        return self.content


class PrivateAttachments(unittest.TestCase):
    def setUp(self):
        self.files = []
        self.frappe = types.ModuleType('frappe')
        self.frappe.get_doc = lambda values: File(values, self.files)
        def fail(message): raise ValueError(message)
        self.frappe.throw = fail
        self.modules = patch.dict(sys.modules, {'frappe': self.frappe})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        path = Path(__file__).resolve().parents[1] / 'services/joining_files.py'
        spec = importlib.util.spec_from_file_location('joining_files_under_test', path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def upload(self, app='QA-A', content=b'PNG synthetic'):
        return self.module.create_private(content, 'test.png', 'Joining Application', app)

    def test_old_remote_url_insert_loses_privacy(self):
        f = File(dict(file_url='https://private-storage.invalid/original.png',
                      file_name='copy.png', is_private=1), self.files).insert()
        self.assertEqual(f.is_private, 0)

    def test_repeated_and_distinct_uploads_remain_private_and_scoped(self):
        for app, content in [('QA-A', b'same'), ('QA-A', b'same'), ('QA-B', b'same'), ('QA-B', b'other')]:
            f = self.upload(app, content)
            self.assertEqual((f.is_private, f.attached_to_name, f.content), (1, app, content))

    def test_conversion_writes_bytes_not_remote_url(self):
        original = self.upload()
        copied = self.module.copy_private(original, 'QA-A', 'EMP-QA', 'PAN')
        self.assertEqual((copied.is_private, copied.attached_to_doctype, copied.attached_to_name), (1, 'Employee', 'EMP-QA'))
        self.assertEqual(copied.content, original.content)
        self.assertEqual(original.attached_to_name, 'QA-A')

    def test_public_or_foreign_source_never_copied(self):
        for field, value in [('is_private', 0), ('attached_to_name', 'FOREIGN')]:
            f = self.upload()
            setattr(f, field, value)
            count = len(self.files)
            with self.assertRaisesRegex(ValueError, 'PAN: attachment'):
                self.module.copy_private(f, 'QA-A', 'EMP-QA', 'PAN')
            self.assertEqual(len(self.files), count)

    def test_storage_hook_privacy_downgrade_rejected_after_reload(self):
        def reload(file): file.is_private = 0
        with patch.object(File, 'reload', reload):
            with self.assertRaisesRegex(ValueError, 'private storage verification failed'):
                self.upload()

    def test_storage_hook_ownership_change_rejected(self):
        def reload(file): file.attached_to_name = 'FOREIGN'
        with patch.object(File, 'reload', reload):
            with self.assertRaises(ValueError): self.upload()

    def test_unreadable_storage_has_actionable_error(self):
        original = self.upload()
        with patch.object(File, 'get_content', side_effect=OSError('storage offline')):
            with self.assertRaisesRegex(ValueError, 'PAN: private document could not be read'):
                self.module.copy_private(original, 'QA-A', 'EMP-QA', 'PAN')

    def test_empty_source_rejected(self):
        with self.assertRaisesRegex(ValueError, 'document is empty'):
            self.module.copy_private(self.upload(content=b''), 'QA-A', 'EMP-QA', 'PAN')


if __name__ == '__main__': unittest.main()
