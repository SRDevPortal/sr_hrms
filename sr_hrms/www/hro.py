"""Stable launcher entrypoint for the HRO workspace."""
import frappe

no_cache = 1


def get_context(context):
    # Frappe 15's app launcher compares workspace names against unslugged
    # routes. Use a landing redirect to preserve the canonical Desk URL.
    from sr_hrms.single_company import company
    frappe.local.flags.redirect_location = ("/app/hrms" if company()
                                            else "/app/company/new-company")
    raise frappe.Redirect
