import json
import unittest
from unittest.mock import patch

import frappe

from sr_hrms.services import company_workflows as wf, joining, appointment_salary
from sr_hrms.tests import test_joining as fixture


class WorkflowTests(unittest.TestCase):
    setUp = fixture.JoiningTests.setUp
    tearDown = fixture.JoiningTests.tearDown
    login = fixture.JoiningTests.login

    def configure(self):
        return frappe.get_doc(dict(
            doctype=wf.SETTINGS, company=joining.company(), enabled=1, signing=1,
            agreements=[dict(title=t, body='Agreed terms <img src=x>', version_label='1', consent='I accept')
                        for t in ['Joining kit', 'NDA', 'Undertaking']])).insert()

    def test_admin_controls_and_editor_scope(self):
        self.assertEqual(wf.editor_options(), {})
        cfg = self.configure()
        cfg.esi_editor = cfg.field_editor = 1
        cfg.save()
        self.assertTrue(wf.editor_options(cfg.company)['esi'])
        self.assertIn('alternate_mobile_no', wf.editor_options()['fields'])
        self.assertEqual(wf.editor_options('Unrelated company'), {})
        with patch.object(wf, 'company', return_value='Unrelated company'):
            self.assertFalse(wf.permission(cfg))
            self.assertIsNone(wf.settings_for(cfg.company))
        cfg.agreements[1].title = cfg.agreements[0].title
        with self.assertRaises(frappe.ValidationError):
            cfg.save()

    def test_signing(self):
        config = self.configure()
        self.assertNotIn('agreements', joining.get_application(self.app['name']))
        self.app = joining.create_invitation(dict(candidate_name='Signing Test',
            email=frappe.generate_hash(length=8)+'@example.invalid',
            joining_date='2026-12-01', template='Standard Joining'))
        session = self.login()
        saved_body = config.agreements[0].body
        config.agreements[0].body = 'Updated terms'
        config.save()
        first = self.app['agreements'][0]
        self.assertEqual(first['text']['body'], saved_body)
        with self.assertRaises(frappe.ValidationError):
            wf.require_signed(joining.application(self.app['name']))
        for digest, name, consent in [('bad', 'Signing Test', 1), (first['digest'], 'Wrong', 1),
                                      (first['digest'], 'Signing Test', 0)]:
            with self.assertRaises(frappe.ValidationError):
                joining.sign_agreement(session, self.app['revision'], digest, name, consent)
        for row in self.app['agreements']:
            rev = self.app['revision']
            self.app = joining.sign_agreement(session, rev, row['digest'], 'Signing Test', 1)
            with self.assertRaises(frappe.ValidationError):
                joining.sign_agreement(session, rev, row['digest'], 'Signing Test', 1)
            with self.assertRaises(frappe.ValidationError):
                joining.sign_agreement(session, self.app['revision'], row['digest'], 'Signing Test', 1)
        for row in self.app['agreements']:
            self.assertIn('Signed by Signing Test', row['receipt'])
            self.assertNotIn('<img', row['receipt'])
            self.assertIn(row['digest'], row['receipt'])
        doc = joining.application(self.app['name'])
        wf.require_signed(doc)
        self.assertEqual(len([r for r in self.app['agreements'] if r['signed']]), 3)
        self.assertEqual(len([e for e in joining.view(doc)['events'] if e.action == 'Document signed']), 3)
        with patch.object(wf, 'company', return_value='Another tenant'):
            self.assertIsNone(wf.settings_for(doc.company))
            with self.assertRaises(frappe.PermissionError):
                wf.read(doc)
        doc.workflow_snapshot = doc.workflow_snapshot.replace('Agreed terms', 'Altered')
        with self.assertRaises(frappe.ValidationError):
            wf.require_signed(doc)

    def test_checklist(self):
        from sr_hrms.services.joining_schema import bharat_requirements
        cfg = self.configure()
        role = frappe.get_doc(dict(doctype='Designation', designation_name='Role '+frappe.generate_hash(length=7))).insert()
        title = 'Medical '+frappe.generate_hash(length=7)
        frappe.get_doc(dict(doctype='Joining Checklist Template', title=title, enabled=1,
                            requirements=json.dumps(bharat_requirements(True)))).insert()
        cfg.routing = 1
        cfg.append('routes', dict(designation=role.name, checklist=title))
        cfg.save()
        values = dict(candidate_name='Doctor', email=frappe.generate_hash(length=8)+'@example.invalid',
                      joining_date='2026-12-01', template='Standard Joining')
        with self.assertRaises(frappe.ValidationError):
            joining.create_invitation(values)
        app = joining.create_invitation(dict(values, designation=role.name))
        self.assertEqual(app['assigned_checklist'], title)
        self.assertEqual(len(app['documents']), 9)
        self.assertTrue(next(i for i in app['documents'] if i['code']=='academic_degree')['required'])
        cfg.enabled = 0
        cfg.save()
        self.assertEqual(wf.prepare(cfg.company, values), ('Standard Joining', None))
        with self.assertRaises(frappe.ValidationError):
            wf.accept(joining.application(app['name']), app['agreements'][0]['digest'], 'Doctor', 1)


class CalculationTests(unittest.TestCase):
    def test_mixed_cost_recovery(self):
        for recovery, net, ctc in [(0, 28210, 33790), (2790, 25420, 31000), (790, 27420, 33000)]:
            rows = [dict(group=group, label=label, monthly=value, is_recovery=int(label=='Recovery'))
                    for group,label,value in [('Earnings','Gross',31000),
                        ('Employee deductions','PF',2790), ('Employer contributions','Employer PF',2790),
                        ('Employee deductions','Recovery',recovery)]]
            s = appointment_salary.normalize(dict(rows=rows), strict=True)
            self.assertEqual(s, appointment_salary.normalize(s))
            self.assertEqual(float(s['totals']['net']['monthly']), net)
            self.assertEqual(float(s['totals']['ctc']['monthly']), ctc)

    def test_priority(self):
        rows = [frappe._dict(department=d, designation=r, checklist=t)
                for d,r,t in [('D',None,'Department'), (None,'R','Role'), ('D','R','Both')]]
        for d,r,t in [('D','R','Both'), ('Other','R','Role'), ('D','Other','Department'), ('X','Y',None)]:
            self.assertEqual(wf.route(rows,d,r),t)
