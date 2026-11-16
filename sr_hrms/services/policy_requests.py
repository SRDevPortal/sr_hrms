"""Serialized ED reservations and OT approvals, with frozen policy evidence."""
import json
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, get_first_day, get_last_day, flt
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.rules import (require_company_hr_manager, ensure_period_is_open,
    can_submit_employee_request, validate_attendance_date)
from sr_hrms.services.policy_approvals import routing, valid_user
from sr_hrms.services.policy_math import ed_allowance, number


def employee_user(employee):
    return employee_gateway.get_value('Employee HRO', employee, 'user_id')


def lock_day(employee, company, day):
    from sr_hrms.services.attendance.rules import _period_processing_context
    employee_gateway.get_doc('Employee HRO', employee, for_update=True)
    periods = frappe.db.sql('''SELECT name, status, close_requested FROM `tabAttendance Period` WHERE company=%s
        AND from_date<=%s AND to_date>=%s FOR UPDATE''', (company, day, day))
    for name, status, closing in periods:
        from sr_hrms.services.attendance.period_scope import applies
        if not applies(name, employee):
            continue
        if status == 'Closed' or (status == 'Processing' and closing
                and _period_processing_context.get() != name):
            frappe.throw(f'Attendance period {name} is closed or being closed.')
    ensure_period_is_open(company, day, employee=employee)


class PolicyRequest(Document):
    @frappe.whitelist()
    def allowed_actions(self):
        self.reload()
        self.check_permission('read')
        rules = json.loads(self.rules_snapshot or '{}')
        from sr_hrms.access.policies import get_user_company
        user = frappe.session.user
        from sr_hrms.single_company import effective_roles
        reviewer = ((user == 'Administrator' or (get_user_company(user) == self.company and 'HR Manager HRO' in effective_roles(user))) if rules.get('mode') == 'HR'
                    else user in (self.approver, self.fallback_approver) and valid_user(user, self.company))
        reviewer = reviewer and (rules.get('allow_self') or employee_user(self.employee) != user)
        requester = can_submit_employee_request(self.employee)
        return {'submit': self.status == 'Draft' and requester,
                'review': self.status == 'Pending Approval' and bool(reviewer),
                'cancel': (self.status in ('Draft', 'Pending Approval') and requester)
                          or (self.status == 'Approved' and bool(reviewer))}

    def validate(self):
        old = self.get_doc_before_save()
        if self.is_new():
            self.status = 'Draft'
            self.requested_by = frappe.session.user
            self.policy_version = self.approver = self.fallback_approver = self.reviewed_by = self.rules_snapshot = None
            if self.doctype == 'Overtime Approval':
                self.approval_stage = self.approval_history = None
        elif not self.flags.get('policy_action'):
            if old.status != 'Draft' or self.status != 'Draft':
                frappe.throw('Use the request workflow actions.')
            for key in ('requested_by', 'policy_version', 'approver', 'fallback_approver', 'reviewed_by', 'rules_snapshot', 'approval_stage', 'approval_history'):
                self.set(key, old.get(key))
        if old and old.employee != self.employee:
            frappe.throw('Employee cannot be changed. Create a new request.')
        company = employee_gateway.get_value('Employee HRO', self.employee, 'company')
        if self.company != company:
            frappe.throw('Employee must belong to this company.')
        if not self.flags.get('policy_action') and not can_submit_employee_request(self.employee):
            frappe.throw('You cannot create this employee request.', frappe.PermissionError)
        if not (self.reason or '').strip():
            frappe.throw('Reason is required.')
        validate_attendance_date(self.employee, self.attendance_date)
        try:
            value = number(self.get(self.amount_field))
            if not 0 < value <= 1440:
                raise ValueError()
        except (ValueError, ArithmeticError):
            frappe.throw('Minutes must be a finite positive number no greater than 1440.')

    def reload_locked(self):
        # Lock the stored identity before accepting any browser-supplied fields.
        stored = frappe.get_doc(self.doctype, self.name)
        stored.check_permission('read')
        lock_day(stored.employee, stored.company, stored.attendance_date)
        self.flags.for_update = True
        self.reload()

    def policy(self):
        from sr_hrms.services.hr_policy import policy_for
        policy = policy_for(self.company, self.attendance_date, self.employee)
        if not policy or not policy.get(self.enable_field):
            frappe.throw('This optional feature is not enabled for the employee and date.')
        return policy

    def review_permission(self):
        rules = json.loads(self.rules_snapshot or '{}')
        if not rules.get('allow_self') and employee_user(self.employee) == frappe.session.user:
            frappe.throw('Self approval is disabled.', frappe.PermissionError)
        if rules.get('mode') == 'HR':
            require_company_hr_manager(self.company)
        elif frappe.session.user not in (self.approver, self.fallback_approver) or not valid_user(frappe.session.user, self.company):
            frappe.throw('Only the assigned approver or backup can review this request.', frappe.PermissionError)

    def save_action(self, status, note=None):
        self.flags.policy_action = True
        self.status = status
        self.review_notes = note
        if status in ('Approved', 'Rejected', 'Cancelled'):
            self.reviewed_by = frappe.session.user
        self.save(ignore_permissions=True)
        from sr_hrms.services.people_notifications import hr_users
        recipients = ([self.approver, self.fallback_approver] if self.approver else hr_users()) if status == 'Pending Approval' else [employee_user(self.employee)]
        from sr_hrms.services.request_notifications import notify
        stage = json.loads(self.rules_snapshot or '{}').get('stage_index', 0)
        notify(self, f'{self.doctype}:{self.name}:{status}:{stage}', recipients,
               self.doctype + ': ' + status, f'{self.employee}: {self.attendance_date}. {self.reason}')

    @frappe.whitelist(methods=['POST'])
    def submit_for_approval(self):
        self.reload_locked()
        if self.status != 'Draft' or not can_submit_employee_request(self.employee):
            frappe.throw('Only an authorized requester can submit a Draft request.')
        policy = self.policy()
        route = self.prepare(policy)
        self.policy_version = policy.name
        self.approver, self.fallback_approver = route['primary'], route['fallback']
        self.rules_snapshot = json.dumps(route, default=str, sort_keys=True)
        self.save_action('Pending Approval')

    @frappe.whitelist(methods=['POST'])
    def approve(self, review_notes=None):
        self.reload_locked()
        self.review_permission()
        if self.status != 'Pending Approval':
            frappe.throw('Only Pending Approval requests can be approved.')
        self.check_eligibility(json.loads(self.rules_snapshot))
        self.save_action('Approved', review_notes)
        self.reprocess()

    @frappe.whitelist(methods=['POST'])
    def reject(self, review_notes=None):
        self.reload_locked()
        self.review_permission()
        if self.status != 'Pending Approval' or not (review_notes or '').strip():
            frappe.throw('A pending request and rejection reason are required.')
        self.save_action('Rejected', review_notes)

    @frappe.whitelist(methods=['POST'])
    def cancel_request(self, review_notes=None):
        self.reload_locked()
        if self.status not in ('Draft', 'Pending Approval', 'Approved'):
            frappe.throw('This request cannot be cancelled.')
        if self.status == 'Approved':
            self.review_permission()
        elif not can_submit_employee_request(self.employee):
            frappe.throw('You cannot cancel this request.', frappe.PermissionError)
        if not (review_notes or '').strip():
            frappe.throw('A cancellation reason is required.')
        self.save_action('Cancelled', review_notes)
        self.reprocess()

    def reprocess(self):
        if self.doctype == 'Early Departure Request' and getdate(self.attendance_date) <= getdate(today()):
            from sr_hrms.services.attendance.processor import process_employee_attendance
            process_employee_attendance(self.employee, self.attendance_date)

    def on_trash(self):
        if self.status != 'Draft':
            frappe.throw('Submitted request history cannot be deleted.')


class EarlyDepartureRequest(PolicyRequest):
    amount_field = 'requested_minutes'
    enable_field = 'ed_enabled'

    def prepare(self, policy):
        route = routing(self.employee, self.company, policy.ed_approval_mode, policy.ed_approver,
                        policy.ed_fallback_approver, policy.ed_allow_self_approval)
        route.update(count=policy.ed_monthly_count, monthly_minutes=policy.ed_monthly_minutes,
                     max_minutes=policy.ed_max_minutes, treatment=policy.ed_attendance_treatment)
        self.check_eligibility(route)
        return route

    def check_eligibility(self, rules):
        from sr_hrms.services.short_leave import assert_no_overlap
        assert_no_overlap(self.employee, self.attendance_date, self.attendance_date)
        from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day
        from sr_hrms.services.schedule_exceptions import effective_day
        from sr_hrms.services.holiday_benefits import work_event
        assignment = _effective_assignment('Work Schedule Assignment', self.employee, self.company, self.attendance_date)
        if not assignment:
            frappe.throw('Assign a work schedule first.')
        schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
        row = effective_day(self.employee, self.attendance_date, _schedule_day(schedule, assignment.from_date, getdate(self.attendance_date)))
        if not row or not row.is_working_day or work_event(self.employee, self.company, self.attendance_date) != 'Additional Date':
            frappe.throw('Early departure requires a scheduled working day.')
        if frappe.db.exists('Leave Application', {'employee': self.employee, 'status': ['in', ['Pending Approval', 'Approved']],
                'from_date': ['<=', self.attendance_date], 'to_date': ['>=', self.attendance_date]}):
            frappe.throw('Resolve overlapping leave before requesting early departure.')
        if frappe.db.exists('Attendance Request', {'employee': self.employee, 'status': ['in', ['Pending Approval', 'Approved', 'Applied']],
                'from_date': ['<=', self.attendance_date], 'to_date': ['>=', self.attendance_date]}):
            frappe.throw('Resolve overlapping attendance requests before requesting early departure.')
        if rules.get('treatment') == 'Credit Approved Minutes':
            current = frappe.db.get_value('Attendance', {'employee': self.employee, 'attendance_date': self.attendance_date},
                                          ['source', 'processing_status'], as_dict=True)
            if current and (current.source == 'Manual' or current.processing_status in ('Manual Override', 'Locked')):
                frappe.throw('ED cannot automatically change manually overridden or locked attendance.')
        entries = frappe.db.sql('''SELECT name, attendance_date, requested_minutes FROM `tabEarly Departure Request`
            WHERE employee=%s AND status IN ('Pending Approval','Approved') AND name!=%s
            AND attendance_date BETWEEN %s AND %s FOR UPDATE''', (self.employee, self.name,
            get_first_day(self.attendance_date), get_last_day(self.attendance_date)), as_dict=True)
        if any(getdate(r.attendance_date) == getdate(self.attendance_date) for r in entries):
            frappe.throw('Only one early departure request is allowed per date.')
        if not ed_allowance(self.requested_minutes, len(entries), sum(flt(r.requested_minutes) for r in entries),
                            rules['count'], rules['monthly_minutes'], rules['max_minutes']):
            frappe.throw('Early departure exceeds the per-request or monthly allowance (pending requests reserve allowance).')


class OvertimeApproval(PolicyRequest):
    amount_field = 'approved_minutes'
    enable_field = 'ot_payroll_enabled'

    def prepare(self, policy):
        allow_self=bool(policy.get('ot_allow_self_approval'))
        if policy.ot_approval_mode == 'Recorded Attendance':
            frappe.throw('This policy pays recorded attendance without an OT approval request.')
        if policy.ot_approval_mode == 'Approval Chain':
            stages=[]
            for row in policy.ot_approval_stages:
                route=routing(self.employee,self.company,row.approver_mode,row.named_user if row.approver_mode=='Named User' else None,
                              row.fallback_user,allow_self)
                stages.append(dict(route,label=row.stage_label))
            if not stages:
                frappe.throw('Configure OT approval stages first.')
        else:
            stages=[dict(mode='HR',primary=None,fallback=None,allow_self=allow_self,label='HR Approval')]
        rules=dict(stages[0],stages=stages,stage_index=0)
        self.approval_stage=stages[0]['label']
        self.approval_history='[]'
        self.check_eligibility(rules)
        return rules

    def record_decision(self, action, note):
        from frappe.utils import now_datetime
        history=json.loads(self.approval_history or '[]')
        rules=json.loads(self.rules_snapshot or '{}')
        history.append(dict(action=action,stage=self.approval_stage or 'HR Approval',
            stage_index=rules.get('stage_index',0),user=frappe.session.user,
            timestamp=str(now_datetime()),minutes=self.approved_minutes,note=note))
        self.approval_history=json.dumps(history,default=str,sort_keys=True)

    @frappe.whitelist(methods=['POST'])
    def reject(self, review_notes=None, expected_stage=None):
        self.reload_locked()
        self.review_permission()
        rules=json.loads(self.rules_snapshot or '{}')
        if len(rules.get('stages') or [])>1 and str(expected_stage)!=str(rules.get('stage_index',0)):
            frappe.throw('Approval stage changed. Reload before reviewing this stage.')
        if self.status!='Pending Approval' or not (review_notes or '').strip():
            frappe.throw('A pending request and rejection reason are required.')
        self.save_action('Rejected',review_notes)

    def save_action(self, status, note=None):
        if status in ('Rejected','Cancelled'):
            self.record_decision(status,note)
        return super().save_action(status,note)

    @frappe.whitelist(methods=['POST'])
    def approve(self, review_notes=None, expected_stage=None):
        self.reload_locked()
        self.review_permission()
        if self.status != 'Pending Approval':
            frappe.throw('Only Pending Approval requests can be approved.')
        rules=json.loads(self.rules_snapshot or '{}')
        stages=rules.get('stages') or []
        index=rules.get('stage_index',0)
        # A retry/double click must not approve a following stage by the same user.
        if len(stages)>1 and (expected_stage is None or str(expected_stage)!=str(index)):
            frappe.throw('Approval stage changed. Reload before reviewing this stage.')
        self.check_eligibility(rules)
        self.record_decision('Approved',review_notes)
        if index+1 < len(stages):
            rules.update(stages[index+1])
            rules['stage_index']=index+1
            self.rules_snapshot=json.dumps(rules,default=str,sort_keys=True)
            self.approver,self.fallback_approver=rules['primary'],rules['fallback']
            self.approval_stage=rules['label']
            self.save_action('Pending Approval',review_notes)
        else:
            self.save_action('Approved',review_notes)

    def check_eligibility(self, rules):
        rows = frappe.db.sql('''SELECT overtime_minutes, working_hours, processing_status FROM `tabAttendance`
            WHERE employee=%s AND company=%s AND attendance_date=%s FOR UPDATE''',
            (self.employee, self.company, self.attendance_date), as_dict=True)
        row = rows[0] if rows else None
        if row:
            from sr_hrms.services.policy_overtime import checked_minutes
            checked_minutes(row)
        if not row or row.processing_status not in ('Processed', 'Manual Override', 'Locked') or flt(row.overtime_minutes) < flt(self.approved_minutes):
            frappe.throw('Approve only overtime recorded on processed attendance.')
        if frappe.db.sql('''SELECT name FROM `tabOvertime Approval` WHERE employee=%s AND attendance_date=%s
                AND status IN ('Pending Approval','Approved') AND name!=%s FOR UPDATE''',
                (self.employee, self.attendance_date, self.name)):
            frappe.throw('An overtime request already exists for this employee and date.')


def request_permission(doc, user=None, ptype=None, **kwargs):
    user = user or frappe.session.user
    from sr_hrms.access.policies import get_user_company
    if user == 'Administrator' or get_user_company(user) == doc.company:
        return True
    own = employee_user(doc.employee) == user
    if ptype == 'read':
        return own or (user in (doc.approver, doc.fallback_approver) and valid_user(user, doc.company))
    return own and ptype in ('create', 'write') and doc.status in (None, '', 'Draft')


def request_query(user=None, doctype=None):
    user = user or frappe.session.user
    from sr_hrms.access.policies import get_user_company
    if doctype not in ('Attendance Permission Request', 'Early Departure Request', 'Overtime Approval', 'Short Leave Request'):
        return '1=0'
    table = f'`tab{doctype}`'
    if user == 'Administrator':
        return ''
    company = get_user_company(user)
    if company:
        return table + '.company=' + frappe.db.escape(company)
    employee = employee_gateway.get_value('Employee HRO', {'user_id': user}, 'name')
    # List visibility matches read access; mutations still enforce the frozen route.
    from sr_hrms.access.policies import get_payroll_user_company
    employee_company = get_payroll_user_company(user) or (employee_gateway.get_value('Employee HRO', employee, 'company') if employee else '')
    return ('({t}.employee={employee} OR ({t}.company={company} AND '
            '({t}.approver={user} OR {t}.fallback_approver={user})))').format(
        t=table, employee=frappe.db.escape(employee or ''), company=frappe.db.escape(employee_company or ''),
        user=frappe.db.escape(user))


def apply_ed(employee, company, day, shift_end, last_out, working_seconds):
    rows = frappe.get_all('Early Departure Request', filters={'employee': employee, 'company': company,
        'attendance_date': day, 'status': 'Approved'}, fields=['requested_minutes', 'rules_snapshot'])
    if not rows or not last_out:
        return 0
    if len(rows) != 1:
        frappe.throw('Multiple approved ED requests require HR review.')
    row = rows[0]
    if json.loads(row.rules_snapshot).get('treatment') != 'Credit Approved Minutes':
        return 0
    missing = max(0, (shift_end - last_out).total_seconds())
    # Credit only the actual approved early departure, never missing punches or lateness.
    return min(missing, flt(row.requested_minutes) * 60) if working_seconds > 0 else 0
