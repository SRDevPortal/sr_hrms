import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime
from sr_hrms.single_company import company

class PeopleEvent(Document):
    def validate(self):
        if frappe.session.user != 'Administrator' and not {'HR HRO', 'Admin HRO'} & set(frappe.get_roles()):
            frappe.throw('Only HR or Admin can manage People Committee events.', frappe.PermissionError)
        if self.company != company(): frappe.throw('Choose the configured company.')
        if self.ends_on and get_datetime(self.ends_on)<get_datetime(self.starts_on):
            frappe.throw('End time cannot be before start time.')
    def on_trash(self):
        from sr_hrms.single_company import is_admin
        if is_admin() or ('HR HRO' in frappe.get_roles() and self.company == company()):
            return
        frappe.throw('Cancel the event instead of deleting it.')
