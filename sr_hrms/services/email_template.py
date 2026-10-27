"""Shared, email-client-friendly layout for HR HRO notifications."""
from urllib.parse import quote
import frappe
from frappe.utils import escape_html, get_url


def notification_html(row, *, preview=False):
    from sr_hrms.services.email_settings import settings, context, expand
    config = settings()
    values = context()
    company = escape_html(config.brand_name or values['company'])
    subtitle = escape_html(config.subtitle or 'People & HR HRO')
    color = config.header_color or '#16345c'
    import re
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color): color = '#16345c'
    signature = escape_html(expand(config.signature or '{company} HR HRO Team', values)).replace('\n', '<br>')
    footer = escape_html(expand(config.footer or 'Sent by {company} SR HRMS.', values))
    subject = escape_html(row.subject or 'HR HRO notification')
    paragraphs = ''.join(
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155">'
        + escape_html(line) + '</p>'
        for line in (row.message or '').splitlines() if line.strip())
    action = ''
    if row.get('reference_doctype') and row.get('reference_name') and not preview:
        from sr_hrms.services.public_links import record_path, login_url
        url = login_url(record_path(row.reference_doctype,row.reference_name))
        if url.startswith(('https://', 'http://')):
            action = f'<p style="margin:24px 0 8px"><a href="{escape_html(url)}" style="background:#2563eb;color:#ffffff;text-decoration:none;padding:13px 22px;border-radius:6px;display:inline-block;font-weight:600">Open in SR HRMS</a></p>'
    label = 'DESIGN PREVIEW · NO ACTION REQUIRED' if preview else 'HR HRO NOTIFICATION'
    return f'''<div style="background:#f1f5f9;padding:28px 12px;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px">
<tr><td style="padding:24px 28px;background:{color};color:#ffffff;border-radius:10px 10px 0 0">
<div style="font-size:22px;font-weight:bold">{company}</div><div style="font-size:13px;margin-top:6px;color:#dbeafe">{subtitle}</div></td></tr>
<tr><td style="padding:28px"><p style="font-size:11px;letter-spacing:1px;color:#2563eb;font-weight:bold;margin:0 0 14px">{label}</p>
<h1 style="margin:0 0 22px;font-size:24px;line-height:32px;color:#0f172a">{subject}</h1>
<p style="font-size:15px;color:#334155;margin:0 0 18px">Hello,</p>
<div style="border-left:3px solid #2563eb;padding:4px 0 0 18px">{paragraphs}</div>{action}
<p style="margin:26px 0 0;font-size:14px;line-height:22px;color:#475569">Regards,<br><strong>{signature}</strong></p></td></tr>
<tr><td style="padding:18px 28px;border-top:1px solid #e2e8f0;font-size:12px;line-height:19px;color:#64748b">{footer}</td></tr>
</table></div>'''
