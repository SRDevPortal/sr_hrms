app_name = "sr_hrms"
app_title = "sr_hrms"
app_publisher = "Buopso"
app_description = "sr_hrms employee, attendance, leave, and payroll management"
app_email = "support@example.com"
app_license = "MIT"

# Optional Raven integration: a missing avatar must not abort employee sync.
override_doctype_class = {
    "Raven User": "sr_hrms.services.raven_user.HRORavenUser",
}

from hashlib import sha256
from pathlib import Path

_hrms_css_version = sha256((Path(__file__).parent / "public/css/hrms.css").read_bytes()).hexdigest()[:12]
_workspace_css_version = sha256((Path(__file__).parent / "public/css/workspace.css").read_bytes()).hexdigest()[:12]
app_include_css = [f"/assets/sr_hrms/css/hrms.css?v={_hrms_css_version}",
                   f"/assets/sr_hrms/css/workspace.css?v={_workspace_css_version}"]
app_include_js = ["sr_hrms.bundle.js", "/assets/sr_hrms/js/single_company.js"]
doctype_list_js = {"User": "public/js/user_list.js", "Employee HRO": "public/js/employee_hro_list.js"}

before_install = "sr_hrms.install.before_install"
after_install = "sr_hrms.install.after_install"
after_migrate = "sr_hrms.install.after_migrate"
before_tests = "sr_hrms.single_company.prepare_legacy_regression_tests"
boot_session = "sr_hrms.single_company.boot_session"
override_whitelisted_methods = {"frappe.apps.get_apps": "sr_hrms.app_launcher.get_apps"}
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
    "Employee HRO": "sr_hrms.access.policies.employee_query",
    "Employee Transfer": "sr_hrms.access.policies.transfer_query",
    "Employee Profile Change Request": "sr_hrms.access.policies.profile_request_query",
    "Attendance Policy": "sr_hrms.access.policies.company_scoped_query",
    "Work Schedule": "sr_hrms.access.policies.work_schedule_query",
    "Work Schedule Assignment": "sr_hrms.access.policies.work_schedule_assignment_query",
    "Shift Type": "sr_hrms.access.policies.shift_type_query",
    "Shift Assignment": "sr_hrms.access.policies.shift_assignment_query",
    "Holiday List": "sr_hrms.access.policies.company_scoped_query",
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
    "Employee HRO": "sr_hrms.access.policies.employee_has_permission",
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
    "*": {
        "before_validate": "sr_hrms.single_company.validate_document",
        "validate": "sr_hrms.single_company.validate_document",
        "on_trash": "sr_hrms.single_company.protect_delete",
    },
    "User": {
        "after_insert": "sr_hrms.services.employee_login.provision_user_employee",
        "before_validate": "sr_hrms.single_company.validate_user",
        "validate": "sr_hrms.single_company.validate_user",
    },
    "User Permission": {
        "validate": "sr_hrms.access.policies.validate_company_user_permission",
    },
    "DocShare": {"validate": "sr_hrms.access.policies.validate_hrms_share"},
}

scheduler_events = {
    "hourly": ["sr_hrms.services.attendance.processor.process_recent_attendance"],
    "daily": [
        "sr_hrms.services.leave_accrual.credit_monthly_leave",
        "sr_hrms.services.leave_settlement.settle_completed_months",
        "sr_hrms.services.transfer.process_scheduled_transfers",
        "sr_hrms.services.payroll.expire_comp_off_entries",
    ],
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
    doc_events.setdefault(_request_type, {})["on_update"] = "sr_hrms.services.people_notifications.request_changed"
scheduler_events["daily"].append("sr_hrms.services.people_notifications.daily_reminders")


# Register the installed app in Frappe's /apps launcher.
add_to_apps_screen = [{
    "name": "sr_hrms",
    "title": "sr_hrms",
    "logo": "/assets/sr_hrms/images/sr-hrms-logo.svg",
    "route": "/hro",
    "has_permission": "sr_hrms.app_launcher.has_app_permission",
}]
