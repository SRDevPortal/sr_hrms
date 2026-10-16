"""Keep native expiry jobs outside the application's settlement workflow."""
import frappe
from frappe.utils import today

NATIVE_EXPIRY_JOB = 'hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry.process_expired_allocation'


def configure():
    # Frappe synchronizes all apps' jobs before after_migrate. Replace only this
    # selector; expiry calculations for unmanaged records remain upstream.
    frappe.db.set_value('Scheduled Job Type', {'method': NATIVE_EXPIRY_JOB}, 'stopped', 1)


def restore_before_uninstall():
    frappe.db.set_value('Scheduled Job Type', {'method': NATIVE_EXPIRY_JOB}, 'stopped', 0)


def process_expired_native_allocations():
    from hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry import create_expiry_ledger_entry
    carry_types = frappe.get_all('Leave Type', filters={'expire_carry_forwarded_leaves_after_days': ['>', 0]}, pluck='name') or ['']
    # Same eligibility and carry-forward grouping as installed HRMS, excluding
    # managed allocations whose dated policy controls expiry/cash/carry-forward.
    rows = frappe.db.sql('''SELECT l.leaves, l.to_date, l.from_date, l.employee, l.leave_type,
        l.is_carry_forward, l.transaction_name AS name, l.transaction_type
        FROM `tabLeave Ledger Entry` l
        WHERE NOT EXISTS (SELECT name FROM `tabLeave Ledger Entry`
            WHERE transaction_name=l.transaction_name AND transaction_type='Leave Allocation'
              AND name<>l.name AND docstatus=1
              AND (is_carry_forward=l.is_carry_forward OR (is_carry_forward=0 AND leave_type NOT IN %s)))
          AND l.transaction_type='Leave Allocation' AND l.to_date<%s
          AND NOT EXISTS (SELECT name FROM `tabLeave Allocation` a
              WHERE a.name=l.transaction_name AND a.custom_sr_managed=1)''', (carry_types, today()), as_dict=True)
    if rows:
        create_expiry_ledger_entry(rows)
    return len(rows)
