from __future__ import annotations

import frappe
from sr_hrms.single_company import company as single_company, effective_roles, is_admin

HR_ROLES = {"HR Manager HRO", "HR User HRO"}
PAYROLL_MANAGER_ROLES = {"HR Manager HRO", "Accounts Manager HRO"}
PAYROLL_ROLES = PAYROLL_MANAGER_ROLES | {"HR User HRO", "Accounts User HRO"}
WRITE_PERMISSIONS = {"create", "write", "delete", "submit", "cancel", "amend"}
PROTECTED_DOCTYPES = {
    "HR Policy Settings HRO",
    "Leave Monthly Settlement HRO",
    "Company HRO",
    "Department HRO",
    "Designation HRO",
    "Work Location HRO",
    "Employment Type HRO",
    "Employee Grade HRO",
    "Employee HRO",
    "Employee Address HRO",
    "Employee Emergency Contact HRO",
    "Employee Dependent HRO",
    "Employee Education HRO",
    "Employee Previous Experience HRO",
    "Employee Document HRO",
    "Employee Company History HRO",
    "Employee Company Transfer HRO",
    "Employee Profile Change Request HRO",
    "Attendance Policy HRO",
    "Work Schedule HRO",
    "Work Schedule Day HRO",
    "Work Schedule Assignment HRO",
    "Shift Type HRO",
    "Shift Assignment HRO",
    "Holiday List HRO",
    "Holiday HRO",
    "Employee Checkin HRO",
    "Attendance HRO",
    "Attendance Regularization HRO",
    "Attendance Request HRO",
    "Attendance Period HRO",
    "Attendance Processing Log HRO",
    "Attendance Processing Error HRO",
    "Attendance Device HRO",
    "Employee Biometric Mapping HRO",
    "Device Sync Log HRO",
    "Device Sync Error HRO",
    "Leave Type HRO",
    "Leave Policy HRO",
    "Leave Policy Detail HRO",
    "Leave Period HRO",
    "Leave Policy Assignment HRO",
    "Leave Allocation HRO",
    "Leave Accrual HRO",
    "Employee Exit HRO",
    "Exit Clearance Task HRO",
    "Exit Settlement Item HRO",
    "Leave Application HRO",
    "Leave Ledger Entry HRO",
    "Leave Balance Adjustment HRO",
    "Salary Component HRO",
    "Salary Structure HRO",
    "Salary Structure Component HRO",
    "Salary Structure Assignment HRO",
    "Employee Payroll Profile HRO",
    "Company Payroll Settings HRO",
    "Payroll Rule HRO",
    "Payroll Rule Parameter HRO",
    "Payroll Rule Slab HRO",
    "Payroll Variable Input HRO",
    "Payroll Tax Declaration HRO",
    "Salary Assignment Override HRO",
    "Payroll Period HRO",
    "Payroll Entry HRO",
    "Payroll Employee Detail HRO",
    "Salary Slip HRO",
    "Salary Slip Component HRO",
    "Comp Off Request HRO",
    "Comp Off Ledger Entry HRO",
}


def _user(user=None):
    return user or frappe.session.user


def _is_administrator(user):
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

    companies = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company HRO"},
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
    return frappe.db.get_value("Employee HRO", {"user_id": user, "status": "Active"}, "company")


def get_payroll_user_company(user=None):
    """Return the sole assigned company for HR HRO or Accounts payroll users."""
    user = _user(user)
    if single_company():
        return single_company() if _is_payroll_user(user) or _is_administrator(user) else None
    if _is_administrator(user):
        return None
    if not _is_payroll_user(user):
        return None

    companies = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company HRO"},
        pluck="for_value",
        distinct=True,
        limit_page_length=2,
    )
    return companies[0] if len(companies) == 1 else None


def get_accessible_company(user=None):
    """Return the one Company HRO a user may reference in Link fields."""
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
    if _is_administrator(user):
        return ""
    company = get_user_company(user)
    if not company:
        return "1=0"
    return f"`tab{doctype}`.`{company_field}` = {frappe.db.escape(company)}"


def company_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_accessible_company(user)
    if not company:
        return "1=0"
    return f"`tabCompany HRO`.`name` = {frappe.db.escape(company)}"


def company_scoped_query(user=None, doctype=None):
    # Frappe supplies the DocType for both the base query and linked-title
    # joins. Qualifying it also lets Frappe substitute the JOIN table alias.
    if not doctype:
        return "1=0"
    if doctype not in frappe.get_hooks("permission_query_conditions"):
        return "1=0"
    return _company_condition(doctype, "company", user)


def shift_type_query(user=None, doctype=None):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return _company_condition('Shift Type HRO', 'company', user)
    employee = _employee_for_user(user)
    company = get_employee_company(user)
    if not employee or not company:
        return '1=0'
    return (f"`tabShift Type HRO`.`company` = {frappe.db.escape(company)} AND "
            f"`tabShift Type HRO`.`name` IN (SELECT shift_type FROM `tabShift Assignment HRO` "
            f"WHERE employee = {frappe.db.escape(employee)} AND company = {frappe.db.escape(company)})")


def work_schedule_query(user=None, doctype=None):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return _company_condition('Work Schedule HRO', 'company', user)
    employee = _employee_for_user(user)
    company = get_employee_company(user)
    if not employee or not company:
        return '1=0'
    return (f"`tabWork Schedule HRO`.`company` = {frappe.db.escape(company)} AND "
            f"`tabWork Schedule HRO`.`name` IN (SELECT work_schedule FROM `tabWork Schedule Assignment HRO` "
            f"WHERE employee = {frappe.db.escape(employee)} AND company = {frappe.db.escape(company)})")


def work_schedule_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    return bool(ptype in {'read', 'select'} and employee and doc.company == get_employee_company(user)
                and frappe.db.exists('Work Schedule Assignment HRO', {'employee':employee, 'company':doc.company, 'work_schedule':doc.name}))


def shift_type_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user) or _is_hr(user):
        return company_scoped_has_permission(doc, user, ptype, debug)
    employee = _employee_for_user(user)
    return bool(ptype in {'read', 'select'} and employee and doc.company == get_employee_company(user)
                and frappe.db.exists('Shift Assignment HRO', {'employee':employee, 'company':doc.company, 'shift_type':doc.name}))


def device_sync_log_query(user=None):
    """Qualify Company HRO because list views join Attendance Device HRO, which also has Company HRO."""
    return _company_condition("Device Sync Log HRO", "company", user)


def attendance_device_query(user=None):
    """Use a qualified condition when Attendance Device HRO is joined into another list."""
    return _company_condition("Attendance Device HRO", "company", user)


def department_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabDepartment HRO`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    department = frappe.db.get_value("Employee HRO", employee, "department") if employee else None
    if not department:
        return "1=0"
    return f"`tabDepartment HRO`.`name` = {frappe.db.escape(department)}"


def designation_query(user=None):
    return _qualified_payroll_company_query("Designation HRO", user)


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
    return f"`tabLeave Type HRO`.`company` = {frappe.db.escape(company)}"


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
    return _qualified_payroll_company_query("Company Payroll Settings HRO", user)


def payroll_rule_query(user=None):
    return _qualified_payroll_company_query("Payroll Rule HRO", user)


def payroll_variable_input_query(user=None):
    return _qualified_payroll_company_query("Payroll Variable Input HRO", user)


def payroll_tax_declaration_query(user=None):
    return _qualified_payroll_company_query("Payroll Tax Declaration HRO", user)


def payroll_period_query(user=None):
    return _qualified_payroll_company_query("Payroll Period HRO", user)


def payroll_entry_query(user=None):
    return _qualified_payroll_company_query("Payroll Entry HRO", user)


def employee_exit_query(user=None):
    return _qualified_payroll_company_query("Employee Exit HRO", user)


def salary_structure_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabSalary Structure HRO`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    if not employee:
        return "1=0"
    return (
        "`tabSalary Structure HRO`.`name` in ("
        "select distinct `tabSalary Slip HRO`.`salary_structure` from `tabSalary Slip HRO` "
        f"where `tabSalary Slip HRO`.`employee` = {frappe.db.escape(employee)} "
        "and `tabSalary Slip HRO`.`status` = 'Submitted')"
    )


def salary_component_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        return f"`tabSalary Component HRO`.`company` = {frappe.db.escape(company)}"
    employee = _employee_for_user(user)
    if not employee:
        return "1=0"
    return (
        "`tabSalary Component HRO`.`name` in ("
        "select distinct `tabSalary Slip Component HRO`.`salary_component` "
        "from `tabSalary Slip Component HRO` inner join `tabSalary Slip HRO` "
        "on `tabSalary Slip HRO`.`name` = `tabSalary Slip Component HRO`.`parent` "
        "and `tabSalary Slip Component HRO`.`parenttype` = 'Salary Slip HRO' "
        f"where `tabSalary Slip HRO`.`employee` = {frappe.db.escape(employee)} "
        "and `tabSalary Slip HRO`.`status` = 'Submitted')"
    )


def employee_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = [f"`tabEmployee HRO`.`user_id` = {frappe.db.escape(user)}"]
    company = get_payroll_user_company(user)
    if company:
        conditions.append(f"`tabEmployee HRO`.`company` = {frappe.db.escape(company)}")
    return "(" + " OR ".join(conditions) + ")"


def transfer_query(user=None):
    if single_company():
        return "1=0"
    user = _user(user)
    if _is_administrator(user):
        return ""
    company = get_user_company(user)
    if not company or not _is_hr_manager(user):
        return "1=0"
    escaped = frappe.db.escape(company)
    return (
        f"(`tabEmployee Company HRO Transfer`.`source_company` = {escaped} "
        f"OR `tabEmployee Company HRO Transfer`.`destination_company` = {escaped})"
    )


def profile_request_query(user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = [f"`tabEmployee Profile Change Request HRO`.`requested_by` = {frappe.db.escape(user)}"]
    company = get_user_company(user)
    if company and _is_hr_manager(user):
        conditions.append(f"`tabEmployee Profile Change Request HRO`.`company` = {frappe.db.escape(company)}")
    return "(" + " OR ".join(conditions) + ")"


def _employee_for_user(user):
    return frappe.db.get_value("Employee HRO", {"user_id": user}, "name")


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
    return _attendance_employee_query("Work Schedule Assignment HRO", user)


def shift_assignment_query(user=None):
    return _attendance_employee_query("Shift Assignment HRO", user)


def employee_checkin_query(user=None):
    return _attendance_employee_query("Employee Checkin HRO", user)


def attendance_query(user=None):
    return _attendance_employee_query("Attendance HRO", user)


def attendance_regularization_query(user=None):
    return _attendance_employee_query("Attendance Regularization HRO", user)


def attendance_request_query(user=None):
    return _attendance_employee_query("Attendance Request HRO", user)


def leave_policy_assignment_query(user=None):
    return _attendance_employee_query("Leave Policy Assignment HRO", user)


def leave_allocation_query(user=None):
    return _attendance_employee_query("Leave Allocation HRO", user)


def leave_application_query(user=None):
    return _attendance_employee_query("Leave Application HRO", user)


def leave_ledger_entry_query(user=None):
    return _attendance_employee_query("Leave Ledger Entry HRO", user)


def leave_balance_adjustment_query(user=None):
    return _attendance_employee_query("Leave Balance Adjustment HRO", user)


def salary_structure_assignment_query(user=None):
    return _payroll_employee_query("Salary Structure Assignment HRO", user)


def employee_payroll_profile_query(user=None):
    return _payroll_employee_query("Employee Payroll Profile HRO", user)


def salary_slip_query(user=None):
    return _payroll_employee_query("Salary Slip HRO", user)


def comp_off_request_query(user=None):
    return _attendance_employee_query("Comp Off Request HRO", user)


def comp_off_ledger_entry_query(user=None):
    return _attendance_employee_query("Comp Off Ledger Entry HRO", user)


def _payroll_employee_query(doctype, user=None):
    user = _user(user)
    if _is_administrator(user):
        return ""

    conditions = []
    company = get_payroll_user_company(user)
    if company and _is_payroll_user(user):
        conditions.append(f"`tab{doctype}`.`company` = {frappe.db.escape(company)}")
    employee = _employee_for_user(user)
    if employee and doctype == "Salary Slip HRO":
        # Match self-service document/print permissions. Payroll staff retain
        # their company-wide branch, including drafts and reversed slips.
        conditions.append(
            f"(`tab{doctype}`.`employee` = {frappe.db.escape(employee)} "
            f"AND `tab{doctype}`.`status` = 'Submitted')"
        )
    return "(" + " OR ".join(conditions) + ")" if conditions else "1=0"


def company_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if single_company() and is_admin(user):
        return doc.name == single_company() and ptype not in {"create", "delete"}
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
    if _is_administrator(user):
        return True
    company = get_user_company(user)
    if not company or doc.company != company or not _is_hr(user):
        return False
    if ptype in WRITE_PERMISSIONS:
        return _is_hr_manager(user) and ptype != "delete"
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
    department = frappe.db.get_value("Employee HRO", employee, "department") if employee else None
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
        return _is_payroll_manager(user) and ptype != "delete"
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
        and frappe.db.exists(
            "Salary Slip HRO",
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
            from `tabSalary Slip Component HRO` component
            inner join `tabSalary Slip HRO` slip on slip.name = component.parent
            where component.parenttype = 'Salary Slip HRO'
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
    if _is_administrator(user):
        return True

    if ptype == "select" and _is_payroll_user(user):
        return bool(doc.company == get_payroll_user_company(user))

    company = get_user_company(user)
    if company and _is_hr(user) and doc.company == company:
        return ptype != "delete"

    if doc.user_id == user:
        return ptype not in WRITE_PERMISSIONS
    return False


def transfer_has_permission(doc, user=None, ptype=None, debug=False):
    if single_company():
        return False
    user = _user(user)
    if _is_administrator(user):
        return True
    company = get_user_company(user)
    if not company or not _is_hr_manager(user):
        return False
    if ptype == "delete":
        return False
    if ptype == "create" and not doc.source_company and doc.employee:
        source_company = frappe.db.get_value("Employee HRO", doc.employee, "company")
        return company == source_company
    return company in (doc.source_company, doc.destination_company)


def profile_request_has_permission(doc, user=None, ptype=None, debug=False):
    user = _user(user)
    if _is_administrator(user):
        return True

    company = get_user_company(user)
    if company and _is_hr_manager(user) and doc.company == company:
        return ptype != "delete"

    if ptype == "create" and doc.employee:
        employee_user = frappe.db.get_value("Employee HRO", doc.employee, "user_id")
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
        return ptype != "delete"

    employee = _employee_for_user(user)
    if not employee or doc.employee != employee:
        return False
    if doc.doctype in {
        "Work Schedule Assignment HRO",
        "Shift Assignment HRO",
        "Attendance HRO",
        "Leave Policy Assignment HRO",
        "Leave Allocation HRO",
        "Leave Ledger Entry HRO",
        "Comp Off Ledger Entry HRO",
    }:
        return ptype == "read"
    if doc.doctype == "Employee Checkin HRO":
        return ptype in {"read", "create"}
    if doc.doctype in {
        "Attendance Regularization HRO",
        "Attendance Request HRO",
        "Leave Application HRO",
        "Comp Off Request HRO",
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
            return _is_payroll_manager(user) and (ptype != "delete" or is_admin(user))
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
    if doc.allow != "Company HRO" or not doc.user or doc.user == "Administrator":
        return
    if not (_is_hr(doc.user) or _is_payroll_user(doc.user)):
        return

    filters = {"user": doc.user, "allow": "Company HRO", "name": ["!=", doc.name or ""]}
    if frappe.db.exists("User Permission", filters):
        frappe.throw(
            "HR HRO and payroll users can be assigned to exactly one Company HRO. Remove the existing "
            "Company HRO User Permission first."
        )


def validate_hrms_share(doc, method=None):
    protected = doc.share_doctype in PROTECTED_DOCTYPES
    if doc.share_doctype == "File" and doc.share_name:
        attached_to_doctype = frappe.db.get_value("File", doc.share_name, "attached_to_doctype")
        protected = attached_to_doctype in PROTECTED_DOCTYPES
    if protected:
        frappe.throw("SR HRMS records cannot be shared. Access is controlled by user type and employee ownership.")
