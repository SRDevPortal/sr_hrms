"""Keep outgoing mail polling at one minute across deployments."""
import frappe


def install():
    name = frappe.db.get_value('Scheduled Job Type',
        {'method': 'frappe.email.queue.flush'}, 'name')
    if not name:
        return
    job = frappe.get_doc('Scheduled Job Type', name)
    if job.frequency == 'Cron' and job.cron_format == '* * * * *':
        return
    job.frequency = 'Cron'
    job.cron_format = '* * * * *'
    # Preserve stopped, queue suspension and all notification/reminder settings.
    job.save(ignore_permissions=True)
