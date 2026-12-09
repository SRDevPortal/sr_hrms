"""Private joining attachments without URL-based File cloning.

Frappe v15 File.before_insert infers privacy from a supplied URL. A private
remote URL does not start with /private, so URL copies can become public File
records. Insert bytes instead and let the configured storage writer handle them.
Never repair a remote object's ACL by changing its database privacy flag.
"""
from pathlib import Path
import secrets

import frappe


def require_private(file, doctype, name, label='Document'):
    if (file.attached_to_doctype != doctype or file.attached_to_name != name
            or not file.is_private):
        frappe.throw(f'{label}: attachment ownership or private storage verification failed. '
                     'Ask HR to request a replacement upload; do not change the privacy flag manually.')


def create_private(content, filename, doctype, name, field=None, label='Upload'):
    """Run normal File/storage hooks, then verify the persisted attachment."""
    file = frappe.get_doc(dict(doctype='File',
        file_name=secrets.token_hex(12) + Path(filename).suffix.lower(),
        content=content, is_private=1, attached_to_doctype=doctype,
        attached_to_name=name, attached_to_field=field))
    file.insert(ignore_permissions=True)
    file.reload()  # Storage hooks may have changed the persisted document.
    require_private(file, doctype, name, label)
    return file


def copy_private(source, application, employee, label):
    require_private(source, 'Joining Application', application, label)
    # Use the provider's content reader; never fetch an arbitrary remote URL or
    # copy its URL into a new File (which resets privacy on supported Frappe v15).
    try:
        content = source.get_content()
    except Exception:
        frappe.throw(f'{label}: private document could not be read from storage. '
                     'Ask the administrator to check the private storage reader and retry.')
    if not content:
        frappe.throw(f'{label}: private document is empty. Request a replacement upload.')
    return create_private(content, source.file_name, 'Employee', employee, label=label)


def audit(application):
    """Read-only, non-whitelisted bench diagnostic; never changes existing files."""
    import json
    doc = frappe.get_doc('Joining Application', application)
    issues = []
    for item in json.loads(doc.documents or '[]'):
        for version in item.get('versions', []):
            file = frappe.db.get_value('File', version.get('file'),
                ['name', 'is_private', 'attached_to_doctype', 'attached_to_name'], as_dict=True)
            if not file or not file.is_private or (file.attached_to_doctype, file.attached_to_name) != ('Joining Application', doc.name):
                issues.append(dict(code=item['code'], file=version.get('file'), issue='Missing, non-private or wrong owner'))
    return dict(application=doc.name, issues=issues)
