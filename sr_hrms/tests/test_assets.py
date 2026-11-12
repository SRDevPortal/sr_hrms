import json
import unittest
from unittest.mock import patch
import frappe
from frappe.utils import today, add_days
from sr_hrms.services import assets as a
from sr_hrms.tests.test_performance import PerformanceTests


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.fixture=PerformanceTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.employee=self.fixture.employee;self.user=self.fixture.user
        self.employee.db_set('custom_sr_status','Active')
        self.employee.db_set('status','Active')
        a.save_settings(a.DEFAULTS,a.settings()['revision'])

    def asset(self,**kwargs):
        v=dict(tag='TEST-'+frappe.generate_hash(length=8),title='Synthetic laptop',category='Laptop',
            condition='Good',location='Test storage',serial_number='',accessories='Charger\nBag',notes='PRIVATE NOTE')
        v.update(kwargs)
        return a.save_asset(v)

    def act(self,doc,action,**v):
        return a.act(doc['name'],doc['revision'],action,v)

    def assign(self,doc=None,**v):
        return self.act(doc or self.asset(),'assign',**dict(employee=self.employee.name,handover_date=today(),**v))

    def test_complete_handover_ack_return_and_history(self):
        c=self.assign();self.assertEqual(c['status'],'Assigned')
        self.assertFalse(a.employee_clearance(self.employee.name)['clear'])
        frappe.set_user(self.user)
        self.assertEqual(len(a.overview()['assets']),1)
        self.assertNotIn('PRIVATE NOTE',json.dumps(a.get(c['name'])))
        c=self.act(c,'acknowledge',consent=1)
        self.assertEqual(c['details']['current']['acknowledgement'],'Acknowledged')
        frappe.set_user('Administrator')
        c=self.act(c,'return',return_date=today(),condition='Good',location='Test store')
        self.assertEqual(c['status'],'Available');self.assertFalse(c['employee'])
        self.assertEqual(len(c['details']['assignments']),1)
        self.assertTrue(a.employee_clearance(self.employee.name)['clear'])
        frappe.set_user(self.user)
        self.assertEqual(a.overview()['assets'],[])
        with self.assertRaises(frappe.PermissionError):a.get(c['name'])

    def test_duplicate_keys_and_revision(self):
        c=self.asset(serial_number='UNIQUE-123')
        with self.assertRaises(frappe.ValidationError):self.asset(tag=c['tag'].lower())
        with self.assertRaises(frappe.ValidationError):self.asset(serial_number='unique-123')
        updated=self.assign(c)
        with self.assertRaises(frappe.ValidationError):self.assign(c)
        with self.assertRaises(frappe.ValidationError):self.assign(updated)
        with self.assertRaises(frappe.ValidationError):a.save_asset(c,c['name'],c['revision'])

    def test_permissions_and_native_write(self):
        c=self.assign()
        frappe.set_user(self.fixture.other)
        with self.assertRaises(frappe.PermissionError):a.get(c['name'])
        with self.assertRaises(frappe.PermissionError):a.save_settings(a.DEFAULTS,0)
        with self.assertRaises(frappe.PermissionError):self.asset()
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):self.act(c,'return')
        with self.assertRaises(frappe.PermissionError):a.employee_clearance(self.employee.name)
        self.assertFalse(frappe.has_permission(a.ASSET,'read',doc=c['name']))
        frappe.set_user('Administrator')
        d=frappe.get_doc(a.ASSET,c['name']);d.status='Available'
        with self.assertRaises(frappe.PermissionError):d.save(ignore_permissions=True)
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):a.overview()

    def test_mismatch_resolution_and_employee_consent(self):
        c=self.assign();frappe.set_user(self.user)
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',consent=0)
        c=self.act(c,'mismatch',note='Missing charger')
        self.assertEqual(c['details']['current']['acknowledgement'],'Mismatch reported')
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',consent=1)
        frappe.set_user('Administrator');c=self.act(c,'resolve',note='Charger handed over')
        frappe.set_user(self.user);c=self.act(c,'acknowledge',consent=1)
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',consent=1)
        c=self.act(c,'report_issue',note='Battery failure')
        self.assertTrue(a.overview()['assets'][0]['has_issue'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'report_issue',note='Duplicate')

    def test_damage_accessories_repair_and_retirement(self):
        c=self.assign()
        with self.assertRaises(frappe.ValidationError):self.act(c,'return',return_date=today(),condition='Good',location='Store',missing_accessories='Unknown',note='Missing')
        with self.assertRaises(frappe.ValidationError):self.act(c,'return',return_date=today(),condition='Damaged',location='Store')
        c=self.act(c,'return',return_date=today(),condition='Damaged',location='Store',missing_accessories='Bag',note='Broken screen and missing bag')
        self.assertEqual(c['status'],'Maintenance')
        with self.assertRaises(frappe.ValidationError):self.assign(c)
        c=self.act(c,'repair_complete',condition='Good',note='Screen repaired, bag replaced')
        c=self.act(c,'retire',note='End of service life')
        with self.assertRaises(frappe.ValidationError):self.assign(c)

    def test_lost_asset_keeps_clearance_pending(self):
        c=self.assign();c=self.act(c,'lost',note='Lost in transit')
        self.assertFalse(a.employee_clearance(self.employee.name)['clear'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'retire',note='Lost')
        c=self.act(c,'return',return_date=today(),condition='Good',location='Recovered store')
        self.assertEqual(c['status'],'Available')

    def test_date_active_employee_and_login_validation(self):
        c=self.asset()
        with self.assertRaises(frappe.ValidationError):self.act(c,'assign',employee=self.employee.name,handover_date=add_days(today(),1))
        with self.assertRaises(frappe.ValidationError):self.assign(c,expected_return=add_days(today(),-1))
        self.employee.db_set('status','Inactive')
        with self.assertRaises(frappe.ValidationError):self.assign(c)
        self.employee.db_set('status','Active');frappe.db.set_value('User',self.user,'enabled',0)
        with self.assertRaises(frappe.ValidationError):self.assign(c)

    def test_settings_snapshot_and_email_failure(self):
        config=dict(a.DEFAULTS,email_notifications=1)
        a.save_settings(config,a.settings()['revision'])
        with patch.object(frappe,'sendmail',side_effect=RuntimeError('Synthetic SMTP outage')):
            c=self.assign()
        self.assertEqual(c['status'],'Assigned')
        self.assertIn('unavailable',c['details']['current']['delivery'])
        a.save_settings(dict(config,acknowledgement_required=0),a.settings()['revision'])
        self.assertEqual(a.get(c['name'])['details']['current']['acknowledgement'],'Pending')
        with patch.object(frappe,'sendmail',return_value=None) as mail:
            c=self.act(c,'resend')
            self.assertEqual(mail.call_args.kwargs['recipients'],[self.user])
        with self.assertRaises(frappe.ValidationError):self.act(c,'resend')

    def test_invalid_settings_photo_and_cross_company(self):
        with self.assertRaises(frappe.ValidationError):a.save_settings(dict(a.DEFAULTS,backdate_days=-1),a.settings()['revision'])
        with self.assertRaises(frappe.ValidationError):a.save_settings(dict(a.DEFAULTS,categories=[]),a.settings()['revision'])
        with self.assertRaises(frappe.ValidationError):self.asset(photo='data:image/svg+xml;base64,abc')
        c=self.asset();frappe.db.set_value(a.ASSET,c['name'],'company',None)
        with self.assertRaises(frappe.PermissionError):a.get(c['name'])

    def test_photo_sanitization_and_optional_acknowledgement(self):
        from PIL import Image
        from io import BytesIO
        import base64
        stream=BytesIO();Image.new('RGB',(40,40),(22,107,101)).save(stream,'PNG')
        image='data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()
        c=self.asset(photo=image)
        self.assertTrue(c['details']['photo'].startswith('data:image/jpeg;base64,'))
        a.save_settings(dict(a.DEFAULTS,acknowledgement_required=0),a.settings()['revision'])
        self.employee.db_set('user_id',None)
        c=self.assign(c)
        self.assertEqual(c['details']['current']['acknowledgement'],'Not required')
        self.assertEqual(c['details']['current']['delivery'],'No linked login')

    def test_missing_accessory_alone_requires_maintenance(self):
        c=self.assign()
        c=self.act(c,'return',return_date=today(),condition='Good',location='Test store',missing_accessories='Charger',note='Charger not returned')
        self.assertEqual(c['status'],'Maintenance')
        self.assertEqual(c['details']['assignments'][0]['returned']['missing'],['Charger'])

    def test_relinked_login_revokes_old_access_and_preserves_history(self):
        # Exercise a retryable delivery explicitly; queued mail must not be
        # resent merely because the employee's login has changed.
        with patch.object(frappe,'sendmail',side_effect=RuntimeError('Synthetic delivery failure')):
            c=self.assign()
        self.employee.db_set('user_id',self.fixture.other)
        frappe.set_user(self.user)
        self.assertEqual(a.overview()['assets'],[])
        for operation in (lambda:a.get(c['name']), lambda:self.act(c,'acknowledge',consent=1),
                          lambda:self.act(c,'mismatch',note='Old login')):
            with self.assertRaises(frappe.PermissionError):operation()
        frappe.set_user(self.fixture.other)
        self.assertEqual(a.overview()['assets'][0]['name'],c['name'])
        c=self.act(c,'acknowledge',consent=1)
        self.assertEqual(c['details']['current']['acknowledged_by'],self.fixture.other)
        self.assertEqual(c['details']['current']['recipient'],self.user)
        frappe.set_user('Administrator')
        with patch.object(frappe,'sendmail') as mail:
            c=self.act(c,'resend')
            mail.assert_not_called()
        self.assertIn('original recipient will not be emailed',c['details']['current']['delivery'])

    def test_return_exception_blocks_clearance_until_explicit_resolution(self):
        c=self.assign()
        c=self.act(c,'return',return_date=today(),condition='Good',location='Store',missing_accessories='Charger',note='Still owed')
        self.assertFalse(a.employee_clearance(self.employee.name)['clear'])
        c=self.act(c,'repair_complete',condition='Good',note='Company supplied replacement')
        self.assertFalse(a.employee_clearance(self.employee.name)['clear'])
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):self.act(c,'resolve_return',return_index=0,outcome='Waived by HR',note='Not allowed')
        frappe.set_user('Administrator')
        with self.assertRaises(frappe.ValidationError):self.act(c,'resolve_return',return_index=0,outcome='Waived by HR')
        c=self.act(c,'resolve_return',return_index=0,outcome='Recovered / repaired',note='Charger received by HR')
        self.assertTrue(a.employee_clearance(self.employee.name)['clear'])
        self.assertEqual(c['details']['assignments'][0]['returned']['missing'],['Charger'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'resolve_return',return_index=0,outcome='Waived by HR',note='Duplicate')

    def test_used_categories_cannot_be_removed_or_renamed(self):
        self.asset()
        config=a.settings()
        for categories in ([x for x in config['categories'] if x['category']!='Laptop'],
                           [dict(x,category='Notebook') if x['category']=='Laptop' else x for x in config['categories']]):
            with self.assertRaises(frappe.ValidationError):a.save_settings(dict(config,categories=categories),config['revision'])
        self.assertIn('Laptop',[x['category'] for x in a.settings()['categories']])
        a.save_settings(dict(config,categories=config['categories']+[dict(category='New test category',accessories='')]),config['revision'])
