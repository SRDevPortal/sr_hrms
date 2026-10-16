"""Read-only verification of the final native HRMS schema cutover."""
import json
from pathlib import Path

import frappe


def run():
    root = Path(frappe.get_app_path('sr_hrms'))
    mapping = json.loads((root / 'setup/contracts/retired_doctype_map.json').read_text(encoding='utf-8'))
    legacy = frappe.get_all('DocType', filters={'name': ['like', '% HRO']}, pluck='name')
    links = {}
    for dt, parent in (('DocField', 'parent'), ('Custom Field', 'dt')):
        links[dt] = frappe.get_all(dt, filters={'fieldtype': ['in', ['Link', 'Table', 'Table MultiSelect']],
            'options': ['like', '% HRO']}, fields=[parent, 'fieldname', 'options'])
    setters = frappe.get_all('Property Setter', filters={'property': 'options', 'value': ['like', '% HRO']},
        fields=['doc_type', 'field_name', 'value'])
    setters = [row for row in setters if frappe.db.exists('DocType', row.doc_type)
               and (field := frappe.get_meta(row.doc_type).get_field(row.field_name))
               and field.fieldtype in ('Link', 'Table', 'Table MultiSelect')]
    patch_names = [line.strip() for line in (root / 'patches.txt').read_text().splitlines()
                   if line.strip().startswith('sr_hrms.')]
    unrecorded = [name for name in patch_names if not frappe.db.exists('Patch Log', {'patch': name, 'skipped': 0})]
    missing = sorted({target for target in mapping.values() if not frappe.db.exists('DocType', target)})
    targets = []
    for old, target in mapping.items():
        meta = frappe.db.get_value('DocType', target, ['module', 'issingle'], as_dict=True) or frappe._dict()
        module = meta.module
        targets.append(dict(previous=old, current=target, module=module,
            storage='application support' if module == 'SR HRMS' else 'standard ERPNext/HRMS',
            active_rows=(int(bool(frappe.db.exists('Singles', {'doctype': target}))) if meta.issingle
                         else frappe.db.count(target)) if target not in missing else None,
            workflow_disabled=(old == 'Employee Company Transfer HRO')))
    counts = {dt: frappe.db.count(dt) for dt in ('Employee', 'Attendance', 'Employee Checkin',
        'Leave Allocation', 'Salary Structure Assignment', 'Salary Structure', 'Payroll Entry', 'Salary Slip')}
    from sr_hrms.services.native_leave_scheduler import NATIVE_EXPIRY_JOB
    jobs = {method: frappe.db.get_value('Scheduled Job Type', {'method': method}, 'stopped')
            for method in (NATIVE_EXPIRY_JOB, 'sr_hrms.services.native_leave_scheduler.process_expired_native_allocations',
                           'sr_hrms.services.leave_accrual.credit_monthly_leave')}
    credit_conflicts = frappe.db.sql('''SELECT a.name FROM `tabLeave Allocation` a
        JOIN `tabLeave Type` t ON t.name=a.leave_type
        WHERE a.custom_sr_managed=1 AND a.docstatus=1 AND t.is_earned_leave=1''', pluck=True)
    scheduler_routing = jobs[NATIVE_EXPIRY_JOB] == 1 and all(
        stopped == 0 for method, stopped in jobs.items() if method != NATIVE_EXPIRY_JOB)
    from frappe.utils.scheduler import is_scheduler_inactive
    result = dict(site=frappe.local.site, active_hro_doctypes=legacy, legacy_links=links,
        legacy_option_overrides=setters, unrecorded_patches=unrecorded, missing_targets=missing,
        original_doctypes=len(mapping), mappings=targets, counts=counts,
        scheduler_jobs=jobs, duplicate_credit_owners=credit_conflicts,
        scheduler_active=not is_scheduler_inactive(verbose=False),
        passed=not (legacy or any(links.values()) or setters or unrecorded or missing or credit_conflicts)
               and scheduler_routing)
    return result
