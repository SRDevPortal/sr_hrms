import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def install():
    create_custom_fields({'Employee':[
        dict(fieldname='custom_sr_login_invited_on',label='Login invitation queued on',fieldtype='Datetime',read_only=1,no_copy=1,hidden=1),
        dict(fieldname='custom_sr_login_invited_by',label='Login invited by',fieldtype='Link',options='User',read_only=1,no_copy=1,hidden=1),
        dict(fieldname='custom_sr_login_invite_queue',label='Login invitation queue',fieldtype='Data',read_only=1,no_copy=1,hidden=1),
    ]}, update=True)
