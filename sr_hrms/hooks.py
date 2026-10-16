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
after_install = ["sr_hrms.install.after_install", "sr_hrms.setup.hrms_navigation.install"]
after_migrate = ["sr_hrms.install.after_migrate", "sr_hrms.setup.hrms_navigation.install"]
before_tests = "sr_hrms.single_company.prepare_legacy_regression_tests"
boot_session = "sr_hrms.single_company.boot_session"

permission_query_conditions = {
    "HR Policy Settings HRO": "sr_hrms.access.policies.company_scoped_query",
    "Leave Monthly Settlement HRO": "sr_hrms.access.policies.company_scoped_query",
    "Company HRO": "sr_hrms.access.policies.company_query",
    "Department HRO": "sr_hrms.access.policies.department_query",
    "Designation HRO": "sr_hrms.access.policies.designation_query",
    "Work Location HRO": "sr_hrms.access.policies.company_scoped_query",
    "Employment Type HRO": "sr_hrms.access.policies.company_scoped_query",
    "Employee Grade HRO": "sr_hrms.access.policies.company_scoped_query",
    "Employee HRO": "sr_hrms.access.policies.employee_query",
    "Employee Company Transfer HRO": "sr_hrms.access.policies.transfer_query",
    "Employee Profile Change Request HRO": "sr_hrms.access.policies.profile_request_query",
    "Attendance Policy HRO": "sr_hrms.access.policies.company_scoped_query",
    "Work Schedule HRO": "sr_hrms.access.policies.work_schedule_query",
    "Work Schedule Assignment HRO": "sr_hrms.access.policies.work_schedule_assignment_query",
    "Shift Type HRO": "sr_hrms.access.policies.shift_type_query",
    "Shift Assignment HRO": "sr_hrms.access.policies.shift_assignment_query",
    "Holiday List HRO": "sr_hrms.access.policies.company_scoped_query",
    "Leave Accrual HRO": "sr_hrms.access.policies.company_scoped_query",
    "Employee Exit HRO": "sr_hrms.access.policies.employee_exit_query",
    "Employee Checkin HRO": "sr_hrms.access.policies.employee_checkin_query",
    "Attendance HRO": "sr_hrms.access.policies.attendance_query",
    "Attendance Regularization HRO": "sr_hrms.access.policies.attendance_regularization_query",
    "Attendance Request HRO": "sr_hrms.access.policies.attendance_request_query",
    "Attendance Period HRO": "sr_hrms.access.policies.company_scoped_query",
    "Attendance Processing Log HRO": "sr_hrms.access.policies.company_scoped_query",
    "Attendance Device HRO": "sr_hrms.access.policies.attendance_device_query",
    "Employee Biometric Mapping HRO": "sr_hrms.access.policies.company_scoped_query",
    "Device Sync Log HRO": "sr_hrms.access.policies.device_sync_log_query",
    "Leave Type HRO": "sr_hrms.access.policies.leave_type_query",
    "Leave Policy HRO": "sr_hrms.access.policies.company_scoped_query",
    "Leave Period HRO": "sr_hrms.access.policies.company_scoped_query",
    "Leave Policy Assignment HRO": "sr_hrms.access.policies.leave_policy_assignment_query",
    "Leave Allocation HRO": "sr_hrms.access.policies.leave_allocation_query",
    "Leave Application HRO": "sr_hrms.access.policies.leave_application_query",
    "Leave Ledger Entry HRO": "sr_hrms.access.policies.leave_ledger_entry_query",
    "Leave Balance Adjustment HRO": "sr_hrms.access.policies.leave_balance_adjustment_query",
    "Salary Component HRO": "sr_hrms.access.policies.salary_component_query",
    "Salary Structure HRO": "sr_hrms.access.policies.salary_structure_query",
    "Salary Structure Assignment HRO": "sr_hrms.access.policies.salary_structure_assignment_query",
    "Employee Payroll Profile HRO": "sr_hrms.access.policies.employee_payroll_profile_query",
    "Company Payroll Settings HRO": "sr_hrms.access.policies.company_payroll_settings_query",
    "Payroll Rule HRO": "sr_hrms.access.policies.payroll_rule_query",
    "Payroll Variable Input HRO": "sr_hrms.access.policies.payroll_variable_input_query",
    "Payroll Tax Declaration HRO": "sr_hrms.access.policies.payroll_tax_declaration_query",
    "Payroll Period HRO": "sr_hrms.access.policies.payroll_period_query",
    "Payroll Entry HRO": "sr_hrms.access.policies.payroll_entry_query",
    "Salary Slip HRO": "sr_hrms.access.policies.salary_slip_query",
    "Comp Off Request HRO": "sr_hrms.access.policies.comp_off_request_query",
    "Comp Off Ledger Entry HRO": "sr_hrms.access.policies.comp_off_ledger_entry_query",
}

has_permission = {
    "HR Policy Settings HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Monthly Settlement HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Company HRO": "sr_hrms.access.policies.company_has_permission",
    "Department HRO": "sr_hrms.access.policies.department_has_permission",
    "Designation HRO": "sr_hrms.access.policies.designation_has_permission",
    "Work Location HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employment Type HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Grade HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee HRO": "sr_hrms.access.policies.employee_has_permission",
    "Employee Company Transfer HRO": "sr_hrms.access.policies.transfer_has_permission",
    "Employee Profile Change Request HRO": "sr_hrms.access.policies.profile_request_has_permission",
    "Attendance Policy HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Work Schedule HRO": "sr_hrms.access.policies.work_schedule_has_permission",
    "Work Schedule Assignment HRO": "sr_hrms.access.policies.work_schedule_assignment_has_permission",
    "Shift Type HRO": "sr_hrms.access.policies.shift_type_has_permission",
    "Shift Assignment HRO": "sr_hrms.access.policies.shift_assignment_has_permission",
    "Holiday List HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Accrual HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Exit HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Employee Checkin HRO": "sr_hrms.access.policies.employee_checkin_has_permission",
    "Attendance HRO": "sr_hrms.access.policies.attendance_has_permission",
    "Attendance Regularization HRO": (
        "sr_hrms.access.policies.attendance_regularization_has_permission"
    ),
    "Attendance Request HRO": "sr_hrms.access.policies.attendance_request_has_permission",
    "Attendance Period HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Attendance Processing Log HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Attendance Device HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Employee Biometric Mapping HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Device Sync Log HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Type HRO": "sr_hrms.access.policies.leave_type_has_permission",
    "Leave Policy HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Period HRO": "sr_hrms.access.policies.company_scoped_has_permission",
    "Leave Policy Assignment HRO": "sr_hrms.access.policies.leave_policy_assignment_has_permission",
    "Leave Allocation HRO": "sr_hrms.access.policies.leave_allocation_has_permission",
    "Leave Application HRO": "sr_hrms.access.policies.leave_application_has_permission",
    "Leave Ledger Entry HRO": "sr_hrms.access.policies.leave_ledger_entry_has_permission",
    "Leave Balance Adjustment HRO": "sr_hrms.access.policies.leave_balance_adjustment_has_permission",
    "Salary Component HRO": "sr_hrms.access.policies.salary_component_has_permission",
    "Salary Structure HRO": "sr_hrms.access.policies.salary_structure_has_permission",
    "Salary Structure Assignment HRO": (
        "sr_hrms.access.policies.salary_structure_assignment_has_permission"
    ),
    "Employee Payroll Profile HRO": "sr_hrms.access.policies.employee_payroll_profile_has_permission",
    "Company Payroll Settings HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Rule HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Variable Input HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Tax Declaration HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Period HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Payroll Entry HRO": "sr_hrms.access.policies.payroll_company_scoped_has_permission",
    "Salary Slip HRO": "sr_hrms.access.policies.salary_slip_has_permission",
    "Comp Off Request HRO": "sr_hrms.access.policies.comp_off_request_has_permission",
    "Comp Off Ledger Entry HRO": "sr_hrms.access.policies.comp_off_ledger_entry_has_permission",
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
    "People Event HRO": "sr_hrms.services.people_events.event_query",
    "HR Message HRO": "sr_hrms.services.people_notifications.message_query",
})
has_permission.update({
    "People Event HRO": "sr_hrms.services.people_events.event_permission",
    "HR Message HRO": "sr_hrms.services.people_notifications.message_permission",
})
for _request_type in ("Leave Application HRO", "Comp Off Request HRO", "Attendance Request HRO"):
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

# Keep the single HRMS launcher fresh without rebuilding unrelated assets.
_hrms_entry_version = sha256((Path(__file__).parent / "public/js/hrms_entry.js").read_bytes()).hexdigest()[:12]
app_include_js.append(f"/assets/sr_hrms/js/hrms_entry.js?v={_hrms_entry_version}")
