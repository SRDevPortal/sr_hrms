"""Audited future roster changes shared by attendance, leave and payroll."""
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, get_first_day, get_last_day, add_days
from sr_hrms.services import employee_gateway, request_approval as routing
from sr_hrms.services.attendance.rules import require_company_hr_manager


def effective_day(employee, day, base):
    from sr_hrms.services.payroll_preview_reads import current
    preview = current()
    if preview is not None and employee in preview.employees and preview.start <= getdate(day) <= preview.end:
        rows = preview.exceptions.get((employee, getdate(day)), [])
    else:
        rows = frappe.get_all('Work Schedule Exception', filters={'employee': employee,
            'attendance_date': day, 'status': 'Active'}, fields=['day_type', 'shift_type', 'expected_working_hours'], limit_page_length=2)
    if len(rows) > 1:
        frappe.throw('Multiple active roster exceptions require HR review.')
    if not rows:
        return base
    row = rows[0]
    return frappe._dict(is_working_day=row.day_type == 'Working Day', shift_type=row.shift_type,
        expected_working_hours=row.expected_working_hours if row.day_type == 'Working Day' else 0,
        policy_exception=True)


class WorkScheduleException(Document):
    def validate(self):
        routing.guard(self)
        old = self.get_doc_before_save()
        if not routing.active(self):
            from sr_hrms.services.attendance.rules import can_submit_employee_request
            if routing.mode(self.company, self.doctype) != 'TL then HR':
                require_company_hr_manager(self.company)
            elif not can_submit_employee_request(self.employee):
                frappe.throw('You cannot request a roster change for this employee.', frappe.PermissionError)
        if self.is_new():
            self.status = 'Draft'
        elif old:
            if old.status in ('Active', 'Rejected') and not routing.active(self):
                frappe.throw('Active or rejected roster exceptions cannot be edited.')
            if self.status != old.status and not routing.active(self):
                frappe.throw('Use the roster approval actions.')
            if old.status != 'Draft':
                for key in ('employee','company','attendance_date','day_type','shift_type','expected_working_hours','reason'):
                    if str(old.get(key)) != str(self.get(key)):
                        frappe.throw('Submitted roster details cannot be changed.')
            if self.employee != old.employee or self.company != old.company:
                frappe.throw('Employee and company cannot be changed.')
        if employee_gateway.get_value('Employee HRO', self.employee, 'company') != self.company:
            frappe.throw('Employee must belong to this company.')
        if self.day_type == 'Working Day':
            if not self.shift_type or not 0 < (self.expected_working_hours or 0) <= 24:
                frappe.throw('Working exceptions require a shift and positive expected hours (at most 24).')
            if frappe.db.get_value('Shift Type', self.shift_type, 'company') != self.company:
                frappe.throw('Shift must belong to this company.')
        elif self.day_type != 'Weekly Off':
            frappe.throw('Choose Working Day or Weekly Off.')

    def check_future(self):
        from sr_hrms.services.policy_requests import lock_day
        lock_day(self.employee, self.company, self.attendance_date)
        from sr_hrms.services.short_leave import assert_no_overlap
        assert_no_overlap(self.employee, self.attendance_date, self.attendance_date)
        if getdate(self.attendance_date) <= getdate(today()):
            frappe.throw('Roster changes must be dated after today to preserve historical calculations.')
        for dt in ('Leave Application', 'Attendance Request'):
            if frappe.db.exists(dt, {'employee': self.employee, 'status': ['in', ['Pending Approval', 'Approved', 'Applied']],
                    'from_date': ['<=', self.attendance_date], 'to_date': ['>=', self.attendance_date]}):
                frappe.throw('Resolve overlapping leave/work requests before changing the roster.')
        if frappe.db.exists('Early Departure Request', {'employee': self.employee, 'attendance_date': self.attendance_date,
                'status': ['in', ['Pending Approval', 'Approved']]}):
            frappe.throw('Resolve the early departure request before changing the roster.')

    def _lock(self):
        self.check_permission('read')
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        frappe.get_doc(self.doctype, self.name, for_update=True)
        self.reload()

    @frappe.whitelist(methods=['POST'])
    def activate_exception(self):
        self._lock()
        if self.status != 'Draft': frappe.throw('Only a Draft exception can be submitted.')
        self.check_future()
        if routing.mode(self.company, self.doctype) == 'TL then HR':
            routing.submit(self)
            self.status = 'Pending Approval'
            with routing.action(self): self.save(ignore_permissions=True)
            return
        require_company_hr_manager(self.company)
        self._activate()

    def _activate(self):
        self.check_future()
        if frappe.db.sql("SELECT name FROM `tabWork Schedule Exception` WHERE employee=%s AND attendance_date=%s AND status='Active' FOR UPDATE", (self.employee,self.attendance_date)):
            frappe.throw('Only one active roster exception is allowed per employee/date.')
        frappe.db.savepoint('roster_activation')
        try:
            self.status = 'Active'
            with routing.action(self): self.save(ignore_permissions=True)
            from sr_hrms.services.rotational_off import month_balance
            balance = month_balance(self.employee,self.company,self.attendance_date)
            if balance and balance['overdrawn']:
                frappe.throw('Roster off exceeds the monthly quota after reserved/approved weekly-off requests.')
        except Exception:
            frappe.db.rollback(save_point='roster_activation')
            self.reload()
            raise

    @frappe.whitelist(methods=['POST'])
    def approve(self, review_notes=None, expected_stage=None):
        self._lock()
        if self.status != 'Pending Approval': frappe.throw('Only pending exceptions can be reviewed.')
        self.check_future()
        final = routing.review(self, expected_stage, review_notes)
        if final: self._activate()
        else:
            with routing.action(self): self.save(ignore_permissions=True)

    @frappe.whitelist(methods=['POST'])
    def reject(self, review_notes=None, expected_stage=None):
        self._lock()
        if self.status != 'Pending Approval': frappe.throw('Only pending exceptions can be rejected.')
        if not (review_notes or '').strip(): frappe.throw('Enter rejection evidence.')
        routing.review(self,expected_stage,review_notes,reject=True)
        self.status = 'Rejected'
        with routing.action(self): self.save(ignore_permissions=True)

    @frappe.whitelist(methods=['POST'])
    def withdraw_exception(self):
        self._lock()
        require_company_hr_manager(self.company)
        self.check_future()
        if self.status not in ('Active','Pending Approval'):
            frappe.throw('Only active or pending exceptions can be withdrawn.')
        routing.history(self,'Withdrawn')
        self.status = 'Draft'
        self.custom_sr_approval_stage = None
        with routing.action(self): self.save(ignore_permissions=True)

    def on_trash(self):
        if self.status != 'Draft':
            frappe.throw('Only unused draft roster requests may be deleted; retain approval history.')
        if routing.staged(self) and self.get('custom_sr_approval_history'):
            frappe.throw('Retain the roster approval history.')


def validate_monthly_quota(employee, company, start, end):
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day
    start, end = getdate(start), getdate(end)
    policy = policy_for(company, start, employee)
    from sr_hrms.services.rotational_off import month_balance
    balance = month_balance(employee, company, start)
    if balance:
        if balance['overdrawn']:frappe.throw('Rotational weekly-off quota is overdrawn. Review roster and requests.')
        return  # Unused off is allowed and never earns an automatic extra payment.
    if not policy or not policy.get('off_quota_enabled'):
        return
    if start != get_first_day(start) or end != get_last_day(start):
        return  # Quotas apply to full employment months only.
    count, day = 0, start
    while day <= end:
        assignment = _effective_assignment('Work Schedule Assignment', employee, company, day)
        if not assignment:
            frappe.throw('A schedule must cover every day before validating the weekly-off quota.')
        schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
        row = effective_day(employee, day, _schedule_day(schedule, assignment.from_date, day))
        if not row:
            frappe.throw('Work schedule is incomplete.')
        count += int(not row.is_working_day)
        day = getdate(add_days(day, 1))
    if count != policy.off_quota_count:
        frappe.throw(f'Monthly weekly-off quota is {policy.off_quota_count}; roster contains {count}. Review assignments and roster exceptions.')
