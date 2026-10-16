"""Move leave types and salary components to their standard HRMS masters."""
import frappe


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    types = ('Leave Type', 'Salary Component')
    sources = {}
    for target in types:
        old = target + ' HRO'
        if not frappe.db.exists('DocType', old):
            continue
        rows = frappe.get_all(old, fields=['*'])
        for row in rows:
            if frappe.db.exists(target, row.name):
                frappe.throw('Resolve existing native master before migration: ' + row.name)
            label = 'leave_type_name' if target == 'Leave Type' else 'component_name'
            native_label = 'leave_type_name' if target == 'Leave Type' else 'salary_component'
            if frappe.db.exists(target, {native_label: row.get(label)}):
                frappe.throw('Resolve duplicate native master label before migration: ' + row.get(label))
            if row.company != frappe.conf.sr_hrms_company:
                frappe.throw('Unmapped policy master company: ' + row.name)
        sources[target] = rows
    install(doctypes=types)
    for target, rows in sources.items():
        before = frappe.db.count(target)
        for row in rows:
            values = {field['fieldname']: row.get(field['fieldname']) for field in contract(target)['fields']
                      if field['fieldtype'] not in {'Section Break', 'Column Break'}}
            if target == 'Salary Component':
                values['type'] = row.component_type
            doc = frappe.get_doc(dict(values, doctype=target))
            doc.insert(set_name=row.name, ignore_permissions=True)
            frappe.db.set_value(target, doc.name, {key:row[key] for key in
                ('creation','modified','owner','modified_by')}, update_modified=False)
        if frappe.db.count(target) != before + len(rows):
            frappe.throw('Native master count mismatch: ' + target)
        _retarget(target + ' HRO', target)
        frappe.db.delete('Property Setter', {'doc_type':target + ' HRO'})
        frappe.delete_doc('DocType', target + ' HRO', force=True, ignore_permissions=True)
    frappe.clear_cache()
