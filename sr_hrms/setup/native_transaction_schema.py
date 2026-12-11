"""Install the current forms on native schemas without overwriting core files."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from sr_hrms.setup.native_master_schema import make_property_setter


def install():
    from sr_hrms.services.native_transactions import CONFIG
    from sr_hrms.setup.native_master_schema import install as install_layout, contract
    had_active_checkbox = frappe.db.has_column('Salary Structure','custom_sr_is_active')
    create_custom_fields({'Holiday List':[dict(fieldname='custom_sr_leave_application',
        label='Leave Calculation Snapshot',fieldtype='Link',options='Leave Application',hidden=1,read_only=1),
        dict(fieldname='custom_sr_leave_calculation_snapshot',label='Internal Leave Calendar',
            fieldtype='Check',hidden=1,read_only=1,default='0')]},update=True)
    frappe.db.set_value('Holiday List', {'custom_sr_leave_application':['is','set']},
        'custom_sr_leave_calculation_snapshot', 1, update_modified=False)
    for dt in CONFIG:
        create_custom_fields({dt:[dict(fieldname='custom_sr_managed', label='Application Workflow',
            fieldtype='Check', hidden=1, read_only=1, default='0')]}, update=True)
    install_layout(doctypes=tuple(CONFIG))
    install_salary_structure_naming()
    install_salary_structure_permissions()
    if not had_active_checkbox:
        frappe.db.sql("UPDATE `tabSalary Structure` SET custom_sr_is_active=IF(is_active='Yes',1,0)")
    for dt in CONFIG:
        spec = contract(dt)
        meta = frappe.get_meta(dt)
        for field in spec['fields']:
            name = field['fieldname']
            native = meta.get_field(name)
            if dt == 'Salary Structure Assignment':
                # Preserve stored legacy values; metadata defaults apply only to new documents.
                if name in ('pf_cost_mode', 'esi_cost_mode'):
                    make_property_setter(dt, name, 'default', 'Both shares from salary', 'Text')
                if name == 'pf_share_method':
                    make_property_setter(dt, name, 'default', 'Approved company rules', 'Text')
                if 'description' in field:
                    make_property_setter(dt, name, 'description', field['description'], 'Text')
                if field['fieldtype'] == 'Section Break':
                    make_property_setter(dt, name, 'collapsible', field.get('collapsible', 0), 'Check')
                    make_property_setter(dt, name, 'collapsible_depends_on', field.get('collapsible_depends_on', ''), 'Data')
            if native.fieldtype == 'Select' and field.get('options'):
                options = list(dict.fromkeys((native.options or '').splitlines()+field['options'].splitlines()))
                make_property_setter(dt,name,'options','\n'.join(options),'Text')
            if native.fieldtype not in ('Section Break','Column Break','Tab Break'):
                make_property_setter(dt,name,'allow_on_submit',1,'Check')
            if field.get('reqd') and not native.reqd:
                make_property_setter(dt,name,'mandatory_depends_on','eval:doc.custom_sr_managed','Data')
        # These accounting inputs are mandatory for upstream journal creation.
        # The existing app payroll records calculations/payment evidence only.
        if dt == 'Payroll Entry':
            for field in ('payroll_payable_account','cost_center'):
                make_property_setter(dt,field,'reqd',0,'Check')
                make_property_setter(dt,field,'mandatory_depends_on','eval:!doc.custom_sr_managed','Data')
        for field in ('custom_sr_managed','status','docstatus'):
            if meta.has_field(field):make_property_setter(dt,field,'allow_on_submit',1,'Check')
        derived = {
            'Attendance': ('shift','in_time','out_time','leave_type'),
            'Leave Allocation': ('new_leaves_allocated','total_leaves_allocated'),
            'Leave Policy Assignment': ('effective_from','effective_to'),
            'Leave Application': ('description',),
            'Salary Structure Assignment': ('base',),
            'Salary Slip': ('rounded_total','base_gross_pay','base_net_pay','base_total_deduction','payment_days','total_working_days'),
        }
        for field in derived.get(dt, ()):
            make_property_setter(dt,field,'allow_on_submit',1,'Check')
        frappe.clear_cache(doctype=dt)
    # Use the standard employees table, retaining its existing visual layout.
    frappe.db.set_value('Payroll Employee Detail',{'parenttype':'Payroll Entry','parentfield':'employee_details'},
                        'parentfield','employees',update_modified=False)
    obsolete = frappe.db.get_value('Custom Field',{'dt':'Payroll Entry','fieldname':'employee_details'},'name')
    if obsolete:frappe.delete_doc('Custom Field',obsolete,ignore_permissions=True)


def install_salary_structure_naming():
    """Generate the internal ID instead of asking for a second structure name."""
    make_property_setter('Salary Structure', None, 'autoname', 'hash', 'Data', for_doctype=True)
    frappe.clear_cache(doctype='Salary Structure')


def install_salary_structure_permissions():
    """Salary templates and active assignments use native submitted documents."""
    from frappe.permissions import update_permission_property

    for doctype in ('Salary Structure', 'Salary Structure Assignment'):
        for role in ('Admin HRO', 'HR HRO'):
            if frappe.db.exists('Custom DocPerm', {'parent': doctype, 'role': role,
                                                 'permlevel': 0, 'create': 1, 'write': 1}):
                update_permission_property(doctype, role, 0, 'submit', 1, validate=False)
        frappe.clear_cache(doctype=doctype)
