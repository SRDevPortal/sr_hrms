import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch
import frappe
from sr_hrms.asset_version import asset_url
from sr_hrms.setup import ui_release


class TestUIRelease(unittest.TestCase):
    def test_direct_scripts_are_content_versioned(self):
        from sr_hrms import hooks
        for url in hooks.app_include_js:
            if url.startswith('/assets/sr_hrms/'):
                self.assertIn('?v=',url)
                self.assertNotEqual(url.split('?v=')[1], '1')

    def test_same_content_has_stable_url(self):
        self.assertEqual(asset_url('js/single_company.js'),asset_url('js/single_company.js'))

    def test_changed_content_changes_url(self):
        with patch.object(Path,'read_bytes',return_value=b'old'):old=asset_url('js/single_company.js')
        with patch.object(Path,'read_bytes',return_value=b'new'):new=asset_url('js/single_company.js')
        self.assertNotEqual(old,new)

    def test_wrong_asset_release_rejected(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(frappe,'get_app_path',return_value=folder), \
             patch.object(frappe,'get_site_path',return_value=str(Path(folder)/'assets')):
            with self.assertRaisesRegex(frappe.ValidationError,'different release'):ui_release.verify()

    def test_manifest_and_bundle_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            assets=Path(folder)/'assets';public=assets/'sr_hrms';public.mkdir(parents=True)
            with patch.object(frappe,'get_app_path',return_value=str(Path(folder)/'app')), \
                 patch.object(frappe,'get_site_path',return_value=str(assets)), \
                 patch.object(Path,'resolve',autospec=True,side_effect=lambda p:public if str(p)==str(Path(folder)/'app/public') else p):
                with self.assertRaisesRegex(frappe.ValidationError,'Missing assets.json'):ui_release.verify()
                (assets/'assets.json').write_text('{}')
                with self.assertRaisesRegex(frappe.ValidationError,'missing from'):ui_release.verify()
                url='/assets/sr_hrms/dist/js/sr_hrms.bundle.TEST.js'
                (assets/'assets.json').write_text(json.dumps({'sr_hrms.bundle.js':url}))
                with self.assertRaisesRegex(frappe.ValidationError,'missing or invalid'):ui_release.verify()
                bundle=public/'dist/js/sr_hrms.bundle.TEST.js';bundle.parent.mkdir(parents=True);bundle.write_text('compiled')
                self.assertEqual(ui_release.verify()['bundle'],url)
