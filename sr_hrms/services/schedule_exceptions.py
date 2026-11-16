"""Audited future roster changes shared by attendance, leave and payroll."""
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, get_first_day, get_last_day, add_days
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.rules import require_company_hr_manager


def effective_day(employee, day, base):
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
        require_company_hr_manager(self.company)
        old = self.get_doc_before_save()
        if old and old.status == 'Active' and not self.flags.get('deactivating'):
            frappe.throw('Active roster exceptions cannot be edited. Withdraw a future exception and create another.')
        if self.is_new():
            self.status = 'Draft'
        elif self.status != 'Draft' and not self.flags.get('activating'):
            frappe.throw('Use Activate Exception.')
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

    @frappe.whitelist(methods=['POST'])
    def activate_exception(self):
        self.reload()
        require_company_hr_manager(self.company)
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        self.check_future()
        self.flags.for_update = True
        self.reload()
        if self.status != 'Draft' or frappe.db.sql('''SELECT name FROM `tabWork Schedule Exception`
                WHERE employee=%s AND attendance_date=%s AND status='Active' FOR UPDATE''',
                (self.employee, self.attendance_date)):
            frappe.throw('Only one active roster exception is allowed per employee/date.')
        self.flags.activating = True
        self.status = 'Active'
        self.save()
        from sr_hrms.services.rotational_off import month_balance
        balance = month_balance(self.employee, self.company, self.attendance_date)
        if balance and balance['overdrawn']:
            frappe.throw('Roster off exceeds the monthly quota after reserved/approved weekly-off requests.')

    @frappe.whitelist(methods=['POST'])
    def withdraw_exception(self):
        self.reload()
        require_company_hr_manager(self.company)
        self.check_future()
        self.flags.for_update = True
        self.reload()
        if self.status != 'Active':
            frappe.throw('Only an Active exception can be withdrawn.')
        self.flags.deactivating = True
        self.status = 'Draft'
        self.save()

    def on_trash(self):
        if self.status == 'Active':
            frappe.throw('Withdraw the future exception before deleting it.')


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
