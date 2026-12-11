import base64
import ast
import importlib.util
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from html import escape
from PIL import Image
from bs4 import BeautifulSoup

spec = importlib.util.spec_from_file_location('signatory', Path(__file__).parents[1] / 'services' / 'appointment_signatory.py')
signatory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signatory)


class SignatoryTests(unittest.TestCase):
    def image(self, size=(100, 80)):
        output = BytesIO()
        Image.new('RGBA', size, (0, 0, 0, 0)).save(output, 'PNG')
        return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()

    def template(self):
        return dict(signatory_image=self.image(), signatory_display_name='HR <Name>', signatory_title='HR & Admin')

    def test_normalizes_and_preserves_transparency(self):
        normalized = signatory.normalize_image(self.image((900, 400)))
        image = Image.open(BytesIO(base64.b64decode(normalized.split(',')[1])))
        self.assertEqual(image.mode, 'RGBA')
        self.assertLessEqual(image.width, 600)
        self.assertLessEqual(image.height, 240)
        self.assertEqual(signatory.normalize_image(''), '')

    def test_rejects_urls_svg_invalid_and_oversized_images(self):
        for value in ('https://example.org/sign.png', 'data:image/svg+xml;base64,AAAA', 'data:image/png;base64,AAAA', self.image((2001,2000)), 'x'*700001):
            with self.subTest(value=value[:40]), self.assertRaises(ValueError):
                signatory.normalize_image(value)

    def test_draft_artwork_is_inside_company_cell_above_line(self):
        soup = BeautifulSoup(signatory.company_cell(self.template(), None, 'For Company'), 'html.parser')
        self.assertEqual(len(soup.select('td.company-signatory img')), 1)
        self.assertIn('electronic approval pending', soup.get_text())
        self.assertEqual(soup.select_one('.signature').get_text(), 'HR <Name>')
        self.assertIsNone(soup.find('name'))
        self.assertLess(str(soup).index('signatory-artwork'), str(soup).index('class="signature"'))

    def test_issued_letter_retains_authenticated_approval(self):
        signature = dict(name='Approved Name', user='hr@example.org', at='2026-12-11')
        html = signatory.company_cell(self.template(), signature, 'For Company')
        self.assertIn('Approved Name', html)
        self.assertIn('hr@example.org', html)
        self.assertNotIn('approval pending', html)

    def test_render_does_not_mutate_snapshot_or_approval(self):
        template = self.template()
        original = dict(template)
        signatory.company_cell(template, None, 'For Company')
        self.assertEqual(template, original)

    def test_real_renderer_keeps_employee_cell_separate_and_legacy_layout_unchanged(self):
        source = Path(__file__).parents[1] / 'services' / 'appointments.py'
        node = next(n for n in ast.parse(source.read_text(encoding='utf-8')).body if isinstance(n, ast.FunctionDef) and n.name == 'second_generation_html')
        details = dict(template_snapshot=dict(self.template(), layout_version=3, logo_data='', company_address='Office', accent_color='#123456', font_size=14, footer_text='Confidential'), values=dict(employee_name='Demo Employee', issue_date='2026-12-11'), body='Test appointment', policies='')
        namespace = dict(data=lambda doc: details, cint=lambda v: int(v or 0), escape=escape)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
        with patch.dict('sys.modules', {'sr_hrms.services.appointment_signatory': signatory}):
            markup = namespace['second_generation_html'](SimpleNamespace(company='Test Company', status='Draft', name='DEMO-LETTER', employee='EMP-DEMO', get=lambda key: 'EMP-DEMO'))
            soup = BeautifulSoup(markup, 'html.parser')
            cells = soup.select('.signatures td')
            self.assertEqual(len(cells[0].select('img')), 1)
            self.assertFalse(cells[1].select('img'))
            self.assertIn('Awaiting electronic acknowledgement', cells[1].get_text())
            details['template_snapshot']['signatory_image'] = ''
            markup = namespace['second_generation_html'](SimpleNamespace(company='Test Company', status='Draft', name='DEMO-LETTER', employee='EMP-DEMO', get=lambda key: 'EMP-DEMO'))
            self.assertNotIn('signatory-artwork', markup)


if __name__ == '__main__':
    unittest.main()
