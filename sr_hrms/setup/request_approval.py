"""Additive defaults retain HR-only approvals; never enable two-stage on migrate."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.permissions import update_permission_property
from sr_hrms.setup.native_master_schema import _permission


def install():
    rows = [dict(fieldname='custom_sr_request_approval_section', label='Attendance and Roster Approvals', fieldtype='Section Break')]
    for key, label in [('regularization', 'Attendance Correction Approval'), ('roster', 'Shift / Weekly-off Change Approval')]:
        rows.append(dict(fieldname=f'custom_sr_{key}_approval', label=label, fieldtype='Select',
            options='HR only\nTL then HR', default='HR only', insert_after=rows[-1]['fieldname'],
            description='TL is the employee reporting manager. Changes affect newly submitted requests, not pending approvals.'))
    fields = {'Company': rows}
    for dt in ('Attendance Regularization', 'Work Schedule Exception'):
        fields[dt] = [dict(fieldname='custom_sr_approval_section', fieldtype='Section Break', label='Approval Routing')]
        for key, label, kind, options in [
            ('approval_mode','Approval Mode','Data',None), ('approval_stage','Approval Stage','Data',None),
            ('approval_tl','Team Leader','Link','User'), ('approval_tl_by','TL Reviewed By','Link','User'),
            ('approval_hr_by','HR Reviewed By','Link','User'), ('approval_history','Approval History','Long Text',None)]:
            row = dict(fieldname='custom_sr_'+key, label=label, fieldtype=kind, read_only=1, no_copy=1,
                       insert_after=fields[dt][-1]['fieldname'])
            if key == 'approval_stage':
                row['in_list_view'] = row['in_standard_filter'] = 1
            if options: row['options'] = options
            fields[dt].append(row)
    create_custom_fields(fields, update=True)
    dt = 'Work Schedule Exception'
    if not frappe.db.exists('Custom DocPerm', {'parent':dt}):
        for row in frappe.get_all('DocPerm', filters={'parent':dt}, fields=['*']): _permission(dt, row)
    _permission(dt, dict(role='Employee HRO', permlevel=0, read=1, create=1, write=1))
    for action in ('read','create','write'):
        update_permission_property(dt,'Employee HRO',0,action,1,validate=False)
    frappe.clear_cache(doctype=dt)


def restrict_shared_administration():
    """Remove only HRMS-owned global grants; native/custom admin roles are untouched."""
    from sr_hrms.services.employee_access import BRIDGE_ROLES
    mutations = ('write','create','delete','submit','cancel','amend','import','share')
    for dt in ('User','Email Account'):
        if not frappe.db.exists('Custom DocPerm', {'parent':dt}):
            for row in frappe.get_all('DocPerm', filters={'parent':dt}, fields=['*']): _permission(dt,row)
        for row in frappe.get_all('Custom DocPerm', filters={'parent':dt,'role':['in',list(BRIDGE_ROLES)]}, fields=['name','role','permlevel']):
            actions = mutations if dt == 'User' else mutations + ('read','select','report','export','print','email')
            for action in actions:
                update_permission_property(dt,row.role,row.permlevel,action,0,validate=False)
        frappe.clear_cache(doctype=dt)
    frappe.clear_cache()
