"""Use native calendars. Preserve custom period-close actions and holiday kinds."""
import frappe
from sr_hrms.patches.legacy_reader import get_legacy_doc


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    targets = ('Holiday List', 'Leave Period')
    rows = {}
    holiday_rows = frappe.get_all('Holiday HRO',fields=['name','parent']) if frappe.db.exists('DocType','Holiday HRO') else []
    for target in targets:
        old = target + ' HRO'
        if not frappe.db.exists('DocType',old):
            continue
        rows[target] = frappe.get_all(old, fields=['*'])
        for row in rows[target]:
            if frappe.db.exists(target,row.name):
                frappe.throw('Native calendar ID collision: ' + row.name)
    install()
    for target, records in rows.items():
        old = target + ' HRO'
        for row in records:
            source = get_legacy_doc(old,row.name)
            values = {f['fieldname']:source.get(f['fieldname']) for f in contract(target)['fields']
                      if f['fieldtype'] not in {'Table','Section Break','Column Break'}}
            if target == 'Holiday List':
                values['holidays'] = [dict(name=h.name,holiday_date=h.holiday_date,
                    description=h.description,holiday_type=h.holiday_type,weekly_off=0) for h in source.holidays]
            doc = frappe.get_doc(dict(values,doctype=target))
            # Native creation is Open; restore a closed period only via its normal action.
            if target == 'Leave Period':doc.status='Open'
            doc.insert(set_name=row.name,ignore_permissions=True)
            if target == 'Holiday List':
                for child in source.holidays:
                    if not frappe.db.exists('Holiday',child.name):
                        frappe.throw('Native holiday row identity was not preserved: ' + child.name)
            if target == 'Leave Period' and row.status == 'Closed':doc.close_period()
            frappe.db.set_value(target,doc.name,{k:row[k] for k in ('creation','modified','owner','modified_by')},update_modified=False)
        _retarget(old,target)
        frappe.db.delete('Property Setter',{'doc_type':old})
        frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    if frappe.db.exists('DocType','Holiday HRO'):
        # Every child must have been copied with its parent; never lose orphan rows.
        for row in holiday_rows:
            if not frappe.db.exists('Holiday',row.name):
                frappe.throw('Unmigrated holiday row: ' + row.name)
        _retarget('Holiday HRO','Holiday')
        frappe.delete_doc('DocType','Holiday HRO',force=True,ignore_permissions=True)
    frappe.clear_cache()
