"""Additive OT configuration. Never activate policies or recalculate past payroll."""
import frappe


def execute():
    for name in ('ot_approval_stage','hr_policy_settings','overtime_approval','payroll_rule'):
        frappe.reload_doc('sr_hrms','doctype',name,force=True)
