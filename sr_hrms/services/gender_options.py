"""Keep onboarding choices compatible with Employee storage validation."""
import frappe


def ensure_master_choices():
    # Preserve choices supported by the existing HRMS Employee contract.
    # Older sites may be missing Non-binary in the upstream Gender master.
    for value in ('Female', 'Male', 'Non-binary', 'Prefer not to say'):
        if not frappe.db.exists('Gender', value):
            frappe.get_doc(dict(doctype='Gender', gender=value)).insert(ignore_permissions=True)
    return master_choices()


def master_choices():
    return frappe.get_all('Gender', pluck='name', order_by='name')


def joining_choices():
    choices = master_choices()
    field = frappe.get_meta('Employee').get_field('custom_sr_gender')
    if field and field.fieldtype == 'Select':
        allowed = set((field.options or '').splitlines())
        return [value for value in choices if value in allowed]
    return choices
