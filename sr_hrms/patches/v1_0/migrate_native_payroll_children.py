"""Consolidate salary component rows into native Salary Detail, retaining IDs."""
import frappe

TARGETS = {
    'Salary Structure Component HRO': 'Salary Detail',
    'Salary Slip Component HRO': 'Salary Detail',
    'Payroll Employee Detail HRO': 'Payroll Employee Detail',
}


def execute():
    from sr_hrms.setup.native_master_schema import install
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    sources = {}
    seen = set()
    for old,new in TARGETS.items():
        if not frappe.db.exists('DocType',old):continue
        sources[old] = frappe.get_all(old,fields=['*'])
        for row in sources[old]:
            key=(new,row.name)
            if key in seen or frappe.db.exists(new,row.name):
                frappe.throw('Resolve existing native payroll detail identity: '+row.name)
            seen.add(key)
            if not frappe.db.exists(row.parenttype,row.parent):
                frappe.throw('Orphaned payroll detail requires review: '+row.name)
    install(doctypes=('Salary Detail','Payroll Employee Detail'))
    before={new:frappe.db.count(new) for new in set(TARGETS.values())}
    added={new:0 for new in before}
    for old,rows in sources.items():
        new=TARGETS[old]
        for row in rows:
            values=dict(row);values['doctype']=new
            frappe.get_doc(values).db_insert()
            added[new]+=1
        _retarget(old,new)
        frappe.db.delete('Property Setter',{'doc_type':old})
        frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    for new,count in before.items():
        if frappe.db.count(new)!=count+added[new]:frappe.throw('Payroll child row count mismatch: '+new)
    frappe.clear_cache()
