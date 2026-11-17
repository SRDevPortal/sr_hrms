import re
from string import Formatter
import frappe
from frappe.model.document import Document


class HREmailSettings(Document):
    @frappe.whitelist()
    def preview(self):
        self.check_permission('read')
        from sr_hrms.services.email_settings import onboarding_content
        from sr_hrms.services.email_template import notification_html
        employee = frappe._dict(full_name='Sample Employee HRO', user_id='employee@example.test',
                                current_company_joining_date='2026-11-01')
        subject, message = onboarding_content(employee)
        return notification_html(frappe._dict(subject=subject, message=message), preview=True)

    def validate(self):
        from sr_hrms.services.request_notifications import relevant
        if relevant(self):
            from sr_hrms.single_company import company
            from sr_hrms.services.policy_approvals import valid_user
            for user in (self.get('request_hr_recipients') or '').splitlines():
                user = user.strip()
                if user and (not (user == 'Administrator' or set(frappe.get_roles(user)) & {'HR HRO', 'Admin HRO', 'HR Manager HRO'}) or not valid_user(user, company())):
                    frappe.throw('Request recipients must be enabled HR or HRMS Admin users belonging to this company.')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', self.header_color or ''):
            frappe.throw('Header Color must be a six-digit hex color, for example #16345c.')
        allowed = {'company', 'employee_name', 'login_email', 'joining_date'}
        for field in ('signature', 'footer', 'onboarding_subject', 'onboarding_body'):
            try:
                for _, name, spec, conversion in Formatter().parse(self.get(field) or ''):
                    if name is not None and (name not in allowed or spec or conversion):
                        raise ValueError()
            except ValueError:
                frappe.throw('Use only the supported plain placeholders in ' + field + '.')
