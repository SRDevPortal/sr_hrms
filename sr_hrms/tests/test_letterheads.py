import copy
import unittest
from io import BytesIO
from unittest.mock import patch
import frappe
from sr_hrms.services import letterheads as lh


class LetterheadTests(unittest.TestCase):
    def setUp(self):
        import base64
        from PIL import Image
        frappe.set_user('Administrator')
        frappe.db.savepoint('letterhead_test')
        # Fresh sites deliberately have no seeded letterheads.
        png = BytesIO()
        Image.new('RGB', (40, 60), 'white').save(png, format='PNG')
        image = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode()
        self.row = lh.save(dict(name='Test ' + frappe.generate_hash(length=10),
            brand='Test', legal_name='Test Company', style='uploaded', background=image, repeat=1))

    def test_migrate_only_installs_fields(self):
        with patch('frappe.custom.doctype.custom_field.custom_field.create_custom_fields') as fields, \
                patch.object(frappe, 'get_doc') as get_doc:
            lh.install()
            fields.assert_called_once()
            get_doc.assert_not_called()

    def test_generic_designs_and_legacy_rendering(self):
        self.assertEqual(lh.listing()['designs'], ('classic', 'grid', 'accent', 'uploaded'))
        for old, design in lh.LEGACY_STYLES.items():
            cfg = dict(self.row, style=old, background='')
            self.assertEqual(lh.validate(cfg)['style'], design)
            self.assertIn('lh-' + design, lh.decorate('<html><head></head><body></body></html>', cfg))
            self.assertEqual(cfg['style'], old)

    def test_duplicate_default_switch_and_disable(self):
        with self.assertRaises(frappe.ValidationError):
            lh.save(self.row)
        first = lh.save(dict(self.row, default=1), self.row['name'], self.row['modified'])
        self.assertEqual(lh.default_name(), first['name'])
        with self.assertRaises(frappe.ValidationError):
            lh.remove(first['name'], first['modified'])
        with self.assertRaises(frappe.ValidationError):
            lh.save(dict(first, disabled=1), first['name'], first['modified'])
        second = lh.save(dict(first, name=first['name'] + ' copy'))
        self.assertEqual(lh.default_name(), second['name'])
        self.assertFalse(lh.snapshot(first['name'])['default'])
        with self.assertRaises(frappe.ValidationError):
            lh.remove(first['name'], first['modified'])
        current = next(x for x in lh.listing()['items'] if x['name'] == first['name'])
        if current['site_default']:
            with self.assertRaises(frappe.ValidationError):
                lh.remove(current['name'], current['modified'])

    def test_delete_only_scoped_unused_records(self):
        row = lh.save(dict(self.row, name=self.row['name'] + ' copy'))
        name = row['name']
        with patch.object(lh, 'company', return_value='Different company'):
            self.assertNotIn(name, [x['name'] for x in lh.listing()['items']])
            with self.assertRaises(frappe.PermissionError):
                lh._locked_head(name, row['modified'])
        with patch('sr_hrms.single_company.is_admin', return_value=False):
            with self.assertRaises(frappe.PermissionError):
                lh.remove(name, row['modified'])
        with self.assertRaises(frappe.ValidationError):
            lh.remove(name, 'stale')
        disabled = lh.save(dict(row, disabled=1), name, row['modified'])
        with self.assertRaises(frappe.ValidationError):
            lh.snapshot(name)
        restored = lh.save(dict(disabled, disabled=0), name, disabled['modified'])
        self.assertEqual(lh.snapshot(name)['brand'], row['brand'])
        self.assertEqual(lh.remove(name, restored['modified']), name)
        self.assertFalse(frappe.db.exists('Letter Head', name))
        self.assertTrue(frappe.db.exists('Letter Head', self.row['name']))

    def test_unmanaged_and_unassigned_cannot_be_deleted(self):
        name = self.row['name']
        for value in ('{}', frappe.as_json(dict(self.row, company=''))):
            frappe.db.set_value('Letter Head', name, lh.FIELD, value)
            with self.assertRaises(frappe.PermissionError):
                lh.remove(name, str(frappe.db.get_value('Letter Head', name, 'modified')))

    def test_references_block_removal(self):
        row = lh.save(dict(self.row, name=self.row['name'] + ' linked'))
        name = row['name']
        # Insert only reference fields in this rollback-only fixture.
        for doctype, fields in [
            ('Appointment Letter Template', dict(custom_letter_head=name)),
            ('HR Clearance Case', dict(details=frappe.as_json({'settings_snapshot': {'letter_head': name}}))),
            ('HR Clearance Case', dict(details=frappe.as_json({'relieving': {'letterhead_snapshot': row}}))),
            ('HR Clearance Case', dict(details=frappe.as_json({'previous_letters': [{'letterhead_snapshot': row}]}))),
            ('Employee Appointment Letter', dict(details=frappe.as_json({'letterhead_snapshot': row}))),
            ('Employee Appointment Letter', dict(details=frappe.as_json({'template_snapshot': {'letterhead_snapshot': row}}))),
        ]:
            with self.subTest(doctype=doctype):
                frappe.db.savepoint('letterhead_link')
                try:
                    ref = frappe.get_doc(dict(doctype=doctype, company=lh.company(), **fields))
                    ref.name = frappe.generate_hash(length=12)
                    ref.db_insert()
                    with self.assertRaises(frappe.ValidationError):
                        lh.remove(name, row['modified'])
                    self.assertTrue(frappe.db.exists('Letter Head', name))
                    if doctype == 'Appointment Letter Template':
                        with self.assertRaises(frappe.ValidationError):
                            lh.save(dict(row, disabled=1), name, row['modified'])
                finally:
                    frappe.db.rollback(save_point='letterhead_link')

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
