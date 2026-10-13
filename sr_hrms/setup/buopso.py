from __future__ import annotations

import frappe
from frappe.utils import (
    add_days,
    add_months,
    add_years,
    get_first_day,
    get_last_day,
    getdate,
    now_datetime,
    today,
)

from sr_hrms.setup.india_payroll import create_india_payroll_template

COMPANY = "Buopso Private Limited"
TEMPORARY_PASSWORD = "Buopso@123"
OLD_DEMO_COMPANIES = {
    "Acme Digital Services India Pvt Ltd",
    "Nimbus Product Labs India Pvt Ltd",
}
OLD_DEMO_USERS = {
    "asha.manager@example.com",
    "kavya.employee@example.com",
    "neha.manager@example.com",
    "rohan.employee@example.com",
    "vivek.hr@example.com",
}


def reset_and_create_buopso():
    """Replace known demo/test data with the requested Buopso payroll scenario."""
    frappe.set_user("Administrator")
    removed = _remove_known_dummy_data()
    company = _create_company()
    masters = _create_masters(company.name)
    users = _create_users(company.name)
    leave_types = _create_leave_types(company.name)
    employees = _create_employees(company.name, masters, users)
    _create_attendance_setup(company.name, employees)
    payroll = _create_payroll_setup(company.name, employees)
    frappe.db.commit()
    return {
        "removed": removed,
        "company": company.name,
        "leave_types": leave_types,
        "users": users,
        "employees": {key: employee.name for key, employee in employees.items()},
        "payroll_entry": payroll.name,
        "payroll_status": payroll.status,
        "total_employees": payroll.total_employees,
        "total_gross_pay": payroll.total_gross_pay,
        "total_deductions": payroll.total_deductions,
        "total_net_pay": payroll.total_net_pay,
        "salary_slips": frappe.get_all(
            "Salary Slip HRO",
            filters={"payroll_entry": payroll.name},
            fields=[
                "name",
                "employee_name",
                "monthly_gross",
                "gross_pay",
                "total_deduction",
                "net_pay",
                "employer_contribution_total",
                "total_ctc",
            ],
            order_by="employee_name asc",
        ),
    }


def _remove_known_dummy_data():
    companies = set(OLD_DEMO_COMPANIES)
    companies.update(
        frappe.get_all(
            "Company HRO",
            filters={"name": ["like", "Test %"]},
            pluck="name",
            limit_page_length=0,
        )
    )
    if frappe.db.exists("Company HRO", COMPANY):
        companies.add(COMPANY)
    existing_companies = {name for name in companies if frappe.db.exists("Company HRO", name)}
    removed = {"companies": sorted(existing_companies), "documents": 0, "users": []}

    employee_names = (
        frappe.get_all(
            "Employee HRO",
            filters={"company": ["in", list(existing_companies)]},
            pluck="name",
            limit_page_length=0,
        )
        if existing_companies
        else []
    )
    for employee in employee_names:
        for file_name in frappe.get_all(
            "File",
            filters={"attached_to_doctype": "Employee HRO", "attached_to_name": employee},
            pluck="name",
            limit_page_length=0,
        ):
            frappe.delete_doc("File", file_name, ignore_permissions=True, force=True)

    priority = [
        "Salary Slip HRO",
        "Payroll Entry HRO",
        "Payroll Variable Input HRO",
        "Payroll Tax Declaration HRO",
        "Payroll Rule HRO",
        "Salary Structure Assignment HRO",
        "Employee Payroll Profile HRO",
        "Salary Structure HRO",
        "Salary Component HRO",
        "Comp Off Request HRO",
        "Comp Off Ledger Entry HRO",
        "Leave Application HRO",
        "Leave Allocation HRO",
        "Leave Ledger Entry HRO",
        "Leave Policy Assignment HRO",
        "Attendance Regularization HRO",
        "Attendance Request HRO",
        "Attendance HRO",
        "Employee Checkin HRO",
        "Attendance Period HRO",
        "Attendance Processing Log HRO",
        "Work Schedule Assignment HRO",
        "Shift Assignment HRO",
        "Employee Profile Change Request HRO",
        "Employee HRO",
    ]
    parent_doctypes = _company_parent_doctypes()
    for doctype in priority + sorted(parent_doctypes - set(priority)):
        if doctype not in parent_doctypes or not existing_companies:
            continue
        meta = frappe.get_meta(doctype)
        if not meta.has_field("company"):
            continue
        names = frappe.get_all(
            doctype,
            filters={"company": ["in", list(existing_companies)]},
            pluck="name",
            order_by="lft desc" if doctype == "Department HRO" else "creation desc",
            limit_page_length=0,
        )
        for name in names:
            frappe.delete_doc(
                doctype,
                name,
                ignore_permissions=True,
                force=True,
                delete_permanently=True,
            )
            removed["documents"] += 1

    if existing_companies:
        for fieldname in ("source_company", "destination_company"):
            names = frappe.get_all(
                "Employee Company Transfer HRO",
                filters={fieldname: ["in", list(existing_companies)]},
                pluck="name",
                limit_page_length=0,
            )
            for name in names:
                if frappe.db.exists("Employee Company Transfer HRO", name):
                    frappe.delete_doc(
                        "Employee Company Transfer HRO",
                        name,
                        ignore_permissions=True,
                        force=True,
                        delete_permanently=True,
                    )
                    removed["documents"] += 1
        frappe.db.delete(
            "User Permission",
            {"allow": "Company HRO", "for_value": ["in", list(existing_companies)]},
        )
        for company in existing_companies:
            frappe.delete_doc(
                "Company HRO",
                company,
                ignore_permissions=True,
                force=True,
                delete_permanently=True,
            )

    users = set(OLD_DEMO_USERS)
    users.update(
        frappe.get_all(
            "User",
            filters={"name": ["like", "hrms-%@example.com"]},
            pluck="name",
            limit_page_length=0,
        )
    )
    users.update({"amandeep@buopso.com", "vishal@buopso.com"})
    # Removing a User does not invalidate every existing browser session.  An
    # orphaned session then fails during request boot with "User ... not found".
    # Log the demo users out before deleting their records.
    frappe.db.delete("Sessions", {"user": ["in", list(users)]})
    for user in sorted(users):
        if frappe.db.exists("User", user):
            frappe.delete_doc("User", user, ignore_permissions=True, force=True, delete_permanently=True)
            removed["users"].append(user)
    return removed


def _company_parent_doctypes():
    names = frappe.get_all(
        "DocType",
        filters={"module": "SR HRMS", "istable": 0, "issingle": 0},
        pluck="name",
        limit_page_length=0,
    )
    return set(names) - {"Company HRO", "User"}


def _create_company():
    return _insert(
        "Company HRO",
        company_name=COMPANY,
        legal_name=COMPANY,
        abbreviation="BUOPSO",
        country="India",
        default_currency="INR",
        email="hr@buopso.com",
    )


def _create_masters(company):
    return frappe._dict(
        operations=_insert("Department HRO", department_name="Operations", company=company).name,
        designation=_insert("Designation HRO", designation_name="Team Member", company=company).name,
        employment_type=_insert("Employment Type HRO", employment_type_name="Full Time", company=company).name,
        location=_insert(
            "Work Location HRO",
            location_name="Buopso Office",
            location_type="Office",
            company=company,
        ).name,
        grade=_insert("Employee Grade HRO", grade_name="Staff", rank=1, company=company).name,
    )


def _create_users(company):
    harsh = frappe.get_doc("User", "harsh.agnihotri@buopso.com")
    harsh.add_roles("Employee HRO")
    amandeep = _new_user("amandeep@buopso.com", "Amandeep", "Employee HRO")
    vishal = _new_user("vishal@buopso.com", "Vishal", "HR Manager HRO")
    _insert(
        "User Permission",
        user=vishal.name,
        allow="Company HRO",
        for_value=company,
        apply_to_all_doctypes=1,
    )
    frappe.defaults.set_user_default("Company HRO", company, vishal.name)
    return {
        "amandeep": amandeep.name,
        "harsh": harsh.name,
        "vishal": vishal.name,
        "temporary_password_for_new_users": TEMPORARY_PASSWORD,
    }


def _create_leave_types(company):
    definitions = (
        {
            "leave_type_name": "Casual Leave",
            "paid_leave": 1,
            "allow_half_day": 1,
            "max_continuous_days": 3,
            "description": "Paid leave for short personal requirements.",
        },
        {
            "leave_type_name": "Sick Leave",
            "paid_leave": 1,
            "allow_half_day": 1,
            "description": "Paid leave for illness or medical recovery.",
        },
        {
            "leave_type_name": "Earned Leave",
            "paid_leave": 1,
            "allow_half_day": 1,
            "carry_forward": 1,
            "encashable": 1,
            "description": "Accrued paid leave; allocation is configured separately.",
        },
        {
            "leave_type_name": "Leave Without Pay",
            "is_leave_without_pay": 1,
            "paid_leave": 0,
            "allow_half_day": 1,
            "description": "Unpaid leave that reduces payroll payable days.",
        },
    )
    leave_types = []
    for definition in definitions:
        existing = frappe.db.get_value(
            "Leave Type HRO",
            {"company": company, "leave_type_name": definition["leave_type_name"]},
            "name",
        )
        leave_types.append(existing or _insert("Leave Type HRO", company=company, **definition).name)
    return leave_types


def ensure_buopso_leave_setup():
    """Create the Buopso leave masters and company default without resetting other data."""
    frappe.set_user("Administrator")
    if not frappe.db.exists("Company HRO", COMPANY):
        frappe.throw(f"Company HRO {COMPANY} does not exist.")
    for user in ("vishal@buopso.com",):
        if frappe.db.exists("User", user):
            frappe.defaults.set_user_default("Company HRO", COMPANY, user)
    _create_leave_types(COMPANY)
    frappe.db.commit()
    return frappe.get_all(
        "Leave Type HRO",
        filters={"company": COMPANY, "disabled": 0},
        fields=["name", "leave_type_name", "paid_leave", "is_leave_without_pay"],
        order_by="leave_type_name asc",
        limit_page_length=0,
    )


def _new_user(email, first_name, role):
    user = _insert(
        "User",
        email=email,
        first_name=first_name,
        enabled=1,
        send_welcome_email=0,
        user_type="System User",
        new_password=TEMPORARY_PASSWORD,
    )
    user.add_roles(role)
    return user


def _create_employees(company, masters, users):
    joining_date = get_first_day(add_months(today(), -5))
    definitions = {
        "amandeep": ("EMP-001", "Amandeep", users["amandeep"]),
        "harsh": ("EMP-002", "Harsh", users["harsh"]),
    }
    employees = {}
    for key, (employee_code, first_name, user_id) in definitions.items():
        employees[key] = _insert(
            "Employee HRO",
            employee_code=employee_code,
            company=company,
            status="Active",
            first_name=first_name,
            date_of_birth=add_years(today(), -28),
            gender="Prefer not to say",
            user_id=user_id,
            department=masters.operations,
            designation=masters.designation,
            work_location=masters.location,
            employee_grade=masters.grade,
            employment_type=masters.employment_type,
            original_joining_date=joining_date,
            current_company_joining_date=joining_date,
        )
    return employees


def _create_attendance_setup(company, employees):
    policy = _insert(
        "Attendance Policy HRO",
        policy_name="Buopso Attendance Policy HRO",
        company=company,
        minimum_hours_present=8,
        minimum_hours_half_day=4,
    )
    shift = _insert(
        "Shift Type HRO",
        shift_name="Buopso General Shift",
        company=company,
        attendance_policy=policy.name,
        start_time="09:00:00",
        end_time="18:00:00",
    )
    working_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
    schedule = _insert(
        "Work Schedule HRO",
        schedule_name="Buopso Monday to Friday",
        company=company,
        schedule_type="Weekly",
        cycle_length_weeks=1,
        default_shift_type=shift.name,
        schedule_days=[
            {
                "cycle_week_number": 1,
                "day_of_week": day,
                "is_working_day": int(day in working_days),
                "shift_type": shift.name if day in working_days else None,
                "expected_working_hours": 8 if day in working_days else 0,
            }
            for day in (
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            )
        ],
    )
    joining_date = get_first_day(add_months(today(), -5))
    for employee in employees.values():
        _insert(
            "Work Schedule Assignment HRO",
            employee=employee.name,
            work_schedule=schedule.name,
            from_date=joining_date,
            status="Active",
        )


def _create_payroll_setup(company, employees):
    payroll_start = get_first_day(add_months(today(), -1))
    payroll_end = get_last_day(payroll_start)
    financial_year_start = getdate(
        f"{payroll_start.year if payroll_start.month >= 4 else payroll_start.year - 1}-04-01"
    )
    financial_year_end = getdate(f"{financial_year_start.year + 1}-03-31")
    _insert(
        "Company Payroll Settings HRO",
        company=company,
        company_state="India",
        salary_basis="Monthly Gross",
        proration_basis="Calendar Days",
        rounding_method="Half Up",
        decimal_precision=2,
        maker_checker_required=1,
        configurable_engine_enabled=1,
        remarks="Requested clean Buopso payroll setup.",
    )
    template = create_india_payroll_template(company, financial_year_start)
    for rule_name in template["rules"]:
        rule = frappe.get_doc("Payroll Rule HRO", rule_name)
        rule.submit_for_approval()
        rule.approve()

    joining_date = get_first_day(add_months(today(), -5))
    for key, employee in employees.items():
        salary = 40000 if key == "amandeep" else 30000
        assignment = _insert(
            "Salary Structure Assignment HRO",
            employee=employee.name,
            salary_structure=template["salary_structure"],
            salary_basis="Monthly Gross",
            monthly_gross=salary,
            from_date=joining_date,
            pf_override_method="Percentage of Gross" if key == "harsh" else "Company Rule",
            pf_override_rate=12 if key == "harsh" else 0,
            pf_override_wage_limit=0,
            tds_override_method="Automatic",
            change_reason=f"Initial Buopso salary: INR {salary} monthly gross.",
        )
        assignment.submit_for_approval()
        assignment.approve()
        declaration = _insert(
            "Payroll Tax Declaration HRO",
            employee=employee.name,
            financial_year_start=financial_year_start,
            financial_year_end=financial_year_end,
            tax_regime="New",
            change_reason="Initial declaration with no additional declared amounts.",
        )
        declaration.submit_for_approval()
        declaration.approve()

    current = getdate(payroll_start)
    while current <= getdate(payroll_end):
        if current.strftime("%A") in {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}:
            for employee in employees.values():
                _insert(
                    "Attendance HRO",
                    employee=employee.name,
                    attendance_date=current,
                    attendance_status="Present",
                    source="Manual",
                    processing_status="Processed",
                )
        current = add_days(current, 1)

    attendance_period = _insert(
        "Attendance Period HRO",
        company=company,
        period_name=f"Buopso Attendance HRO {payroll_start.strftime('%B %Y')}",
        from_date=payroll_start,
        to_date=payroll_end,
    )
    _insert(
        "Attendance Processing Log HRO",
        company=company,
        from_date=payroll_start,
        to_date=payroll_end,
        trigger_type="Manual",
        status="Completed",
        started_on=now_datetime(),
        completed_on=now_datetime(),
    )
    attendance_period.close_period()
    payroll_period = _insert(
        "Payroll Period HRO",
        company=company,
        period_name=f"Buopso FY {financial_year_start.year}-{financial_year_end.year}",
        from_date=financial_year_start,
        to_date=financial_year_end,
    )
    payroll = _insert(
        "Payroll Entry HRO",
        company=company,
        payroll_period=payroll_period.name,
        payroll_type="Regular",
        start_date=payroll_start,
        end_date=payroll_end,
        payment_date=today(),
    )
    payroll.generate_salary_slips()
    payroll.mark_reviewed("Verified full attendance and requested monthly salaries.")
    payroll.approve_payroll()
    payroll.submit_payroll()
    return payroll.reload()


def configure_harsh_pf_from_current_month():
    """Create an approved revision: Harsh PF is 12% of gross (INR 3,600 on INR 30,000)."""
    frappe.set_user("Administrator")
    employee = frappe.db.get_value(
        "Employee HRO",
        {"company": COMPANY, "user_id": "harsh.agnihotri@buopso.com"},
        "name",
    )
    if not employee:
        frappe.throw("Harsh employee record was not found.")
    effective_from = get_first_day(today())
    existing = frappe.db.get_value(
        "Salary Structure Assignment HRO",
        {"employee": employee, "from_date": effective_from},
        "name",
    )
    if existing:
        return frappe.get_doc("Salary Structure Assignment HRO", existing).as_dict()
    previous_name = frappe.db.get_value(
        "Salary Structure Assignment HRO",
        {
            "employee": employee,
            "status": ["in", ["Active", "Approved"]],
            "from_date": ["<", effective_from],
        },
        "name",
        order_by="from_date desc",
    )
    if not previous_name:
        frappe.throw("No approved salary assignment was found for Harsh.")
    previous = frappe.get_doc("Salary Structure Assignment HRO", previous_name)
    revision = _insert(
        "Salary Structure Assignment HRO",
        employee=employee,
        salary_structure=previous.salary_structure,
        salary_basis=previous.salary_basis,
        monthly_gross=previous.monthly_gross,
        annual_ctc=previous.annual_ctc,
        currency=previous.currency,
        from_date=effective_from,
        pf_override_method="Percentage of Gross",
        pf_override_rate=12,
        pf_override_wage_limit=0,
        tds_override_method="Automatic",
        change_reason="Employee HRO-specific PF configured as 12% of Monthly Gross; INR 3,600 on INR 30,000.",
    )
    revision.submit_for_approval()
    revision.approve()
    frappe.db.commit()
    return revision.reload().as_dict()


def _insert(doctype, **values):
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
