app_name = "sr_hrms"
app_title = "sr_hrms"
app_publisher = "Buopso"
app_description = "sr_hrms employee, attendance, leave, and payroll management"
app_email = "support@example.com"
app_license = "MIT"
required_apps = ["erpnext", "hrms"]

# Optional Raven integration: a missing avatar must not abort employee sync.
override_doctype_class = {
    "Email Queue": "sr_hrms.services.fast_email.ImmediateEmailQueue",
    "Leave Policy": "sr_hrms.services.native_leave_policy.NativeLeavePolicy",
    "Shift Assignment": "sr_hrms.services.native_shift_assignment.NativeShiftAssignment",
    "Leave Type": "sr_hrms.services.native_policy_masters.NativeLeaveType",
    "Salary Component": "sr_hrms.services.native_policy_masters.NativeSalaryComponent",
    "Employee Checkin": "sr_hrms.services.native_checkin.NativeCheckin",
    "Holiday List": "sr_hrms.services.native_calendar.NativeHolidayList",
    "Leave Period": "sr_hrms.services.native_calendar.NativeLeavePeriod",
    "Branch": "sr_hrms.services.native_master_controllers.NativeBranch",
    "Designation": "sr_hrms.services.native_master_controllers.NativeDesignation",
    "Employment Type": "sr_hrms.services.native_master_controllers.NativeEmploymentType",
    "Company": "sr_hrms.services.native_company.NativeCompany",
    "Raven User": "sr_hrms.services.raven_user.HRORavenUser",
    "Employee": "sr_hrms.services.native_employee_controller.NativeEmployee",
}

from hashlib import sha256
from pathlib import Path
from sr_hrms.asset_version import asset_url

_hrms_css_version = sha256((Path(__file__).parent / "public/css/hrms.css").read_bytes()).hexdigest()[:12]
_workspace_css_version = sha256((Path(__file__).parent / "public/css/workspace.css").read_bytes()).hexdigest()[:12]
app_include_css = [f"/assets/sr_hrms/css/hrms.css?v={_hrms_css_version}",
                   f"/assets/sr_hrms/css/workspace.css?v={_workspace_css_version}",
                   asset_url("css/payroll_profile.css"), asset_url("css/employee_record.css")]
_route_compat_version = sha256((Path(__file__).parent / "public/js/attendance_route_compat.js").read_bytes()).hexdigest()[:12]
app_include_js = ["sr_hrms.bundle.js", asset_url("js/single_company.js"),
                  f"/assets/sr_hrms/js/attendance_route_compat.js?v={_route_compat_version}"]
doctype_list_js = {"User": "public/js/user_list.js", "Employee": "public/js/native_employee_list.js",
    "Holiday List": "public/js/native_holiday_list.js",
    "Attendance": "public/js/native_attendance_list.js",
    "Leave Allocation": "public/js/native_leave_allocation_list.js",
    "Leave Application": "public/js/native_leave_application_list.js",
    "Salary Structure Assignment": "public/js/native_salary_structure_assignment_list.js"}
doctype_js = {"Employee": "public/js/native_employee_form.js"}
app_include_js.append(asset_url('js/employee_file.js'))
app_include_js.append(asset_url('js/employee_quick_assign.js'))
app_include_js.append(asset_url('js/profile_documents.js'))
doctype_js["User"] = "public/js/native_user_form.js"
after_request = ["sr_hrms.services.clearance_links.preserve_login_destination"]
doctype_js["Leave Type"] = "public/js/native_leave_type_form.js"
doctype_js["Leave Policy"] = "public/js/native_leave_policy_form.js"
doctype_js["Leave Policy Assignment"] = "public/js/native_leave_policy_assignment_form.js"
doctype_js["Leave Allocation"] = "public/js/native_leave_allocation_form.js"
doctype_js["Shift Assignment"] = "public/js/native_shift_assignment_form.js"
doctype_js["Salary Component"] = "public/js/native_salary_component_form.js"
doctype_js["Employee Checkin"] = "public/js/native_checkin_form.js"
doctype_js["Leave Period"] = "public/js/native_leave_period_form.js"

doctype_js["Department"] = "public/js/native_department_form.js"
doctype_js['Salary Structure'] = 'public/js/native_salary_structure_form.js'

before_install = "sr_hrms.install.before_install"
before_migrate = "sr_hrms.setup.deployment_migration.before_migrate"
after_install = ["sr_hrms.install.after_install", "sr_hrms.setup.hrms_navigation.install", "sr_hrms.setup.admin_salary_permissions.install"]
after_migrate = ["sr_hrms.install.after_migrate", "sr_hrms.setup.hrms_navigation.install", "sr_hrms.setup.admin_salary_permissions.install", "sr_hrms.setup.deployment_migration.repair_company_permission_scripts", "sr_hrms.setup.deployment_migration.verify"]
before_tests = "sr_hrms.single_company.prepare_legacy_regression_tests"
after_install.append('sr_hrms.setup.admin_email_permissions.install')
after_migrate.append('sr_hrms.setup.admin_email_permissions.install')
after_migrate.append('sr_hrms.setup.email_queue_schedule.install')
after_migrate.append('sr_hrms.setup.joining_notifications.install')

after_install.append('sr_hrms.setup.staff_user_permissions.install')

after_migrate.append('sr_hrms.setup.staff_user_permissions.install')
after_install.append('sr_hrms.setup.staff_employee_access.install')
after_migrate.append('sr_hrms.setup.staff_employee_access.install')
after_install.append('sr_hrms.setup.employee_activation.install')
after_migrate.append('sr_hrms.setup.employee_activation.install')
boot_session = "sr_hrms.single_company.boot_session"
override_whitelisted_methods = {"frappe.apps.get_apps": "sr_hrms.app_launcher.get_apps"}
override_whitelisted_methods['frappe.desk.doctype.kanban_board.kanban_board.get_kanban_boards'] = 'sr_hrms.services.list_view_permissions.get_kanban_boards'
override_whitelisted_methods['frappe.email.doctype.email_queue.email_queue.send_now'] = 'sr_hrms.services.email_queue_access.send_now'
update_website_context = "sr_hrms.app_launcher.update_website_context"

permission_query_conditions = {
    "HR Policy Settings": "sr_hrms.access.policies.company_scoped_query",
    "Leave Monthly Settlement": "sr_hrms.access.policies.company_scoped_query",
    "Company": "sr_hrms.access.policies.company_query",
    "Department": "sr_hrms.access.policies.department_query",
    "Designation": "sr_hrms.access.policies.designation_query",
    "Branch": "sr_hrms.access.policies.company_scoped_query",
    "Employment Type": "sr_hrms.access.policies.company_scoped_query",
    "Employee Grade": "sr_hrms.access.policies.company_scoped_query",
    "Employee": "sr_hrms.access.policies.employee_query",
    "Employee Transfer": "sr_hrms.access.policies.transfer_query",
    "Employee Profile Change Request": "sr_hrms.access.policies.profile_request_query",
    "Attendance Policy": "sr_hrms.access.policies.company_scoped_query",
    "Work Schedule": "sr_hrms.access.policies.work_schedule_query",
    "Work Schedule Assignment": "sr_hrms.access.policies.work_schedule_assignment_query",
    "Shift Type": "sr_hrms.access.policies.shift_type_query",
    "Shift Assignment": "sr_hrms.access.policies.shift_assignment_query",
    "Holiday List": "sr_hrms.access.policies.holiday_list_query",
    "Leave Accrual": "sr_hrms.access.policies.company_scoped_query",
    "Employee Separation": "sr_hrms.access.policies.employee_exit_query",
    "Employee Checkin": "sr_hrms.access.policies.employee_checkin_query",
    "Attendance": "sr_hrms.access.policies.attendance_query",
    "Attendance Regularization": "sr_hrms.access.policies.attendance_regularization_query",
    "Attendance Request": "sr_hrms.access.policies.attendance_request_query",
    "Attendance Period": "sr_hrms.access.policies.company_scoped_query",
    "Attendance Processing Log": "sr_hrms.access.policies.company_scoped_query",
    "Attendance Device": "sr_hrms.access.policies.attendance_device_query",
    "Employee Biometric Mapping": "sr_hrms.access.policies.company_scoped_query",
    "Device Sync Log": "sr_hrms.access.policies.device_sync_log_query",
    "Leave Type": "sr_hrms.access.policies.leave_type_query",
    "Leave Policy": "sr_hrms.access.policies.company_scoped_query",
    "Leave Period": "sr_hrms.access.policies.company_scoped_query",
    "Leave Policy Assignment": "sr_hrms.access.policies.leave_policy_assignment_query",
    "Leave Allocation": "sr_hrms.access.policies.leave_allocation_query",
    "Leave Application": "sr_hrms.access.policies.leave_application_query",
    "Leave Ledger Entry": "sr_hrms.access.policies.leave_ledger_entry_query",
    "Leave Balance Adjustment": "sr_hrms.access.policies.leave_balance_adjustment_query",
    "Salary Component": "sr_hrms.access.policies.salary_component_query",
    "Salary Structure": "sr_hrms.access.policies.salary_structure_query",
    "Salary Structure Assignment": "sr_hrms.access.policies.salary_structure_assignment_query",
    "Employee Payroll Profile": "sr_hrms.access.policies.employee_payroll_profile_query",
    "Company Payroll Settings": "sr_hrms.access.policies.company_payroll_settings_query",
    "Payroll Rule": "sr_hrms.access.policies.payroll_rule_query",
    "Additional Salary": "sr_hrms.access.policies.payroll_variable_input_query",
    "Payroll Tax Declaration": "sr_hrms.access.policies.payroll_tax_declaration_query",
    "Payroll Cycle": "sr_hrms.access.policies.payroll_period_query",
    "Payroll Entry": "sr_hrms.access.policies.payroll_entry_query",
    "Salary Slip": "sr_hrms.access.policies.salary_slip_query",
    "Holiday Work Request": "sr_hrms.access.policies.comp_off_request_query",
    "Comp Off Ledger Entry": "sr_hrms.access.policies.comp_off_ledger_entry_query",
}

has_permission = {
    "HR Policy Settings": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Monthly Settlement": "sr_hrms.access.policies.company_scoped_has_permission",
    "Company": "sr_hrms.access.policies.company_has_permission",
    "Department": "sr_hrms.access.policies.department_has_permission",
    "Designation": "sr_hrms.access.policies.designation_has_permission",
    "Branch": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employment Type": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Grade": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee": "sr_hrms.access.policies.employee_has_permission",
    "Employee Transfer": "sr_hrms.access.policies.transfer_has_permission",
    "Employee Profile Change Request": "sr_hrms.access.policies.profile_request_has_permission",
    "Attendance Policy": "sr_hrms.access.policies.company_scoped_has_permission",
    "Work Schedule": "sr_hrms.access.policies.work_schedule_has_permission",
    "Work Schedule Assignment": "sr_hrms.access.policies.work_schedule_assignment_has_permission",
    "Shift Type": "sr_hrms.access.policies.shift_type_has_permission",
    "Shift Assignment": "sr_hrms.access.policies.shift_assignment_has_permission",
    "Holiday List": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Accrual": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Separation": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Employee Checkin": "sr_hrms.access.policies.employee_checkin_has_permission",
    "Attendance": "sr_hrms.access.policies.attendance_has_permission",
    "Attendance Regularization": (
        "sr_hrms.access.policies.attendance_regularization_has_permission"
    ),
    "Attendance Request": "sr_hrms.access.policies.attendance_request_has_permission",
    "Attendance Period": "sr_hrms.access.policies.company_scoped_has_permission",
    "Attendance Processing Log": "sr_hrms.access.policies.company_scoped_has_permission",
    "Attendance Device": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Biometric Mapping": "sr_hrms.access.policies.company_scoped_has_permission",
    "Device Sync Log": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Type": "sr_hrms.access.policies.leave_type_has_permission",
    "Leave Policy": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Period": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Policy Assignment": "sr_hrms.access.policies.leave_policy_assignment_has_permission",
    "Leave Allocation": "sr_hrms.access.policies.leave_allocation_has_permission",
    "Leave Application": "sr_hrms.access.policies.leave_application_has_permission",
    "Leave Ledger Entry": "sr_hrms.access.policies.leave_ledger_entry_has_permission",
    "Leave Balance Adjustment": "sr_hrms.access.policies.leave_balance_adjustment_has_permission",
    "Salary Component": "sr_hrms.access.policies.salary_component_has_permission",
    "Salary Structure": "sr_hrms.access.policies.salary_structure_has_permission",
    "Salary Structure Assignment": (
        "sr_hrms.access.policies.salary_structure_assignment_has_permission"
    ),
    "Employee Payroll Profile": "sr_hrms.access.policies.employee_payroll_profile_has_permission",
    "Company Payroll Settings": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Rule": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Additional Salary": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Tax Declaration": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Cycle": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Entry": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Salary Slip": "sr_hrms.access.policies.salary_slip_has_permission",
    "Holiday Work Request": "sr_hrms.access.policies.comp_off_request_has_permission",
    "Comp Off Ledger Entry": "sr_hrms.access.policies.comp_off_ledger_entry_has_permission",
}

doc_events = {
    "File": {"validate": "sr_hrms.services.profile_documents.protect_file", "on_trash": "sr_hrms.services.profile_documents.protect_file"},
    "Email Queue": {"after_insert": "sr_hrms.services.fast_email.queue_new_email"},
    "Employee": {"on_trash": "sr_hrms.services.employee_file.protect_employee_archive"},
    "*": {
        "before_validate": "sr_hrms.single_company.validate_document",
        "validate": "sr_hrms.single_company.validate_document",
        "on_trash": "sr_hrms.single_company.protect_delete",
    },
    "User": {
        "on_update": ["sr_hrms.setup.staff_employee_access.repair_user",
            "sr_hrms.services.employee_activation.invite_on_login_enabled"],
        "after_insert": ["sr_hrms.services.user_notifications.sync_enabled",
            "sr_hrms.services.employee_login.provision_user_employee"],
        "before_validate": ["sr_hrms.single_company.validate_user",
            "sr_hrms.services.user_notifications.sync_enabled"],
        "validate": "sr_hrms.single_company.validate_user",
    },
    "Employee Transfer": {"before_insert": "sr_hrms.single_company.validate_document"},
    "User Permission": {
        "validate": ["sr_hrms.access.policies.validate_company_user_permission", "sr_hrms.setup.staff_employee_access.validate_employee_restriction"],
    },
    "DocShare": {"validate": "sr_hrms.access.policies.validate_hrms_share"},
}

scheduler_events = {
    "daily_long": ["sr_hrms.services.native_leave_scheduler.process_expired_native_allocations"],
    "hourly": ["sr_hrms.services.attendance.processor.process_recent_attendance"],
    "daily": [
        "sr_hrms.services.leave_accrual.credit_monthly_leave",
        "sr_hrms.services.leave_settlement.settle_completed_months",
        "sr_hrms.services.payroll.expire_comp_off_entries",
    ],
}

before_uninstall = 'sr_hrms.services.native_leave_scheduler.restore_before_uninstall'

for _master in ("Department", "Designation", "Employment Type", "Employee Grade", "Shift Type", "Branch", "Holiday List", "Leave Period"):
    doc_events[_master] = {
        "before_naming": "sr_hrms.services.native_masters.before_naming",
        "validate": "sr_hrms.services.native_masters.validate",
        "on_trash": "sr_hrms.services.native_masters.on_trash",
    }

fixtures = [
    {
        "dt": "Role",
        "filters": [
            ["name", "in", ["Employee HRO", "HR HRO", "Admin HRO"]]
        ],
    },
]

# People operations: role-safe events and transactional request notifications.
permission_query_conditions.update({
    "People Event": "sr_hrms.services.people_events.event_query",
    "HR Message": "sr_hrms.services.people_notifications.message_query",
})
has_permission.update({
    "People Event": "sr_hrms.services.people_events.event_permission",
    "HR Message": "sr_hrms.services.people_notifications.message_permission",
})
for _request_type in ("Leave Application", "Holiday Work Request", "Attendance Request"):
    doc_events.setdefault(_request_type, {})["on_update"] = "sr_hrms.services.policy_approvals.request_changed"
scheduler_events["daily"].append("sr_hrms.services.people_notifications.daily_reminders")


# Register the installed app in Frappe's /apps launcher.
add_to_apps_screen = [{
    "name": "sr_hrms",
    "title": "sr_hrms",
    "logo": "/assets/sr_hrms/images/sr-hrms-logo.svg",
    "route": "/hro",
    "has_permission": "sr_hrms.app_launcher.has_app_permission",
}]

# Native storage, retaining the established application forms and workflows.
doc_events['Holiday List']['before_validate'] = 'sr_hrms.services.native_leave_ledger.validate_calendar'
override_doctype_class['Attendance'] = "sr_hrms.services.native_transactions.NativeAttendance"
doctype_js['Attendance'] = 'public/js/native_attendance_form.js'
override_doctype_class['Attendance Request'] = "sr_hrms.services.native_transactions.NativeAttendanceRequest"
doctype_js['Attendance Request'] = 'public/js/native_attendance_request_form.js'
override_doctype_class['Employee Separation'] = "sr_hrms.services.native_transactions.NativeEmployeeSeparation"
doctype_js['Employee Separation'] = 'public/js/native_employee_separation_form.js'
override_doctype_class['Leave Allocation'] = "sr_hrms.services.native_transactions.NativeLeaveAllocation"
override_doctype_class['Leave Application'] = "sr_hrms.services.native_transactions.NativeLeaveApplication"
doctype_js['Leave Application'] = 'public/js/native_leave_application_form.js'
override_doctype_class['Leave Ledger Entry'] = "sr_hrms.services.native_transactions.NativeLeaveLedgerEntry"
override_doctype_class['Leave Policy Assignment'] = "sr_hrms.services.native_transactions.NativeLeavePolicyAssignment"
override_doctype_class['Payroll Entry'] = "sr_hrms.services.native_transactions.NativePayrollEntry"
doctype_js['Payroll Entry'] = 'public/js/native_payroll_entry_form.js'
override_doctype_class['Additional Salary'] = "sr_hrms.services.native_transactions.NativeAdditionalSalary"
doctype_js['Additional Salary'] = 'public/js/native_additional_salary_form.js'
override_doctype_class['Salary Structure Assignment'] = "sr_hrms.services.native_transactions.NativeSalaryStructureAssignment"
doctype_js['Salary Structure Assignment'] = 'public/js/native_salary_structure_assignment_form.js'
override_doctype_class['Salary Structure'] = "sr_hrms.services.native_transactions.NativeSalaryStructure"
override_doctype_class['Salary Slip'] = "sr_hrms.services.native_transactions.NativeSalarySlip"
doctype_js['Salary Slip'] = 'public/js/native_salary_slip_form.js'

doc_events.setdefault('Company', {})['on_update'] = 'sr_hrms.setup.single_company.company_saved'

doctype_js['Company'] = 'public/js/native_company_form.js'

# Keep the single HRMS launcher fresh without rebuilding unrelated assets.
_hrms_entry_version = sha256((Path(__file__).parent / "public/js/hrms_entry.js").read_bytes()).hexdigest()[:12]
app_include_js.append(f"/assets/sr_hrms/js/hrms_entry.js?v={_hrms_entry_version}")

# Joining records are mutated only through scoped workflow endpoints.
after_install.append('sr_hrms.services.joining.bootstrap')
after_migrate.append('sr_hrms.services.joining.bootstrap')
permission_query_conditions['Joining Application'] = 'sr_hrms.services.joining.query'
has_permission['Joining Application'] = 'sr_hrms.services.joining.permitted'
for _joining_dt in ('Joining Application', 'Joining Review Event'):
    doc_events[_joining_dt] = {event: 'sr_hrms.services.joining.guard' for event in ('validate', 'on_trash')}
doc_events['Joining Settings'] = {'validate': 'sr_hrms.services.joining.validate_settings'}
doc_events['Joining Checklist Template'] = {'validate': 'sr_hrms.services.joining.validate_template'}
scheduler_events.setdefault('daily', []).append('sr_hrms.services.joining.reminders')
_employee_validate_hooks = doc_events.setdefault('Employee', {}).get('validate', [])
if isinstance(_employee_validate_hooks, str):
    _employee_validate_hooks = [_employee_validate_hooks]
doc_events['Employee']['validate'] = list(_employee_validate_hooks) + ['sr_hrms.services.joining.employee_activation_guard']
doctype_js['Joining Checklist Template'] = 'public/js/joining_template.js'

permission_query_conditions['Employee Performance Case'] = 'sr_hrms.services.performance.query'
has_permission['Employee Performance Case'] = 'sr_hrms.services.performance.permitted'
doc_events['Employee Performance Case'] = {event: 'sr_hrms.services.performance.guard' for event in ('validate', 'on_trash')}
doc_events['Performance Settings'] = {'validate':'sr_hrms.services.performance.validate_settings'}
scheduler_events.setdefault('daily', []).append('sr_hrms.services.performance.reminders')

# Appointment terms are immutable outside the scoped workflow.
for _appointment_dt in ('Employee Appointment Letter', 'Appointment Letter Template'):
    permission_query_conditions[_appointment_dt] = 'sr_hrms.services.appointments.query'
    has_permission[_appointment_dt] = 'sr_hrms.services.appointments.permitted'
    doc_events[_appointment_dt] = {event: 'sr_hrms.services.appointments.guard' for event in ('validate', 'on_trash')}

for _asset_dt in ("HR Asset Record", "HR Asset Settings"):
    permission_query_conditions[_asset_dt] = "sr_hrms.services.assets.query"
    has_permission[_asset_dt] = "sr_hrms.services.assets.permitted"
    doc_events[_asset_dt] = {event: "sr_hrms.services.assets.guard" for event in ("validate", "on_trash")}

for _clearance_dt in ("HR Clearance Case", "HR Clearance Settings"):
    permission_query_conditions[_clearance_dt] = "sr_hrms.services.assets.query"
    has_permission[_clearance_dt] = "sr_hrms.services.assets.permitted"
    doc_events[_clearance_dt] = {event: "sr_hrms.services.clearance.guard" for event in ("validate", "on_trash")}
doc_events.setdefault("Employee Separation", {})["validate"] = "sr_hrms.services.clearance.validate_separation"
scheduler_events["daily"].append("sr_hrms.services.clearance.reminders")

after_install.append("sr_hrms.services.letterheads.install")
after_migrate.append("sr_hrms.services.letterheads.install")

for _request_dt in ('HR Employee Request', 'HR Request Settings'):
    permission_query_conditions[_request_dt] = 'sr_hrms.services.employee_requests.query'
    has_permission[_request_dt] = 'sr_hrms.services.employee_requests.permitted'
    doc_events[_request_dt] = {event:'sr_hrms.services.employee_requests.guard' for event in ('validate','on_trash')}

after_migrate.append("sr_hrms.services.public_links.repair_notification_links")

after_install.append("sr_hrms.setup.staff_operational_permissions.install")
after_migrate.append("sr_hrms.setup.staff_operational_permissions.install")

# Empty-site dropdown defaults; existing company policy choices remain untouched.
after_install.append("sr_hrms.setup.absence_defaults.install")
after_migrate.append("sr_hrms.setup.absence_defaults.install")

scheduler_events.setdefault('hourly', []).append('sr_hrms.services.employee_requests.apply_due_transfers')

# Optional rules preserve all current defaults until HR publishes assignments.
after_install.append('sr_hrms.setup.optional_policy_schema.install')
after_migrate.append('sr_hrms.setup.optional_policy_schema.install')
after_install.append('sr_hrms.setup.attendance_integrity.install')
after_migrate.append('sr_hrms.setup.attendance_integrity.install')
after_install.append('sr_hrms.setup.attendance_automation.install')
after_migrate.append('sr_hrms.setup.attendance_automation.install')
for _optional_type in ('HR Policy Assignment', 'Work Schedule Exception'):
    permission_query_conditions[_optional_type] = 'sr_hrms.access.policies.company_scoped_query'
    has_permission[_optional_type] = 'sr_hrms.access.policies.company_scoped_has_permission'
for _optional_request in ('Attendance Permission Request', 'Early Departure Request', 'Overtime Approval', 'Short Leave Request'):
    permission_query_conditions[_optional_request] = 'sr_hrms.services.policy_requests.request_query'
    has_permission[_optional_request] = 'sr_hrms.services.policy_requests.request_permission'

# Opt-in employee-owned access. Other sites retain their current role workflow.
after_install.append('sr_hrms.services.employee_access.install')
after_migrate.append('sr_hrms.services.employee_access.install')
before_request = ['sr_hrms.services.employee_access.before_request']
for _event, _handler in [('validate','validate'),('on_update','sync')]:
    _current = doc_events['Employee'].get(_event, [])
    if isinstance(_current, str): _current = [_current]
    doc_events['Employee'][_event] = list(_current) + ['sr_hrms.services.employee_access.' + _handler]


# Attendance audit records are always captured; company grants control visibility.
after_install.append('sr_hrms.setup.attendance_audit.install')
after_migrate.append('sr_hrms.setup.attendance_audit.install')
for _event in ('after_insert', 'on_update', 'on_cancel', 'on_update_after_submit', 'on_change'):
    _existing = doc_events.setdefault('Attendance', {}).get(_event, [])
    if isinstance(_existing, str): _existing = [_existing]
    doc_events['Attendance'][_event] = [*_existing, 'sr_hrms.services.attendance_audit.record']
_existing = doc_events.setdefault('Company', {}).get('validate', [])
if isinstance(_existing, str): _existing = [_existing]
doc_events['Company']['validate'] = [*_existing, 'sr_hrms.services.attendance_audit.validate_company']
doc_events['Attendance Audit Entry'] = {event:'sr_hrms.services.attendance_audit.protect' for event in ('before_insert','validate','on_trash')}
has_permission['Attendance Audit Entry'] = 'sr_hrms.services.attendance_audit.permission'
permission_query_conditions['Attendance Audit Entry'] = 'sr_hrms.services.attendance_audit.query'
for _type, _query in (('Version','version_query'),('Comment','comment_query')):
    has_permission[_type] = 'sr_hrms.services.attendance_audit.history_permission'
    permission_query_conditions[_type] = 'sr_hrms.services.attendance_audit.' + _query
before_request.append('sr_hrms.services.attendance_audit.guard_read_request')
after_request.append('sr_hrms.services.attendance_audit.redact_response')

_existing = doc_events['Attendance'].get('before_validate', [])
if isinstance(_existing, str): _existing = [_existing]
doc_events['Attendance']['before_validate'] = [*_existing, 'sr_hrms.services.attendance_audit.preserve_owner']

# Scoped retention applies to ordinary delete APIs as well as custom workspaces.
after_install.append('sr_hrms.setup.record_lifecycle.install')
after_migrate.append('sr_hrms.setup.record_lifecycle.install')

# Optional lifecycle rules are disabled on existing sites until explicitly configured.
after_install.append('sr_hrms.setup.lifecycle_policy.install')
after_migrate.append('sr_hrms.setup.lifecycle_policy.install')
for _dt, _event, _handler in (
    ('Employee', 'on_update', 'on_employee_update'),
    ('Company', 'validate', 'validate_company'),
):
    _existing = doc_events.setdefault(_dt, {}).get(_event, [])
    if isinstance(_existing, str):
        _existing = [_existing]
    doc_events[_dt][_event] = [*_existing, 'sr_hrms.services.lifecycle_policy.' + _handler]
permission_query_conditions['HR Employee Training'] = 'sr_hrms.access.policies.company_scoped_query'
has_permission['HR Employee Training'] = 'sr_hrms.access.policies.company_scoped_has_permission'
from sr_hrms.services.record_lifecycle import TYPES as _retention_types
for _dt in _retention_types:
    _list = doctype_list_js.get(_dt, [])
    if isinstance(_list, str): _list = [_list]
    doctype_list_js[_dt] = [*_list, 'public/js/record_lifecycle_list.js']
    for _event, _handler in (('on_trash', 'protect_delete'), ('validate', 'protect_archive')):
        _old = doc_events.setdefault(_dt, {}).get(_event, [])
        if isinstance(_old, str): _old = [_old]
        doc_events[_dt][_event] = [*_old, 'sr_hrms.services.record_lifecycle.' + _handler]
_old = doc_events['Company'].get('validate', [])
if isinstance(_old, str): _old = [_old]
doc_events['Company']['validate'] = [*_old, 'sr_hrms.services.record_lifecycle.validate_company']
doc_events['Record Lifecycle Event'] = {e: 'sr_hrms.services.record_lifecycle.protect_event' for e in ('before_insert', 'validate', 'on_trash')}
has_permission['Record Lifecycle Event'] = 'sr_hrms.services.record_lifecycle.audit_permission'
permission_query_conditions['Record Lifecycle Event'] = 'sr_hrms.services.record_lifecycle.audit_query'
app_include_js.append(asset_url('js/record_lifecycle.js'))
for _dt in ('Leave Ledger Entry', 'Comp Off Ledger Entry', 'Leave Accrual', 'Device Sync Log', 'Attendance Processing Log', 'HR Message'):
    _old = doc_events.setdefault(_dt, {}).get('on_trash', [])
    if isinstance(_old, str): _old = [_old]
    doc_events[_dt]['on_trash'] = [*_old, 'sr_hrms.services.record_lifecycle.protect_evidence']

after_install += ['sr_hrms.setup.request_approval.install', 'sr_hrms.setup.request_approval.restrict_shared_administration']
after_migrate += ['sr_hrms.setup.request_approval.install', 'sr_hrms.setup.request_approval.restrict_shared_administration']
permission_query_conditions['Attendance Regularization'] = 'sr_hrms.services.request_approval.regularization_query'
permission_query_conditions['Work Schedule Exception'] = 'sr_hrms.services.request_approval.roster_query'
for _dt in ('Attendance Regularization','Work Schedule Exception'):
    has_permission[_dt] = 'sr_hrms.services.request_approval.permission'

after_migrate.append("sr_hrms.setup.bharat_appointment_layout.execute")

permission_query_conditions['Company Workflow Settings'] = 'sr_hrms.services.company_workflows.query'
has_permission['Company Workflow Settings'] = 'sr_hrms.services.company_workflows.permission'
