import copy
import unittest
from io import BytesIO
from unittest.mock import patch
import frappe
from sr_hrms.services import letterheads as lh


class LetterheadTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.row=next(x for x in lh.listing()['items'] if x['company']==lh.company())
        frappe.db.savepoint('letterhead_test')

    def tearDown(self):
        frappe.db.rollback(save_point='letterhead_test');frappe.set_user('Administrator')

    def test_scope_disabled_and_guest(self):
        with patch.object(lh,'company',return_value='Different company'):
            with self.assertRaises(frappe.ValidationError):lh.snapshot(self.row['name'])
        frappe.db.set_value('Letter Head',self.row['name'],'disabled',1)
        with self.assertRaises(frappe.ValidationError):lh.snapshot(self.row['name'])
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):lh.listing()

    def test_validation_and_escaping(self):
        for change in [dict(color='red;display:none'),dict(logo='https://example.invalid/a.png'),dict(opacity=90),dict(margin=0)]:
            with self.assertRaises(frappe.ValidationError):lh.validate(dict(self.row,**change))
        html=lh.preview(dict(self.row,brand='<script>alert(1)</script>',logo='',background='',style='sriaas'))
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)

    def test_null_company_template_can_be_configured(self):
        doc=frappe.get_doc('Letter Head',self.row['name'])
        cfg=lh.config(doc);cfg['company']=None
        doc.set(lh.FIELD,frappe.as_json(cfg));doc.save(ignore_permissions=True)
        row=next(x for x in lh.listing()['items'] if x['name']==doc.name)
        saved=lh.save(dict(row,company=lh.company()),doc.name,row['modified'])
        self.assertEqual(saved['company'],lh.company())
        self.assertEqual(lh.snapshot(doc.name)['company'],lh.company())

    def test_snapshot_version_and_stale_save(self):
        frozen=copy.deepcopy(lh.snapshot(self.row['name']))
        changed=lh.save(dict(self.row,address='Changed test address'),self.row['name'],self.row['modified'])
        self.assertEqual(changed['revision'],frozen['revision']+1)
        self.assertNotEqual(frozen['address'],lh.snapshot(self.row['name'])['address'])
        with self.assertRaises(frappe.ValidationError):lh.save(self.row,self.row['name'],self.row['modified'])

    def test_multipage_branding_and_plain_pdf(self):
        from pypdf import PdfReader
        cfg=dict(self.row,logo='',background='',style='sriaas',brand='BRANDTEST',repeat=1)
        html=lh.preview(cfg).replace('This preview shows the selected letterhead.', '<br>'.join('Body line '+str(i) for i in range(100)))
        reader=PdfReader(BytesIO(lh.pdf_bytes(html,cfg)))
        self.assertGreater(len(reader.pages),1)
        for page in reader.pages:self.assertIn('BRANDTEST',page.extract_text())
        cfg['repeat']=0
        reader=PdfReader(BytesIO(lh.pdf_bytes(html,cfg)))
        self.assertIn('BRANDTEST',reader.pages[0].extract_text())
        self.assertNotIn('BRANDTEST',reader.pages[1].extract_text())
        plain=PdfReader(BytesIO(lh.pdf_bytes(html,cfg,True)))
        self.assertNotIn('BRANDTEST',''.join(p.extract_text() for p in plain.pages))

    def test_uploaded_artwork_and_readable_content(self):
        from pypdf import PdfReader
        cfg=dict(self.row,repeat=1)
        self.assertTrue(cfg['background'])
        for value in ['https://invalid/image.png','data:image/jpeg;base64,bm90LWltYWdl']:
            with self.assertRaises(frappe.ValidationError):lh.validate(dict(cfg,background=value))
        markup=lh.preview(cfg).replace('This preview shows the selected letterhead.', '<br>'.join('Readable line '+str(i) for i in range(100)))
        pdf=PdfReader(BytesIO(lh.pdf_bytes(markup,cfg)))
        self.assertGreater(len(pdf.pages),1)
        self.assertIn('Readable',pdf.pages[0].extract_text())
        self.assertTrue(all(len(list(p.images)) for p in pdf.pages))
        cfg['repeat']=0
        first=PdfReader(BytesIO(lh.pdf_bytes(markup,cfg)))
        self.assertTrue(len(list(first.pages[0].images)))
        self.assertFalse(len(list(first.pages[1].images)))
        plain=PdfReader(BytesIO(lh.pdf_bytes(markup,cfg,True)))
        self.assertTrue(all(not len(list(p.images)) for p in plain.pages))
