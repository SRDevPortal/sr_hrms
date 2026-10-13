"""Stable launcher entrypoint for the HRO workspace."""
import frappe

no_cache = 1


def get_context(context):
    # Frappe 15's app launcher compares workspace names against unslugged
    # routes. Use a landing redirect to preserve the canonical Desk URL.
    frappe.local.flags.redirect_location = "/app/hr-home-hro"
    raise frappe.Redirect
