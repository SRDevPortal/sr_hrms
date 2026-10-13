"""Resumable, administrator initiated User-to-Employee HRO backfill."""
import frappe
from frappe import _
from sr_hrms.api.user_employee_sync import require_sync_admin, sync

JOB_ID = 'sr-hrms-user-employee-sync'
STATE_KEY = 'sr_hrms:employee_sync:state'


def candidate_users():
    # Query Builder is unnecessary here; include blank roles and existing employee
    # roles explicitly. Per-user checks under lock are authoritative.
    return frappe.db.sql("""SELECT name FROM `tabUser`
        WHERE enabled=1 AND user_type='System User'
        AND name NOT IN ('Administrator', 'Guest')
        AND COALESCE(hro_role, '') IN ('', 'Employee HRO')
        AND NOT EXISTS (SELECT 1 FROM `tabHas Role` r WHERE r.parent=`tabUser`.name
            AND r.parenttype='User' AND r.role IN ('HR HRO', 'Admin HRO'))
        ORDER BY name""", pluck=True)


def store(state):
    frappe.cache.set_value(STATE_KEY, state, expires_in_sec=604800)


@frappe.whitelist(methods=['GET'])
def status():
    require_sync_admin()
    state = frappe.cache.get_value(STATE_KEY) or {'status': 'idle'}
    if state['status'] in ('queued', 'running'):
        from frappe.utils.background_jobs import get_job_status
        job_status = get_job_status(JOB_ID)
        if job_status not in ('queued', 'started', 'deferred', 'scheduled'):
            state = dict(state, status='interrupted')
    return state


@frappe.whitelist(methods=['GET'])
def preview():
    require_sync_admin()
    users = candidate_users()
    linked = set(frappe.get_all('Employee HRO', filters={'user_id': ['is', 'set']}, pluck='user_id'))
    return {'total': len(users), 'already_linked': sum(u in linked for u in users),
            'pending': sum(u not in linked for u in users)}


@frappe.whitelist(methods=['POST'])
def start():
    require_sync_admin()
    from frappe.utils.background_jobs import is_job_enqueued
    with frappe.cache.lock(f'{frappe.local.site}:{JOB_ID}:enqueue', timeout=15):
        if is_job_enqueued(JOB_ID):
            return status()
        users = candidate_users()
        state = {'status': 'queued', 'total': len(users), 'processed': 0,
                 'created': 0, 'linked': 0, 'skipped': 0, 'failed': 0, 'errors': []}
        store(state)
        try:
            frappe.enqueue('sr_hrms.api.bulk_employee_sync.run', queue='long',
                           timeout=14400, job_id=JOB_ID, deduplicate=True,
                           users=users, state=state)
        except Exception:
            store(dict(state, status='interrupted'))
            raise
        return state


def run(users, state):
    require_sync_admin()
    state = dict(state, status='running')
    store(state)
    try:
        for offset in range(0, len(users), 50):
            # A batch commits independently: a failed/interrupted run can be
            # restarted without undoing completed work or duplicating profiles.
            result = sync(users[offset:offset + 50])
            frappe.db.commit()
            for key, count in result['counts'].items():
                state[key] += count
            state['processed'] += len(result['results'])
            for row in result['results']:
                if row['status'] == 'failed' and len(state['errors']) < 50:
                    state['errors'].append(row)
            store(state)
        state['status'] = 'completed'
        store(state)
    except Exception:
        frappe.db.rollback()
        store(dict(state, status='interrupted'))
        raise
