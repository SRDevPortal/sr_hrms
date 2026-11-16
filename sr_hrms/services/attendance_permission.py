"""Optional paid attendance permissions, independent of leave balances and OT."""
import json
from contextvars import ContextVar
import frappe
from frappe.utils import flt, getdate, get_first_day, get_last_day, today, now_datetime
from sr_hrms.services.policy_requests import PolicyRequest, lock_day
from sr_hrms.services.policy_approvals import routing, valid_user

DT = 'Attendance Permission Request'
FIELDS = ('ap_enabled ap_types ap_count ap_minutes ap_maximum ap_quota ap_mode '
          'ap_approver ap_fallback ap_self_approval ap_grace ap_overflow').split()
generating = ContextVar('generating_attendance_permission', default=False)


def validate_policy(doc):
    if not doc.get('ap_enabled'):
        return
    from sr_hrms.services.policy_options import bounded
    for field, high, integer in [('ap_count', 62, True), ('ap_minutes', 44640, False), ('ap_maximum', 1439, False)]:
        bounded(doc, field, 1, high, integer)
    if doc.ap_maximum > doc.ap_minutes:
        frappe.throw('Permission per-request minutes cannot exceed the monthly budget.')
    for field, allowed in [('ap_types', ('Both', 'Late Arrival', 'Early Departure')),
                           ('ap_quota', ('Shared', 'Separate')),
                           ('ap_mode', ('Automatic', 'HR', 'Reporting Manager', 'Named User')),
                           ('ap_grace', ('Whole gap', 'Excess beyond grace')),
                           ('ap_overflow', ('Normal attendance', 'Short Leave', 'HR review'))]:
        if doc.get(field) not in allowed:
            frappe.throw('Choose a valid ' + field.replace('ap_', 'permission ') + '.')
    if doc.get('ed_enabled'):
        frappe.throw('Use either Attendance Permission or legacy Early Departure in this policy, not both.')
    if doc.ap_overflow == 'Short Leave' and not doc.get('short_leave_enabled'):
        frappe.throw('Enable Short Leave before selecting it as permission overflow treatment.')
    if doc.ap_overflow == 'Short Leave':
        from sr_hrms.services.attendance.automation_policy import enabled
        if not enabled(doc) or not doc.get('auto_short_leave'):
            frappe.throw('Short Leave overflow requires automatic attendance with automatic Short Leave enabled.')
    if doc.ap_mode == 'Named User' and not doc.ap_approver:
        frappe.throw('Select a named permission approver.')
    for field in ('ap_approver', 'ap_fallback'):
        if doc.get(field) and not valid_user(doc.get(field), doc.company):
            frappe.throw('Permission approvers must be enabled users belonging to this company.')


def entries(employee, company, day, kind, rules, exclude=None, lock=True):
    # Current read after the employee lock avoids stale repeatable-read snapshots.
    clause = ' AND permission_type=%(kind)s' if rules.get('quota') == 'Separate' else ''
    if exclude: clause += ' AND name!=%(exclude)s'
    return frappe.db.sql('''SELECT name, attendance_date, permission_type, requested_minutes
        FROM `tabAttendance Permission Request` WHERE employee=%(employee)s AND company=%(company)s
        AND attendance_date BETWEEN %(start)s AND %(end)s
        AND status IN ('Pending Approval','Approved')''' + clause + (' FOR UPDATE' if lock else ''),
        dict(employee=employee,company=company,start=get_first_day(day),end=get_last_day(day),
             kind=kind,exclude=exclude),as_dict=True)


def quota(employee, company, day, kind, rules, exclude=None, lock=True):
    rows = entries(employee, company, day, kind, rules, exclude, lock=lock)
    return dict(remaining_count=max(0, int(rules['count']) - len(rows)),
        remaining_minutes=max(0, flt(rules['minutes']) - sum(flt(r.requested_minutes) for r in rows)))


def policy_rules(policy):
    return dict(count=policy.ap_count, minutes=policy.ap_minutes, maximum=policy.ap_maximum,
                quota=policy.ap_quota, types=policy.ap_types, grace=policy.ap_grace)


@frappe.whitelist()
def allowance_summary(employee, company, attendance_date, permission_type, request_name=None):
    """Read-only summary for current selections, without syncing a form document."""
    from sr_hrms.services import employee_gateway
    from sr_hrms.services.attendance.rules import can_submit_employee_request
    from sr_hrms.services.hr_policy import policy_for
    if not all((employee, company, attendance_date, permission_type)):
        frappe.throw('Choose company, employee, attendance date and permission type.')
    if permission_type not in ('Late Arrival', 'Early Departure'):
        frappe.throw('Choose a valid permission type.')
    day = getdate(attendance_date)
    doc = frappe.get_doc(DT, request_name) if request_name else None
    if doc: doc.check_permission('read')
    matches = bool(doc and doc.employee == employee and doc.company == company
                   and getdate(doc.attendance_date) == day and doc.permission_type == permission_type)
    if not can_submit_employee_request(employee) and not matches:
        frappe.throw('You cannot view this employee allowance.', frappe.PermissionError)
    rules = json.loads(doc.rules_snapshot) if matches and doc.status != 'Draft' and doc.rules_snapshot else None
    if not rules and employee_gateway.get_value('Employee HRO', employee, 'company') != company:
        frappe.throw('Employee must belong to the selected company.', frappe.PermissionError)
    policy = policy_for(company, day, employee) if not rules else None
    if not rules and (not policy or not policy.get('ap_enabled')):
        return dict(enabled=False, remaining_count=0, remaining_minutes=0)
    return dict(enabled=True, **quota(employee, company, day, permission_type,
                                    rules or policy_rules(policy), lock=False))


@frappe.whitelist()
def request_actions(request_name):
    """Return buttons without returning a saved document over a user's draft edits."""
    doc = frappe.get_doc(DT, request_name)
    doc.check_permission('read')
    return doc.allowed_actions()


def assert_no_permission(employee, start, end):
    if frappe.db.exists(DT, dict(employee=employee, attendance_date=['between', [start, end]],
                                status=['in', ['Pending Approval', 'Approved']])):
        frappe.throw('Resolve overlapping Attendance Permission requests first.')


class AttendancePermissionRequest(PolicyRequest):
    amount_field = 'requested_minutes'
    enable_field = 'ap_enabled'

    def check_if_latest(self):
        # Frappe's form RPC locks the request before calling the workflow method.
        # Take the employee lock first so concurrent requests cannot deadlock
        # against the monthly quota's current-read request locks.
        if not self.is_new():
            employee = frappe.db.get_value(DT, self.name, 'employee')
            if employee:
                from sr_hrms.services import employee_gateway
                employee_gateway.get_doc('Employee HRO', employee, for_update=True)
        return super().check_if_latest()

    def validate(self):
        super().validate()
        if self.permission_type not in ('Late Arrival', 'Early Departure'):
            frappe.throw('Select Late Arrival or Early Departure.')
        if self.is_new(): self.automatic = int(generating.get())
        elif not generating.get():
            self.automatic = self.get_doc_before_save().automatic

    def reload_locked(self):
        super().reload_locked()
        from sr_hrms.services.attendance.automation import financial_lock
        financial_lock(self.employee, self.attendance_date)

    def prepare(self, policy):
        if policy.ap_mode == 'Automatic' and not generating.get():
            from sr_hrms.services.attendance.rules import require_company_hr_manager
            require_company_hr_manager(self.company)
        route = routing(self.employee, self.company,
            'HR' if policy.ap_mode == 'Automatic' else policy.ap_mode,
            policy.ap_approver, policy.ap_fallback, policy.ap_self_approval)
        route.update(policy_rules(policy))
        self.check_eligibility(route)
        return route

    def check_eligibility(self, rules):
        if rules['types'] not in ('Both', self.permission_type):
            frappe.throw('This permission type is not enabled.')
        from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day
        from sr_hrms.services.schedule_exceptions import effective_day
        from sr_hrms.services.holiday_benefits import work_event
        assignment = _effective_assignment('Work Schedule Assignment', self.employee, self.company, self.attendance_date)
        if not assignment: frappe.throw('Assign a work schedule first.')
        schedule = frappe.get_doc('Work Schedule', assignment.work_schedule)
        row = effective_day(self.employee, self.attendance_date,
            _schedule_day(schedule, assignment.from_date, getdate(self.attendance_date)))
        if not row or not row.is_working_day or work_event(self.employee, self.company, self.attendance_date) != 'Additional Date':
            frappe.throw('Attendance permission requires a scheduled working day.')
        for dt in ('Short Leave Request', 'Early Departure Request'):
            if frappe.db.exists(dt, dict(employee=self.employee, attendance_date=self.attendance_date,
                                        status=['in', ['Pending Approval', 'Approved']])):
                frappe.throw('Resolve overlapping Short Leave / Early Departure before requesting permission.')
        for dt in ('Leave Application', 'Attendance Request'):
            if frappe.db.exists(dt, dict(employee=self.employee, from_date=['<=', self.attendance_date],
                    to_date=['>=', self.attendance_date], status=['in', ['Pending Approval', 'Approved', 'Applied']])):
                frappe.throw('Resolve overlapping leave/attendance requests first.')
        if frappe.db.exists(DT, dict(employee=self.employee, attendance_date=self.attendance_date,
                permission_type=self.permission_type, name=['!=', self.name], status=['in', ['Pending Approval', 'Approved']])):
            frappe.throw('Only one active permission of each type is allowed per date.')
        current = frappe.db.get_value('Attendance', dict(employee=self.employee, attendance_date=self.attendance_date),
                                      ['source', 'processing_status'], as_dict=True)
        if current and (current.processing_status in ('Manual Override', 'Locked')):
            frappe.throw('Return manually overridden attendance to automatic processing before requesting permission.')
        remaining = quota(self.employee, self.company, self.attendance_date, self.permission_type, rules, self.name)
        if any(getdate(row.attendance_date) == getdate(self.attendance_date) and row.permission_type == self.permission_type
               for row in entries(self.employee, self.company, self.attendance_date, self.permission_type, rules, self.name)):
            frappe.throw('Only one active permission of each type is allowed per date.')
        if (flt(self.requested_minutes) > flt(rules['maximum']) or remaining['remaining_count'] < 1
                or flt(self.requested_minutes) > remaining['remaining_minutes']):
            frappe.throw('Attendance permission exceeds the per-request or monthly allowance; pending requests reserve quota.')

    def reprocess(self):
        if generating.get(): return
        if getdate(self.attendance_date) <= getdate(today()):
            from sr_hrms.services.attendance.processor import process_employee_attendance
            process_employee_attendance(self.employee, self.attendance_date)

    @frappe.whitelist(methods=['POST'])
    def reject(self, review_notes=None):
        super().reject(review_notes)
        self.reprocess()

    @frappe.whitelist()
    def allowance_summary(self):
        return allowance_summary(self.employee, self.company, self.attendance_date,
                                 self.permission_type, None if self.is_new() else self.name)

    @frappe.whitelist()
    def allowed_actions(self):
        actions = super().allowed_actions()
        from sr_hrms.services.hr_policy import policy_for
        policy = policy_for(self.company, self.attendance_date, self.employee)
        if not policy or not policy.get('ap_enabled'):
            actions['submit'] = False
        elif policy.ap_mode == 'Automatic':
            from sr_hrms.services.attendance.rules import require_company_hr_manager
            try:
                require_company_hr_manager(self.company)
            except frappe.PermissionError:
                actions['submit'] = False
        return actions


def charge(gap, grace, treatment):
    if gap <= grace: return 0
    return gap - grace if treatment == 'Excess beyond grace' else gap


def credits(employee, company, day, version, policy, start, end, first, last, seconds, off_day=False, ready_at=None):
    """Reserve under the employee lock; previews never create or change requests."""
    result = dict(late=0, early=0, review='', handled=False)
    if not version or not version.get('ap_enabled') or off_day or not first or not last or seconds <= 0:
        return result
    if now_datetime() <= (ready_at or end):
        return result
    # Reviewed legacy absence decisions retain their own ledger and approval.
    # A later quota release must not auto-create another benefit on that date.
    if any(frappe.db.exists(dt, dict(employee=employee, attendance_date=day,
            status=['in', ['Pending Approval', 'Approved']]))
            for dt in ('Short Leave Request', 'Early Departure Request')):
        return result
    from sr_hrms.services.attendance.time_marking import previewing
    preview = previewing.get()
    preview_usage = {}
    if not preview: lock_day(employee, company, day)
    for kind, key, gap, grace in [
        ('Late Arrival', 'late', max(0, (first-start).total_seconds()), flt(policy.late_entry_grace_minutes)*60),
        ('Early Departure', 'early', max(0, (end-last).total_seconds()), flt(policy.early_exit_grace_minutes)*60)]:
        if version.ap_types not in ('Both', kind): continue
        grace = grace if policy.get('grace_counts_as_work') else 0
        amount = charge(gap, grace, version.ap_grace) / 60
        rows = frappe.get_all(DT, filters=dict(employee=employee, company=company, attendance_date=day,
            permission_type=kind, status=['in', ['Pending Approval', 'Approved']]), fields=['name'])
        request = frappe.get_doc(DT, rows[0].name) if rows else None
        if request and request.automatic and abs(flt(request.requested_minutes)-amount) > .000001:
            result['review'] = 'Punch evidence changed. Cancel the existing attendance permission and review the corrected punches.'
            continue
        if amount <= 0: continue
        if not request and version.ap_mode == 'Automatic' and now_datetime() > end:
            rules = policy_rules(version)
            remaining = quota(employee, company, day, kind, rules)
            bucket = kind if rules['quota'] == 'Separate' else 'Shared'
            used_count, used_minutes = preview_usage.get(bucket, (0, 0))
            remaining['remaining_count'] -= used_count
            remaining['remaining_minutes'] -= used_minutes
            if (amount <= flt(rules['maximum']) and remaining['remaining_count'] and amount <= remaining['remaining_minutes']):
                if frappe.db.exists(DT, dict(employee=employee, attendance_date=day, permission_type=kind,
                                            status=['in', ['Rejected', 'Cancelled']])):
                    result['review'] = 'A permission was cancelled/rejected on this date. HR must review before applying another benefit.'
                    continue
                if preview:
                    # Quote the same payable result as save, without reserving it.
                    preview_usage[bucket] = (used_count+1, used_minutes+amount)
                    baseline = min(gap, grace) if rules['grace'] == 'Excess beyond grace' else 0
                    result[key] = min(gap, amount*60+baseline)
                    result['handled'] = True
                    continue
                from sr_hrms.services.attendance.automation import financial_lock
                financial_lock(employee, day)
                token = generating.set(True)
                try:
                    request = frappe.get_doc(dict(doctype=DT, employee=employee, company=company,
                        attendance_date=day, permission_type=kind, requested_minutes=amount,
                        reason='Automatically calculated from completed punches.')).insert(ignore_permissions=True)
                    # The processor is authorized to reserve this employee; no employee impersonation.
                    rules.update(routing(employee, company, 'HR', None, None, 0))
                    request.check_eligibility(rules)
                    request.policy_version = version.name
                    request.rules_snapshot = json.dumps(rules, sort_keys=True)
                    request.save_action('Approved', 'Automatically approved by the effective permission policy.')
                finally: generating.reset(token)
        if request and request.status == 'Pending Approval':
            result['review'] = 'Attendance Permission awaits approval.'
        elif request and request.status == 'Approved':
            rules = json.loads(request.rules_snapshot)
            baseline = min(gap, grace) if rules['grace'] == 'Excess beyond grace' else 0
            result[key] = min(gap, flt(request.requested_minutes)*60+baseline)
            result['handled'] = True
        elif version.ap_overflow == 'HR review':
            result['review'] = 'Attendance shortage needs HR review: no approved permission or allowance exceeded.'
    return result
