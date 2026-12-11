"""Signature artwork belongs to the company signature cell, never the page background."""
import base64
import re
from html import escape
from io import BytesIO


def normalize_image(value):
    if not value:
        return ''
    try:
        from PIL import Image
        if not isinstance(value, str) or len(value) > 700000:
            raise ValueError()
        if not re.fullmatch(r'data:image/(png|jpeg);base64,[A-Za-z0-9+/=\s]+', value):
            raise ValueError()
        raw = base64.b64decode(value.split(',', 1)[1], validate=True)
        if len(raw) > 500000:
            raise ValueError()
        image = Image.open(BytesIO(raw))
        if image.format not in ('PNG', 'JPEG') or image.width * image.height > 4000000:
            raise ValueError()
        image.thumbnail((600, 240))
        output = BytesIO()
        image.convert('RGBA').save(output, format='PNG')
        return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()
    except Exception as exc:
        raise ValueError('Use a PNG or JPEG signature image below 500 KB and 4 megapixels.') from exc


def company_cell(template, signature, label):
    # Artwork is visual branding, not evidence of an approval action.
    image = normalize_image(template.get('signatory_image'))
    name = (signature or {}).get('name') or template.get('signatory_display_name') or ''
    approval = ('<small>' + escape(signature['user']) + '<br>' + escape(signature['at']) + '</small>') if signature else '<small>Sample artwork - electronic approval pending</small>'
    return ('<td class="company-signatory"><b>' + escape(label) + '</b>'
            '<div class="signatory-artwork" style="height:58px;margin:8px 0 0;">'
            '<img alt="Company signature and stamp" src="' + image + '" '
            'style="display:block;max-width:160px;max-height:56px;width:auto;height:auto;"></div>'
            '<div class="signature" style="margin-top:0;padding-top:5px;">' + escape(name) + '</div>'
            '<small>' + escape(template.get('signatory_title') or '') + '</small>' + approval + '</td>')
