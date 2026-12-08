"""Company-controlled business employee codes; native document IDs are separate."""
import re
import frappe


def code_for_new_profile(company, prefix='SYNC-EMP-'):
    mode = frappe.db.get_value('Company', company, 'custom_sr_employee_code_mode') or 'Manual'
    if mode == 'Manual':
        return ''
    if mode != 'Automatic':
        frappe.throw('Choose Manual or Automatic employee codes in Company settings.')
    from frappe.model.naming import make_autoname
    return make_autoname(prefix + '.#####')


def require_code_editor(company):
    from sr_hrms.single_company import is_admin
    if is_admin():
        return
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    require_company_hr_manager(company)


def validate_business_code(code, pending, old_code=None, company=None):
    if old_code and old_code != code:
        require_code_editor(company)
        if not code:
            frappe.throw('An assigned Employee Code cannot be cleared. Enter a replacement code.')
    if not code and pending:
        return
    if not code:
        frappe.throw('Enter the company Employee Code before activating this employee.')
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9_/-]{0,29}', code):
        frappe.throw('Employee code must contain 1-30 letters, digits, hyphens, underscores or slashes.')
