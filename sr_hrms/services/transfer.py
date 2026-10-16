"""Compatibility entry points for the retired multi-company transfer workflow."""
import frappe


def process_scheduled_transfers():
    return None


def execute_transfer(transfer_name):
    frappe.throw("Company transfers are unavailable in this single-company SR HRMS.", frappe.PermissionError)
