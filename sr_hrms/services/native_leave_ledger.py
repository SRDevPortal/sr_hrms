"""Keep native leave-balance queries consistent with dated app policy snapshots."""
import json

import frappe
from sr_hrms.services.leave import iter_dates


def calculation_calendar(application):
    """Freeze non-chargeable dates in a native Holiday List for native queries.

    HRMS derives consumed days using the ledger's calendar. The application's
    approved chargeable-date snapshot must therefore survive later schedule and
    policy changes, including calendar-day versus working-day rules.
    """
    existing = frappe.db.get_value('Holiday List', {'custom_sr_leave_application':application.name}, 'name')
    if existing:return existing
    charged = json.loads(application.chargeable_dates or '{}')
    holidays = [dict(holiday_date=day,description='Non-chargeable leave date',holiday_type='Company')
                for day in iter_dates(application.from_date,application.to_date) if str(day) not in charged]
    doc = frappe.get_doc(dict(doctype='Holiday List',company=application.company,
        holiday_list_name='Leave calculation '+application.name,from_date=application.from_date,
        to_date=application.to_date,custom_sr_leave_application=application.name,
        custom_sr_leave_calculation_snapshot=1,holidays=holidays))
    doc.flags.leave_calculation_snapshot = True
    return doc.insert(ignore_permissions=True).name


def validate_calendar(doc, method=None):
    if doc.name and frappe.db.get_value('Holiday List',doc.name,'custom_sr_leave_calculation_snapshot'):
        frappe.throw('An approved leave calculation calendar is immutable.')
    if doc.name and frappe.db.get_value('Holiday List',doc.name,'custom_sr_leave_application'):
        frappe.throw('An approved leave calculation calendar is immutable.')
    if not doc.get('custom_sr_leave_application') and not doc.get('custom_sr_leave_calculation_snapshot'):return
    if not doc.is_new() or not doc.flags.leave_calculation_snapshot:
        frappe.throw('An approved leave calculation calendar is immutable.')


def cancel_consumption(application_name, reversal_name):
    # Keep the signed audit entries used by custom reports, but cancel both
    # sides for HRMS: native balance queries ignore cancelled ledger rows.
    frappe.db.set_value('Leave Ledger Entry', {'reference_doctype':'Leave Application',
        'reference_name':application_name,'transaction_category':'Application'}, 'docstatus',2,update_modified=False)
    frappe.db.set_value('Leave Ledger Entry',reversal_name,'docstatus',2,update_modified=False)
