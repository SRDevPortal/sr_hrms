import frappe


def settings():
    return frappe.get_single('HR Email Settings HRO')


def context(employee=None):
    return dict(company=frappe.conf.get('hro_company') or 'SR HRMS',
                employee_name=employee.full_name if employee else '',
                login_email=employee.user_id if employee else '',
                joining_date=str(employee.current_company_joining_date or '') if employee else '')


def expand(text, values):
    # Simple substitutions only: never execute user-entered templates.
    for key, value in values.items():
        text = (text or '').replace('{'+key+'}', str(value or ''))
    return text or ''


def onboarding_content(employee):
    config = settings()
    values = context(employee)
    return (expand(config.onboarding_subject or 'Welcome to {company}, {employee_name}!', values),
            expand(config.onboarding_body or 'Your account is ready. Login: {login_email}. Contact HR HRO for access.', values))
