"""Opt-in dated policy groups. Membership is frozen on activation.

Department selection is a convenience for collecting members, never a query
against today's department when calculating historical leave or payroll.
"""
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, add_days, cint
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.rules import require_company_hr_manager

PRIORITY = {'Department': 1, 'Policy Group': 2, 'Employee Override': 3}


def assigned_policy(company, employee, day):
    rows = frappe.db.sql('''SELECT a.name, a.policy, a.assignment_type
        FROM `tabHR Policy Assignment` a
        JOIN `tabHR Policy Member` m ON m.parent=a.name AND m.parenttype='HR Policy Assignment'
        WHERE a.company=%s AND a.status='Active' AND m.employee=%s
          AND a.from_date<=%s AND (a.to_date IS NULL OR a.to_date>=%s)''',
        (company, employee, day, day), as_dict=True)
    if not rows:
        return None
    rows.sort(key=lambda r: PRIORITY[r.assignment_type], reverse=True)
    if len(rows) > 1 and PRIORITY[rows[0].assignment_type] == PRIORITY[rows[1].assignment_type]:
        frappe.throw('Overlapping policy assignments require HR review.')
    return frappe.get_doc('HR Policy Settings', rows[0].policy)


class HRPolicyAssignment(Document):
    def validate(self):
        require_company_hr_manager(self.company)
        old = self.get_doc_before_save()
        if old and old.status == 'Active' and not self.flags.ending:
            frappe.throw('Active policy assignments are immutable. End this assignment and create a successor.')
        if self.status != 'Draft' and not (self.flags.activating or self.flags.ending):
            frappe.throw('Use Activate Assignment.')
        if self.is_new():
            self.status = 'Draft'
        if self.assignment_type not in PRIORITY:
            frappe.throw('Choose an assignment type.')
        if self.to_date and getdate(self.to_date) < getdate(self.from_date):
            frappe.throw('End date cannot precede the start date.')
        policy = frappe.get_doc('HR Policy Settings', self.policy)
        if policy.company != self.company or not policy.get('assignment_only'):
            frappe.throw('Choose an assignment-only HR policy from this company.')
        names = [r.employee for r in self.members]
        if len(names) != len(set(names)):
            frappe.throw('Each employee may appear only once.')
        if self.assignment_type == 'Employee Override' and len(names) != 1:
            frappe.throw('Employee Override requires exactly one employee.')
        if self.assignment_type == 'Department' and not self.department:
            frappe.throw('Select a department, or use Policy Group for a custom employee list.')
        for name in names:
            if employee_gateway.get_value('Employee HRO', name, 'company') != self.company:
                frappe.throw('Every member must belong to this company.')
        if self.department and frappe.db.get_value('Department', self.department, 'company') != self.company:
            frappe.throw('Department must belong to this company.')

    @frappe.whitelist(methods=['POST'])
    def load_department_members(self):
        require_company_hr_manager(self.company)
        if self.status != 'Draft' or not self.department:
            frappe.throw('Select a department on a Draft assignment.')
        if frappe.db.get_value('Department', self.department, 'company') != self.company:
            frappe.throw('Department must belong to this company.')
        self.set('members', [])
        for name in employee_gateway.get_all('Employee HRO', filters={'company': self.company,
                'department': self.department, 'status': ['in', ['Active', 'On Leave']]}, pluck='name'):
            self.append('members', {'employee': name})
        return self.as_dict()

    @frappe.whitelist(methods=['POST'])
    def activate_assignment(self, initial_setup=0, date_override=0, reason=None):
        self.reload()
        require_company_hr_manager(self.company)
        frappe.get_doc('Company', self.company, for_update=True)
        self.flags.for_update = True
        self.reload()
        if self.status != 'Draft' or not self.members:
            frappe.throw('Only a Draft assignment with members can be activated.')
        start = getdate(self.from_date)
        from sr_hrms.services.initial_policy_setup import activation_override, record_activation_override
        override_reason = activation_override(self.company, date_override, reason)
        if not override_reason and (start.day != 1 or (start < getdate(today()) and not cint(initial_setup))):
            frappe.throw('Assignments must start on the first of this or a future month, never in the past.')
        if override_reason or start < getdate(today()):
            from sr_hrms.services.initial_policy_setup import validate_initial_assignment
            from frappe.utils import get_first_day
            validate_initial_assignment(self.company, [row.employee for row in self.members],
                get_first_day(start) if override_reason else start)
        policy = frappe.get_doc('HR Policy Settings', self.policy)
        if policy.status != 'Active' or getdate(policy.effective_from) > start:
            frappe.throw('Activate the policy first; assignment cannot precede its effective date.')
        for member in self.members:
            if self.assignment_type == 'Department' and employee_gateway.get_value('Employee HRO', member.employee, 'department') != self.department:
                frappe.throw('Department assignment members must currently belong to the selected department.')
            leave_assignment = frappe.get_all('Leave Policy Assignment', filters={'employee': member.employee,
                'company': self.company, 'leave_policy': policy.leave_policy, 'status': 'Active',
                'from_date': ['<=', self.from_date]}, fields=['to_date'])
            if not any(not r.to_date or getdate(r.to_date) >= getdate(self.to_date or self.from_date) for r in leave_assignment):
                frappe.throw('Assign the policy\'s Leave Policy to every member for the intended dates before activation.')
            conflict = frappe.db.sql('''SELECT a.name FROM `tabHR Policy Assignment` a
                JOIN `tabHR Policy Member` m ON m.parent=a.name AND m.parenttype='HR Policy Assignment'
                WHERE a.company=%s AND a.status='Active' AND a.assignment_type=%s
                  AND m.employee=%s AND a.from_date<=%s AND (a.to_date IS NULL OR a.to_date>=%s) LIMIT 1 FOR UPDATE''',
                (self.company, self.assignment_type, member.employee, self.to_date or '9999-12-31', self.from_date))
            if conflict:
                frappe.throw('This employee already has an overlapping assignment of the same priority: ' + conflict[0][0])
        self.flags.activating = True
        self.status = 'Active'
        self.save()
        if override_reason:
            record_activation_override(self, start, override_reason)
        elif start < getdate(today()):
            self.add_comment('Info', 'Explicit initial setup activated from ' + str(start)
                + '; affected employee transaction history and attendance period locks checked.')

    @frappe.whitelist(methods=['POST'])
    def end_assignment(self, end_date):
        self.reload()
        require_company_hr_manager(self.company)
        frappe.get_doc('Company', self.company, for_update=True)
        self.flags.for_update = True
        self.reload()
        end = getdate(end_date)
        if (self.status != 'Active' or end < getdate(today()) or end < getdate(self.from_date)
                or getdate(add_days(end, 1)).day != 1 or (self.to_date and end > getdate(self.to_date))):
            frappe.throw('End an active assignment at a future month end without extending its existing end date.')
        self.flags.ending = True
        self.to_date = end
        self.save()

    def on_trash(self):
        if self.status != 'Draft':
            frappe.throw('Active assignment history cannot be deleted.')


@frappe.whitelist()
def preview(employee, day):
    company = employee_gateway.get_value('Employee HRO', employee, 'company')
    require_company_hr_manager(company)
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(company, getdate(day), employee)
    return {'employee': employee, 'date': str(getdate(day)), 'policy': policy.name if policy else None,
            'scope': 'Assigned policy' if policy and policy.get('assignment_only') else 'Existing company rules'}
