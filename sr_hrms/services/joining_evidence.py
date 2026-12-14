"""Validate current joining evidence at every workflow boundary without rewriting files."""
import frappe


def bank_details_allowed(item, details):
    # The bank requirement explicitly allows complete bank details OR a cheque.
    # Relative contact/ID text is not a replacement for an Aadhaar attachment.
    return item.get('code') == 'bank' and all(
        str(details.get(key) or '').strip()
        for key in ('bank_holder', 'bank_account_number', 'ifsc_code'))


def errors(application, items, details, phase='submit', category=None):
    result = {}
    if not isinstance(items, list):
        return {'document.__checklist': 'The document checklist is invalid. Ask HR to review the application before continuing.'}
    for position, item in enumerate(items, 1):
        code = item.get('code') if isinstance(item, dict) else None
        if not isinstance(code, str) or not code.strip() or code != code.strip():
            # Do not skip or infer a requirement from its label/status: that could
            # allow a malformed mandatory document to bypass a workflow gate.
            result[f'document.__row_{position}'] = (
                f'Document row {position}: the document code is missing or invalid. '
                'Ask HR to review the application before continuing.')
            continue
        label = item.get('label') or code
        key = 'document.' + code
        status = item.get('status')
        required = bool(item.get('required'))
        due = phase in ('verify', 'activate') or item.get('stage') != 'Joining'
        if code == 'physical_photos':
            continue  # Historical physical receipt is not a digital upload gate.
        if status in ('Waived', 'Not Applicable'):
            if (status == 'Not Applicable' and category == 'Fresher'
                    and item.get('applies') == 'Experienced' and item.get('reason') == 'Fresher checklist'
                    and not item.get('versions')):
                continue  # Template applicability, not a discretionary HR waiver.
            if ((required and not item.get('waivable')) or not item.get('verified_by')
                    or not str(item.get('reason') or '').strip()):
                result[key] = label + ': HR must record a permitted exception with a reason.'
            continue
        versions = item.get('versions') or []
        # A rejected upload can only be replaced, not excused by candidate text.
        if status == 'Rejected' and (versions or (required and due)):
            result[key] = label + ': upload a replacement requested by HR.'
            continue
        if versions:
            latest = versions[-1]
            file = frappe.db.get_value('File', latest.get('file'),
                ['name', 'is_private', 'attached_to_doctype', 'attached_to_name',
                 'file_url', 'file_size'], as_dict=True) if latest.get('file') else None
            if not file:
                result[key] = label + ': the uploaded file is missing. Upload a replacement.'
            elif (not file.is_private or file.attached_to_doctype != 'Joining Application'
                    or file.attached_to_name != application):
                result[key] = label + ': private attachment verification failed. Ask HR to request a replacement upload.'
            elif not file.file_url or not file.file_size or file.file_size <= 0:
                result[key] = label + ': the uploaded file is empty or incomplete. Upload a replacement.'
            elif latest.get('scan') != 'Clean':
                result[key] = label + ': upload validation has not completed. Upload a replacement.'
        elif not bank_details_allowed(item, details):
            if phase == 'verify' or status in ('Uploaded', 'Verified') or (required and due):
                result[key] = label + ': upload the mandatory document before continuing.'
        if (phase in ('approve', 'convert', 'activate') and required and due
                and status != 'Verified' and key not in result):
            result[key] = label + ': HR must verify this requirement before continuing.'
    return result


def enforce(application, items, details, phase, category=None):
    issues = errors(application, items, details, phase, category)
    if issues:
        frappe.local.response['joining_field_errors'] = issues
        frappe.throw('Resolve these joining documents: ' + '; '.join(issues.values()))
