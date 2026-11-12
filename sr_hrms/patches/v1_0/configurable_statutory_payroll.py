"""Add calculation options without rewriting site policies or approved rules."""
import frappe


def execute():
    frappe.reload_doc('sr_hrms','doctype','company_payroll_settings',force=True)
