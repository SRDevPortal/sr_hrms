"""Resumable day-wise attendance processing, including asynchronous closing."""
import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, today
from frappe.utils.background_jobs import get_job_status
from sr_hrms.services.attendance.rules import require_company_hr_manager


def processing_health(doc):
    """Read real queue state; never enqueue or restart work while polling."""
    if doc.status != 'Processing':
        return dict(state=doc.processing_state or doc.status, retryable=False, message=doc.processing_error or '')
    try:
        from frappe.utils.background_jobs import get_queue, get_workers
        status = get_job_status(doc.processing_job) if doc.processing_job else None
        if status in ('failed', 'stopped', 'canceled', 'finished') or status is None:
            return dict(state='Interrupted', retryable=True,
                message='The background job stopped or was not queued. Retry attendance verification; existing attendance will not be duplicated.')
        if status == 'started':
            return dict(state='Running', retryable=False, message='Verifying attendance one day at a time.')
        queue = get_queue(frappe.conf.get('attendance_processing_queue') or 'long')
        workers = [w for w in get_workers(queue) if w.get_state() in ('idle', 'busy')]
        if not workers:
            return dict(state='Waiting for worker', retryable=False,
                message='Attendance is queued, but no worker is available. Ask the system administrator to start the attendance queue worker. Do not confirm again.')
        return dict(state='Queued', retryable=False, message='Waiting for an available worker. This is the same processing run.')
    except Exception:
        return dict(state='Queue unavailable', retryable=False,
            message='Unable to read the background queue. Contact the system administrator; do not start another run.')


def _lock(name):
    frappe.db.sql('select name from `tabAttendance Period` where name=%s for update', name)
    return frappe.get_doc('Attendance Period', name)


def _enqueue(doc):
    job_id = f'attendance-period::{doc.name}::{doc.processing_run}::{doc.processed_days}'
    doc.db_set('processing_job', job_id, update_modified=False)
    frappe.enqueue('sr_hrms.services.attendance.period_processing.process_day',
        period=doc.name, run=doc.processing_run, day=str(doc.next_processing_date),
        queue=frappe.conf.get('attendance_processing_queue') or 'long', timeout=1800,
        enqueue_after_commit=True, job_id=job_id, deduplicate=True)


def queue_period(period, close=False):
    require_company_hr_manager(period.company)
    doc = _lock(period.name)
    require_company_hr_manager(doc.company)
    if doc.status == 'Closed':
        frappe.throw(_('Reopen the period before processing.'))
    if doc.status == 'Processing':
        job = doc.processing_job or f'attendance-period::{doc.name}'
        if get_job_status(job) in ('queued', 'started', 'deferred', 'scheduled'):
            frappe.throw(_('Attendance processing is already queued or running.'))
    if close and getdate(doc.to_date) > getdate(today()):
        frappe.throw(_('A future attendance period cannot be closed.'))
    end = min(getdate(doc.to_date), getdate(today()))
    if getdate(doc.from_date) > end:
        frappe.throw(_('Attendance processing cannot start for a future period.'))
    # Always restart verification on an explicit retry: source data may have
    # changed since a failed run. Existing attendance is recalculated in place.
    doc.flags.period_action = True
    doc.status = 'Processing'
    doc.processing_run = frappe.generate_hash(length=16)
    doc.processing_state = 'Queued'
    doc.processing_error = ''
    doc.close_requested = int(close)
    doc.processing_end = end
    doc.next_processing_date = doc.from_date
    doc.processed_days = 0
    doc.total_processing_days = (end - getdate(doc.from_date)).days + 1
    doc.save(ignore_permissions=True)
    _enqueue(doc)
    period.update(doc.as_dict())
    return {'status': 'Queued', 'total_days': doc.total_processing_days}


def process_day(period, run, day):
    from sr_hrms.services.attendance.processor import run_attendance_processing
    doc = _lock(period)
    if (doc.status != 'Processing' or doc.processing_run != run
            or getdate(doc.next_processing_date) != getdate(day)):
        return  # A stale/delivered-twice job must not advance a different run.
    from sr_hrms.services.attendance.rules import _period_processing_context
    token = _period_processing_context.set(period)
    frappe.db.savepoint('period_day')
    try:
        from sr_hrms.services.attendance.period_scope import employees
        log = run_attendance_processing(doc.company, day, day, trigger_type='Manual', employees=employees(doc))
        doc.last_processing_log = log
        if frappe.db.get_value('Attendance Processing Log', log, 'status') != 'Completed':
            doc.flags.period_action = True
            doc.status = 'Open'
            doc.processing_state = 'Failed'
            doc.processing_error = _('Resolve the errors in processing log {0}, then retry.').format(log)
            doc.save(ignore_permissions=True)
            return
        doc.processed_days += 1
        doc.flags.period_action = True
        if getdate(day) < getdate(doc.processing_end):
            doc.next_processing_date = add_days(day, 1)
            doc.processing_state = 'Queued'
            doc.save(ignore_permissions=True)
            _enqueue(doc)
        else:
            if doc.close_requested:
                doc._validate_ready_to_close()
                doc.status = 'Closed'
                doc.closed_by = frappe.session.user
                doc.closed_on = now_datetime()
            else:
                doc.status = 'Open'
            doc.processing_state = 'Completed'
            doc.processing_error = ''
            doc.save(ignore_permissions=True)
    except Exception as exc:
        # Includes RQ JobTimeoutException. Preserve prior committed days and
        # make the failure visible rather than leaving the form Processing.
        frappe.db.rollback(save_point='period_day')
        doc = frappe.get_doc('Attendance Period', period)
        doc.flags.period_action = True
        doc.status = 'Open'
        doc.processing_state = 'Failed'
        doc.processing_error = str(exc)[:1000]
        doc.save(ignore_permissions=True)
        frappe.log_error(title='Attendance period processing failed')
    finally:
        _period_processing_context.reset(token)
