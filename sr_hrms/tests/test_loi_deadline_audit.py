import unittest,json
from unittest.mock import patch
import frappe
from sr_hrms.tests.test_loi_deadline import LOIDeadlineTests
from sr_hrms.services import appointments as a

class LOIAuditTests(LOIDeadlineTests):
    def test_issued_pdf_wording_agrees_with_issue_time_deadline(self):
        self.template=a.save_template(dict(self.template,policies='1) Employment policy\nSynthetic policy'),self.template['name'],self.template['revision'])
        c=self.loi()
        html=a.html(frappe.get_doc(a.LETTER,c['name']))
        self.assertFalse('within 24 hours of receipt' in html, 'PDF instructs receipt-based acceptance despite issue-based server deadline')
        self.assertIn(c['expires_at'],html)

    def test_downloaded_evidence_contains_frozen_deadline(self):
        c=self.loi();frappe.set_user(self.user)
        with patch.object(a,'now',return_value='2026-11-18 15:29:59'):
            c=self.act(c,'acknowledge',signature='Synthetic Employee',consent=1)
        a.acknowledgement_evidence(c['name'])
        evidence=json.loads(frappe.local.response.filecontent)
        self.assertEqual(evidence.get('expires_at'),c['expires_at'])
        self.assertEqual(evidence.get('deadline_timezone'),c['deadline_timezone'])

    def test_legacy_rendered_wording_preserved(self):
        self.template=a.save_template(dict(self.template,policies='1) Policy\nSynthetic policy'),self.template['name'],self.template['revision'])
        c=self.loi();doc=frappe.get_doc(a.LETTER,c['name']);details=a.data(doc)
        details.pop('deadline_wording_version',None);doc.details=json.dumps(details)
        self.assertTrue('within 24 hours of receipt' in a.html(doc))

    def test_custom_conflicting_wording_warns_before_issue(self):
        self.template=a.save_template(dict(self.template,letter_kind='Letter of Intent',policies='Please accept by email within 24 hours of receipt.'),self.template['name'],self.template['revision'])
        c=self.draft()
        self.assertTrue(c['wording_warnings'])
        self.assertTrue(self.act(c,'submit')['wording_warnings'])
