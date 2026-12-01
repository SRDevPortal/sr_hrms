"""Dispatch newly committed emails without waiting for the scheduler."""
from functools import partial

import frappe
from frappe.email.doctype.email_queue.email_queue import EmailQueue
from frappe.utils import get_datetime, now_datetime


def is_due(doc):
    return not doc.send_after or get_datetime(doc.send_after) <= now_datetime()


def queue_new_email(doc, method=None):
    if doc.status != 'Not Sent' or not is_due(doc):
        return
    # A failed request must never send an invitation/OTP for rolled-back data.
    frappe.db.after_commit.add(partial(enqueue_committed, doc.name))


def enqueue_committed(name):
    try:
        # Savepoint rollbacks do not remove after_commit callbacks in Frappe.
        if not frappe.db.exists('Email Queue', name):
            return
        frappe.enqueue('sr_hrms.services.fast_email.send', name=name,
            queue='short', timeout=300, job_id='hrms-email-' + name,
            deduplicate=True)
    except Exception:
        # The durable Email Queue row remains available to the scheduled retry.
        # Do not turn an already committed HR action into a failed API response.
        frappe.log_error(title='Immediate email dispatch unavailable',
            message='Email Queue ' + name + ' will use the scheduled sender.')


def send(name):
    if frappe.db.exists('Email Queue', name):
        frappe.get_doc('Email Queue', name).send()


class ImmediateEmailQueue(EmailQueue):
    @frappe.whitelist(methods=['POST'])
    def retry_sending(self):
        self.check_permission('write')
        return super().retry_sending()

    def send(self, smtp_server_instance=None, force_send=False):
        # Both the immediate worker and Frappe's scheduled sender use this
        # controller. Lock and re-read, including when a worker holds an old doc.
        current = frappe.get_doc('Email Queue', self.name, for_update=True)
        if current.status in ('Sent', 'Sending') or (not force_send and not is_due(current)):
            return
        # Upstream commits status=Sending before connecting to SMTP, releasing
        # the row lock only after the claim is visible to competing workers.
        return EmailQueue.send(current, smtp_server_instance=smtp_server_instance,
            force_send=force_send)
