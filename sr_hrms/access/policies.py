from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import company as single_company, effective_roles, is_admin

HR_ROLES = {"HR Manager HRO", "HR User HRO"}
PAYROLL_MANAGER_ROLES = {"HR Manager HRO", "Accounts Manager HRO"}
PAYROLL_ROLES = PAYROLL_MANAGER_ROLES | {"HR User HRO", "Accounts User HRO"}
WRITE_PERMISSIONS = {"create", "write", "delete", "submit", "cancel", "amend"}
PROTECTED_DOCTYPES = {
    "HR Policy Assignment", "Work Schedule Exception", "Short Leave Request", "Attendance Permission Request", "Early Departure Request", "Overtime Approval",
    "HR Policy Settings",
    "Leave Monthly Settlement",
    "Company",
    "Department",
    "Designation",
    "Branch",
    "Employment Type",
    "Employee Grade",
    "Employee HRO", "Employee",
    "SR Employee Address",
    "SR Employee Emergency Contact",
    "SR Employee Dependent",
    "Employee Education HRO",
    "Employee Previous Experience HRO",
    "SR Employee Document",
    "Employee Company History HRO",
    "Employee Transfer",
    "Employee Profile Change Request",
    "Attendance Policy",
    "Work Schedule",
    "Work Schedule Day",
    "Work Schedule Assignment",
    "Shift Type",
    "Shift Assignment",
    "Holiday List",
    "Holiday",
    "Employee Checkin",
    "Attendance",
    "Attendance Regularization",
    "Attendance Request",
    "Attendance Period",
    "Attendance Processing Log",
    "Attendance Processing Error",
    "Attendance Device",
    "Employee Biometric Mapping",
    "Device Sync Log",
    "Device Sync Error",
    "Leave Type",
    "Leave Policy",
    "Leave Policy Detail",
    "Leave Period",
    "Leave Policy Assignment",
    "Leave Allocation",
    "Leave Accrual",
    "Employee Separation",
    "Exit Clearance Task",
    "Exit Settlement Item",
    "Leave Application",
    "Leave Ledger Entry",
    "Leave Balance Adjustment",
    "Salary Component",
    "Salary Structure",
    "Salary Detail",
    "Salary Structure Assignment",
    "Employee Payroll Profile",
    "Company Payroll Settings",
    "Payroll Rule",
    "Payroll Rule Parameter",
    "Payroll Rule Slab",
    "Additional Salary",
    "Payroll Tax Declaration",
    "Salary Assignment Override",
    "Payroll Cycle",
    "Payroll Entry",
    "Payroll Employee Detail",
    "Salary Slip",
    "Salary Detail",
    "Holiday Work Request",
    "Comp Off Ledger Entry",
}


def _user(user=None):
    return user or frappe.session.user


def _is_administrator(user):
    from sr_hrms.services.employee_access import enabled, system_admin
    if enabled() and system_admin(user):
        return True
    return user == "Administrator"


def _roles(user):
    return effective_roles(user)


def _is_hr(user):
    return bool(_roles(user) & HR_ROLES)


def _is_hr_manager(user):
    return "HR Manager HRO" in _roles(user)


def _is_payroll_user(user):
    return bool(_roles(user) & PAYROLL_ROLES)


def _is_payroll_manager(user):
    return bool(_roles(user) & PAYROLL_MANAGER_ROLES)


def get_user_company(user=None):
    """Return the sole allowed company, or None when access must be denied."""
    user = _user(user)
    if single_company():
        return single_company() if _is_hr(user) or _is_administrator(user) else None
    if _is_administrator(user):
        return None
    if not _is_hr(user):
        return None

    companies = employee_gateway.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
        distinct=True,
        limit_page_length=2,
    )
    return companies[0] if len(companies) == 1 else None


def get_employee_company(user=None):
    """Return the active company linked to an employee self-service user."""
    user = _user(user)
    if user in {"Administrator", "Guest"} or "Employee HRO" not in _roles(user):
        return None
    return employee_gateway.get_value("Employee HRO", {"user_id": user, "status": "Active"}, "company")


def get_payroll_user_company(user=None):
    """Return the sole assigned company for HR HRO or Accounts payroll users."""
    user = _user(user)
    if single_company():
        return single_company() if _is_payroll_user(user) or _is_administrator(user) else None
    if _is_administrator(user):
        return None
    if not _is_payroll_user(user):
        return None

    companies = employee_gateway.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
        distinct=True,
        limit_page_length=2,
    )
    return companies[0] if len(companies) == 1 else None


def get_accessible_company(user=None):
    """Return the one Company a user may reference in Link fields."""
    user = _user(user)
    if single_company() and _is_administrator(user):
        return single_company()
    if _is_administrator(user):
        return None
    if _is_hr(user):
        return get_user_company(user)
    if _is_payroll_user(user):
        return get_payroll_user_company(user)
    return get_employee_company(user)


def _company_condition(doctype, company_field, user=None):
    user = _user(user)
    if single_company():
        return f"`tab{doctype}`.`{company_field}` = {frappe.db.escape(single_company())}"
    if _is_administrator(user):
        return ""
    company = get_user_company(user)
    if not company:
        return "1=0"
    return f"`tab{doctype}`.`{company_field}` = {frappe.db.escape(company)}"


def company_query(user=None):
    user = _user(user)
    if single_company():
        return f"`tabCompany`.`name` = {frappe.db.escape(single_company())}"
    if _is_administrator(user):
        return ""
    company = get_accessible_company(user)
    if not company:
        return "1=0"
    return f"`tabCompany`.`name` = {frappe.db.escape(company)}"


def company_scoped_query(user=None, doctype=None):
    # Frappe supplies the DocType for both the base query and linked-title
    # joins. Qualifying it also lets Frappe substitute the JOIN table alias.
    if not doctype:
        return "1=0"
    if doctype not in frappe.get_hooks("permission_query_conditions"):
        return "1=0"
    return _company_condition(doctype, "company", user)


def holiday_list_query(user=None, doctype=None):
    """Only business calendars belong in lists and calendar selectors.

    Leave-calculation snapshots remain stored for native ledger calculations.
    """
    scope = _company_condition("Holiday List", "company", user) or "1=1"
    return (scope
            + " AND COALESCE(`tabHoliday List`.`custom_sr_leave_application`, '') = ''"
            + " AND COALESCE(`tabHoliday List`.`custom_sr_leave_calculation_snapshot`, 0) = 0")


def shift_type_query(user=None, doctype=None):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return _company_condition('Shift Type', 'company', user)
    employee = _employee_for_user(user)
    company = get_employee_company(user)
    if not employee or not company:
        return '1=0'
    return (f"`tabShift Type`.`company` = {frappe.db.escape(company)} AND "
            f"`tabShift Type`.`name` IN (SELECT shift_type FROM `tabShift Assignment` "
            f"WHERE employee = {frappe.db.escape(employee)} AND company = {frappe.db.escape(company)})")


def work_schedule_query(user=None, doctype=None):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return _company_condition('Work Schedule', 'company', user)
    employee = _employee_for_user(user)
    company = get_employee_company(user)
    if not employee or not company:
        return '1=0'
    return (f"`tabWork Schedule`.`company` = {frappe.db.escape(company)} AND "
            f"`tabWork Schedule`.`name` IN (SELECT work_schedule FROM `tabWork Schedule Assignment` "
            f"WHERE employee = {frappe.db.escape(employee)} AND company = {frappe.db.escape(company)})")


def work_schedule_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    return bool(ptype in {'read', 'select'} and employee and doc.company == get_employee_company(user)
                and employee_gateway.exists('Work Schedule Assignment', {'employee':employee, 'company':doc.company, 'work_schedule':doc.name}))


def shift_type_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    return bool(ptype in {'read', 'select'} and employee and doc.company == get_employee_company(user)
                and employee_gateway.exists('Shift Assignment', {'employee':employee, 'company':doc.company, 'shift_type':doc.name}))


def device_sync_log_query(user=None):
    """Qualify Company because list views join Attendance Device, which also has Company."""
    return _company_condition("Device Sync Log", "company", user)


def attendance_device_query(user=None):
    """Use a qualified condition when Attendance Device is joined into another list."""
    return _company_condition("Attendance Device", "company", user)


def department_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabDepartment`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    department = employee_gateway.get_value("Employee HRO", employee, "department") if employee else None
    if not department:
        return "1=0"
    return f"`tabDepartment`.`name` = {frappe.db.escape(department)}"


def designation_query(user=None):
    return _qualified_payroll_company_query("Designation", user)


def designation_has_permission(doc, user=None, ptype=None, debug=False):
    if ptype == "select" and _is_payroll_user(_user(user)):
        return doc.company == get_payroll_user_company(user)
    return company_scoped_has_permission(doc, user, ptype, debug)


def leave_type_query(user=None):
    """Expose leave choices to employees without granting other company access."""
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_user_company(user) if _is_hr(user) else get_employee_company(user)
    if not company:
        return "1=0"
    return f"`tabLeave Type`.`company` = {frappe.db.escape(company)}"


def payroll_company_scoped_query(user=None):
    """Compatibility helper; new hooks use DocType-qualified wrappers below."""
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if not company:
        return "1=0"
    return f"`company` = {frappe.db.escape(company)}"


def _qualified_payroll_company_query(doctype, user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if not company:
        return "1=0"
    return f"`tab{doctype}`.`company` = {frappe.db.escape(company)}"


def company_payroll_settings_query(user=None):
    return _qualified_payroll_company_query("Company Payroll Settings", user)


def payroll_rule_query(user=None):
    return _qualified_payroll_company_query("Payroll Rule", user)


def payroll_variable_input_query(user=None):
    return _qualified_payroll_company_query("Additional Salary", user)


def payroll_tax_declaration_query(user=None):
    return _qualified_payroll_company_query("Payroll Tax Declaration", user)


def payroll_period_query(user=None):
    return _qualified_payroll_company_query("Payroll Cycle", user)


def payroll_entry_query(user=None):
    return _qualified_payroll_company_query("Payroll Entry", user)


def employee_exit_query(user=None):
    return _qualified_payroll_company_query("Employee Separation", user)


def salary_structure_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabSalary Structure`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    if not employee:
        return "1=0"
    return (
        "`tabSalary Structure`.`name` in ("
        "select distinct `tabSalary Slip`.`salary_structure` from `tabSalary Slip` "
        f"where `tabSalary Slip`.`employee` = {frappe.db.escape(employee)} "
        "and `tabSalary Slip`.`status` = 'Submitted')"
    )


def salary_component_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabSalary Component`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    if not employee:
        return "1=0"
    return (
        "`tabSalary Component`.`name` in ("
        "select distinct `tabSalary Detail`.`salary_component` "
        "from `tabSalary Detail` inner join `tabSalary Slip` "
        "on `tabSalary Slip`.`name` = `tabSalary Detail`.`parent` "
        "and `tabSalary Detail`.`parenttype` = 'Salary Slip' "
        f"where `tabSalary Slip`.`employee` = {frappe.db.escape(employee)} "
        "and `tabSalary Slip`.`status` = 'Submitted')"
    )


def employee_query(user=None):
    user = _user(user)
    table = "Employee" if employee_gateway.enabled() else "Employee HRO"
    if single_company():
        scope = f"`tab{table}`.`company` = {frappe.db.escape(single_company())}"
        if _is_administrator(user) or get_payroll_user_company(user):
            return scope
        return scope + f" AND `tab{table}`.`user_id` = {frappe.db.escape(user)}"
    if _is_administrator(user):
        return ""

    table = "Employee" if employee_gateway.enabled() else "Employee HRO"
    conditions = [f"`tab{table}`.`user_id` = {frappe.db.escape(user)}"]
    company = get_payroll_user_company(user)
    if company:
        conditions.append(f"`tab{table}`.`company` = {frappe.db.escape(company)}")
    return "(" + " OR ".join(conditions) + ")"


def transfer_query(user=None):
    return "1=0"


def profile_request_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = [f"`tabEmployee Profile Change Request`.`requested_by` = {frappe.db.escape(user)}"]
    company = get_user_company(user)
    if company and _is_hr_manager(user):
        conditions.append(f"`tabEmployee Profile Change Request`.`company` = {frappe.db.escape(company)}")
    return "(" + " OR ".join(conditions) + ")"


def _employee_for_user(user):
    return employee_gateway.get_value("Employee HRO", {"user_id": user}, "name")


def _attendance_employee_query(doctype, user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = []
    company = get_user_company(user)
    if company and _is_hr(user):
        conditions.append(f"`tab{doctype}`.`company` = {frappe.db.escape(company)}")
    employee = _employee_for_user(user)
    if employee:
        conditions.append(f"`tab{doctype}`.`employee` = {frappe.db.escape(employee)}")
    return "(" + " OR ".join(conditions) + ")" if conditions else "1=0"


def work_schedule_assignment_query(user=None):
    return _attendance_employee_query("Work Schedule Assignment", user)


def shift_assignment_query(user=None):
    return _attendance_employee_query("Shift Assignment", user)


def employee_checkin_query(user=None):
    return _attendance_employee_query("Employee Checkin", user)


def attendance_query(user=None):
    return _attendance_employee_query("Attendance", user)


def attendance_regularization_query(user=None):
    return _attendance_employee_query("Attendance Regularization", user)


def attendance_request_query(user=None):
    return _attendance_employee_query("Attendance Request", user)


def leave_policy_assignment_query(user=None):
    return _attendance_employee_query("Leave Policy Assignment", user)


def leave_allocation_query(user=None):
    return _attendance_employee_query("Leave Allocation", user)


def leave_application_query(user=None):
    base = _attendance_employee_query("Leave Application", user)
    current = frappe.db.escape(_user(user))
    company = get_accessible_company(_user(user))
    if not company:
        return base
    return f"(({base}) OR (`tabLeave Application`.company={frappe.db.escape(company)} AND `tabLeave Application`.custom_sr_approval_policy IS NOT NULL AND (`tabLeave Application`.custom_sr_policy_approver={current} OR `tabLeave Application`.custom_sr_policy_fallback={current})))" if base else base


def leave_ledger_entry_query(user=None):
    return _attendance_employee_query("Leave Ledger Entry", user)


def leave_balance_adjustment_query(user=None):
    return _attendance_employee_query("Leave Balance Adjustment", user)


def salary_structure_assignment_query(user=None):
    return _payroll_employee_query("Salary Structure Assignment", user)


def employee_payroll_profile_query(user=None):
    return _payroll_employee_query("Employee Payroll Profile", user)


def salary_slip_query(user=None):
    return _payroll_employee_query("Salary Slip", user)


def comp_off_request_query(user=None):
    return _attendance_employee_query("Holiday Work Request", user)


def comp_off_ledger_entry_query(user=None):
    return _attendance_employee_query("Comp Off Ledger Entry", user)


def _payroll_employee_query(doctype, user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = []
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        conditions.append(f"`tab{doctype}`.`company` = {frappe.db.escape(company)}")
    employee = _employee_for_user(user)
    if employee and doctype == "Salary Slip":
        # Match self-service document/print permissions. Payroll staff retain
        # their company-wide branch, including drafts and reversed slips.
        conditions.append(
            f"(`tab{doctype}`.`employee` = {frappe.db.escape(employee)} "
            f"AND `tab{doctype}`.`status` = 'Submitted')"
        )
    return "(" + " OR ".join(conditions) + ")" if conditions else "1=0"


def _can_delete_operational(user):
    """Current staff roles share draft operations; document guards still apply."""
    return is_admin(user) or "HR HRO" in frappe.get_roles(user)


def company_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if (not single_company() and ptype == "create"
            and (is_admin(user) or "System Manager" in frappe.get_roles(user))
            and not frappe.db.exists("Company")):
        return True
    if single_company() and (is_admin(user) or 'HR HRO' in frappe.get_roles(user)):
        return (doc.name == single_company() and ptype not in {"create", "delete"}
                and (ptype not in WRITE_PERMISSIONS or is_admin(user)))
    if _is_administrator(user):
        return True
    if ptype in WRITE_PERMISSIONS:
        return False
    company = get_accessible_company(user)
    if not company or doc.name != company:
        return False
    if _is_hr(user):
        return True
    return ptype == "select"


def company_scoped_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if single_company() and doc.get("company") != single_company():
        return False
    if _is_administrator(user):
        return True
    company = get_user_company(user)
    if not company or doc.company != company or not _is_hr(user):
        return False
    if ptype in WRITE_PERMISSIONS:
        return _is_hr_manager(user) and (ptype != "delete" or _can_delete_operational(user))
    return True


def department_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True
    if _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return ptype == "select" and doc.company == company
    employee = _employee_for_user(user)
    department = employee_gateway.get_value("Employee HRO", employee, "department") if employee else None
    return ptype == "select" and doc.name == department


def leave_type_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True
    if _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    company = get_employee_company(user)
    return bool(company and doc.company == company and ptype not in WRITE_PERMISSIONS)


def payroll_company_scoped_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True
    company = get_payroll_user_company(user)
    if not company or doc.company != company or not _is_payroll_user(user):
        return False
    if ptype in WRITE_PERMISSIONS:
        return _is_payroll_manager(user) and (ptype != "delete" or _can_delete_operational(user))
    return True


def salary_structure_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True
    if _is_payroll_user(user):
        return payroll_company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    return bool(
        ptype == "select"
        and employee
        and employee_gateway.exists(
            "Salary Slip",
            {
                "employee": employee,
                "salary_structure": doc.name,
                "status": "Submitted",
            },
        )
    )


def salary_component_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True
    if _is_payroll_user(user):
        return payroll_company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    if ptype != "select" or not employee:
        return False
    return bool(
        frappe.db.sql(
            """
            select 1
            from `tabSalary Detail` component
            inner join `tabSalary Slip` slip on slip.name = component.parent
            where component.parenttype = 'Salary Slip'
              and component.salary_component = %s
              and slip.employee = %s
              and slip.status = 'Submitted'
            limit 1
            """,
            (doc.name, employee),
        )
    )


def employee_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if single_company() and doc.company and doc.company != single_company():
        return False
    if _is_administrator(user):
        return True

    if ptype == "select" and _is_payroll_user(user):
        return bool(doc.company == get_payroll_user_company(user))

    company = get_user_company(user)
    if company and _is_hr(user) and doc.company == company:
        return ptype != "delete" or _can_delete_operational(user)

    if doc.user_id == user:
        return ptype not in WRITE_PERMISSIONS
    return False


def transfer_has_permission(doc, user=None, ptype=None, debug=False):
    return False


def profile_request_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True

    company = get_user_company(user)
    if company and _is_hr_manager(user) and doc.company == company:
        return ptype != "delete" or _can_delete_operational(user)

    if ptype == "create" and doc.employee:
        employee_user = employee_gateway.get_value("Employee HRO", doc.employee, "user_id")
        return employee_user == user

    if doc.requested_by != user:
        return False
    if ptype == "delete":
        return doc.status == "Draft"
    if ptype in {"write", "create"}:
        return doc.status == "Draft"
    return ptype not in {"submit", "cancel", "amend"}


def _attendance_employee_has_permission(doc, user=None, ptype=None):
    user = _user(user)
    if _is_administrator(user):
        return True

    company = get_user_company(user)
    if company and _is_hr(user) and doc.company == company:
        return ptype != "delete" or _can_delete_operational(user)

    employee = _employee_for_user(user)
    if not employee or doc.employee != employee:
        return False
    if doc.doctype in {
        "Work Schedule Assignment",
        "Shift Assignment",
        "Attendance",
        "Leave Policy Assignment",
        "Leave Allocation",
        "Leave Ledger Entry",
        "Comp Off Ledger Entry",
    }:
        return ptype == "read"
    if doc.doctype == "Employee Checkin":
        return ptype in {"read", "create"}
    if doc.doctype in {
        "Attendance Regularization",
        "Attendance Request",
        "Leave Application",
        "Holiday Work Request",
    }:
        if ptype == "read":
            return True
        if ptype in {"create", "write"}:
            return doc.status == "Draft" and doc.requested_by in {None, "", user}
    return False


def work_schedule_assignment_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def shift_assignment_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def employee_checkin_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def attendance_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def attendance_regularization_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def attendance_request_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def leave_policy_assignment_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def leave_allocation_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def leave_application_has_permission(doc, user=None, ptype=None, debug=False):
    if ptype == 'read':
        from sr_hrms.services.policy_approvals import is_routed_reviewer
        if is_routed_reviewer(doc, user):
            return True
    return _attendance_employee_has_permission(doc, user, ptype)


def leave_ledger_entry_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def leave_balance_adjustment_has_permission(doc, user=None, ptype=None, debug=False):
    return company_scoped_has_permission(doc, user, ptype, debug)


def salary_structure_assignment_has_permission(doc, user=None, ptype=None, debug=False):
    return payroll_company_scoped_has_permission(doc, user, ptype, debug)


def employee_payroll_profile_has_permission(doc, user=None, ptype=None, debug=False):
    return payroll_company_scoped_has_permission(doc, user, ptype, debug)


def salary_slip_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True

    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user) and doc.company == company:
        if ptype in WRITE_PERMISSIONS:
            return _is_payroll_manager(user) and (ptype != "delete" or _can_delete_operational(user))
        return True

    employee = _employee_for_user(user)
    if employee and doc.employee == employee:
        return ptype in {"read", "print"} and doc.status == "Submitted"
    return False


def comp_off_request_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def comp_off_ledger_entry_has_permission(doc, user=None, ptype=None, debug=False):
    return _attendance_employee_has_permission(doc, user, ptype)


def validate_company_user_permission(doc, method=None):
    if doc.allow != "Company" or not doc.user or doc.user == "Administrator":
        return
    if not (_is_hr(doc.user) or _is_payroll_user(doc.user)):
        return

    filters = {"user": doc.user, "allow": "Company", "name": ["!=", doc.name or ""]}
    if employee_gateway.exists("User Permission", filters):
        frappe.throw(
            "HR HRO and payroll users can be assigned to exactly one Company. Remove the existing "
            "Company User Permission first."
        )


def validate_hrms_share(doc, method=None):
    protected = doc.share_doctype in PROTECTED_DOCTYPES
    if doc.share_doctype == "File" and doc.share_name:
        attached_to_doctype = employee_gateway.get_value("File", doc.share_name, "attached_to_doctype")
        protected = attached_to_doctype in PROTECTED_DOCTYPES
    if protected:
        frappe.throw("SR HRMS records cannot be shared. Access is controlled by user type and employee ownership.")
