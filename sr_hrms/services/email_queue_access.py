"""Explicit mutation checks for users with read-only queue visibility."""
import frappe


@frappe.whitelist(methods=['POST'])
def send_now(name: str, force_send: bool = False):
    doc = frappe.get_doc('Email Queue', name)
    doc.check_permission('write')
    from frappe.email.doctype.email_queue.email_queue import send_now as native_send_now
    return native_send_now(name, force_send=force_send)
