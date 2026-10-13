"""Server-configured draft payroll preview on a disposable simulation site only."""
import frappe
from frappe.utils import getdate, today


def is_demo_month(company, day):
    return bool(day and frappe.conf.get("hrms_allow_simulation")
                and frappe.conf.get("allow_tests")
                and company == frappe.conf.get("hro_company")
                and getdate(day).strftime("%Y-%m") == frappe.conf.get("hrms_payroll_demo_month"))


def require_completed_month(end_date):
    if end_date and getdate(end_date) >= getdate(today()):
        frappe.throw("Demo payroll can be previewed only. Submit or mark paid after the month is completed.")
