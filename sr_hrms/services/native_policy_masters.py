"""Company policy fields on standard HRMS masters, with upstream validation."""
import frappe
from hrms.hr.doctype.leave_type.leave_type import LeaveType
from hrms.payroll.doctype.salary_component.salary_component import SalaryComponent

from sr_hrms.services.native_master_controllers import ScopedLabel
from sr_hrms.services.leave_type_rules import LeaveTypeRules
from sr_hrms.services.salary_component_rules import SalaryComponentRules


class NativeLeaveType(ScopedLabel, LeaveTypeRules, LeaveType):
    def autoname(self):
        if self.company:
            self.name = frappe.generate_hash(length=10)

    def before_validate(self):
        if self.is_lwp and (self.is_new() or not self.leave_category):
            self.is_leave_without_pay = 1
        LeaveTypeRules.before_validate(self)

    def validate(self):
        LeaveTypeRules.validate(self)
        self.is_lwp = self.is_leave_without_pay
        if self.is_earned_leave:
            policies = frappe.get_all('Leave Policy Detail', filters={'leave_type': self.name}, pluck='parent')
            if policies and frappe.db.exists('Leave Policy', {'name': ['in', policies], 'enable_monthly_accrual': 1}):
                frappe.throw('Monthly credits are managed by this Leave Type\'s Leave Policy. Native earned-leave credits must remain disabled.')
        if self.company:
            # Each approved application supplies its immutable dated calendar.
            self.include_holiday = 0
        LeaveType.validate(self)


class NativeSalaryComponent(ScopedLabel, SalaryComponentRules, SalaryComponent):
    def native_label(self):
        # Native HRMS requires a globally unique title; retain the friendly,
        # company-scoped component_name and all existing link IDs.
        if not self.company:return self.component_name
        if not self.is_new():
            old=frappe.db.get_value('Salary Component',self.name,['component_name','salary_component'],as_dict=True)
            if old and old.component_name==self.component_name:return old.salary_component
        import hashlib
        title=self.component_name+' - '+self.company
        if len(title)<=140:return title
        suffix=hashlib.sha256(title.encode()).hexdigest()[:12]
        return title[:125]+' ['+suffix+']'

    def autoname(self):
        if self.company and self.component_name:
            self.name = frappe.generate_hash(length=10)

    def before_naming(self):
        if self.component_name:
            self.salary_component = self.native_label()
            if not self.name:
                self.name = frappe.generate_hash(length=10)

    def before_validate(self):
        if self.component_type in {'Earning', 'Deduction'}:
            # Older clients used this key for classification; installed India
            # payroll uses component_type for statutory subcategories instead.
            self.type, self.component_type = self.component_type, None
        if not self.component_name:
            self.component_name = self.salary_component
            self.abbr = self.salary_component_abbr
        SalaryComponentRules.before_validate(self)
        self.salary_component = self.native_label()
        self.salary_component_abbr = self.abbr
        SalaryComponent.before_validate(self)

    def validate(self):
        SalaryComponentRules.validate(self)
        existing = frappe.db.get_value('Salary Component', {
            'salary_component': self.salary_component, 'name': ['!=', self.name]
        }, 'name')
        if existing:
            frappe.throw('A Salary Component with this name already exists. Select the existing component or use a different Component Name.')
        SalaryComponent.validate(self)
        # Existing app formulas use this explicit abbreviation; the native
        # canonical abbreviation may get a uniqueness suffix from HRMS.
        self.abbr = self.abbr or self.salary_component_abbr

    def validate_accounts(self):
        if not (self.statistical_component or (self.accounts and all(row.account for row in self.accounts))):
            label = frappe.utils.escape_html(self.component_name or self.salary_component or self.name)
            frappe.msgprint(
                f'Accounting account not set for Salary Component {label}. Configure its company account before posting payroll to accounting.',
                title='Accounting setup incomplete', indicator='orange')
