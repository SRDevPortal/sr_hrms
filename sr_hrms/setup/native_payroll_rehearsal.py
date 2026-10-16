"""Local native Employee adapter -> attendance -> salary controller rehearsal.

Synthetic records only, rolled back. Standard auto-attendance calls commit;
those commits and background side effects are suppressed for isolation.
This does not claim browser/UI parity or production payroll compatibility.
"""
from datetime import date, timedelta
from unittest.mock import patch

import frappe

from sr_hrms.services.native_employee import require_local_admin, save_employee


def run(extra_work=False, monthly_leave=False):
    require_local_admin()
    token = "NATIVE-" + frappe.generate_hash(length=8)
    company = frappe.conf.sr_hrms_company
    employee_names = []
    result = {"scope": "native controllers, isolated rollback; not UI cutover"}
    previous_date = frappe.flags.current_date
    if monthly_leave:
        frappe.flags.current_date = date(2026, 10, 15)

    def insert(dt, **values):
        return frappe.get_doc(dict(doctype=dt, **values)).insert()

    try:
        with patch.object(frappe.db, "commit") as commits, patch.object(frappe, "enqueue"), patch.object(frappe, "sendmail"):
            # Read SQL state, not a cached fiscal-year result from a previous
            # rolled-back rehearsal. Employee.on_update clears that cache later.
            fiscal_name = frappe.db.get_value("Fiscal Year", {"year_start_date": "2026-04-01",
                "year_end_date": "2027-03-31"})
            if fiscal_name:
                fiscal = frappe.get_doc("Fiscal Year", fiscal_name)
                fiscal.disabled = 0
                if fiscal.companies and company not in {r.company for r in fiscal.companies}:
                    fiscal.append("companies", dict(company=company))
                fiscal.save()  # Existing setup changes are rolled back too.
            else:
                insert("Fiscal Year", year=token, year_start_date="2026-04-01",
                    year_end_date="2027-03-31", companies=[dict(company=company)])
            frappe.clear_cache()
            days = [date(2026, 9, 1) + timedelta(days=n) for n in range(30)]
            holiday = insert("Holiday List", holiday_list_name=token, from_date="2026-09-01",
                to_date="2026-09-30", holidays=[dict(holiday_date=str(d), description="Weekly Off", weekly_off=1)
                for d in days if d.weekday() >= 5])
            shift = insert("Shift Type", name=token, start_time="10:00:00", end_time="19:00:00",
                enable_auto_attendance=1, holiday_list=holiday.name,
                determine_check_in_and_check_out="Strictly based on Log Type in Employee Checkin",
                working_hours_calculation_based_on="Every Valid Check-in and Check-out",
                working_hours_threshold_for_half_day=4.5, working_hours_threshold_for_absent=1,
                process_attendance_after="2026-09-01", last_sync_of_checkin="2026-10-01 23:59:59")
            basic = insert("Salary Component", salary_component=token + " Basic",
                salary_component_abbr="B" + frappe.generate_hash(length=6), type="Earning", depends_on_payment_days=1)
            pf = insert("Salary Component", salary_component=token + " PF",
                salary_component_abbr="P" + frappe.generate_hash(length=6), type="Deduction", depends_on_payment_days=1)
            structure = insert("Salary Structure", name=token, company=company, currency="INR",
                payroll_frequency="Monthly", is_active="Yes",
                earnings=[dict(salary_component=basic.name, amount=25000)],
                deductions=[dict(salary_component=pf.name, amount=6000)])
            structure.submit()
            from sr_hrms.setup.native_employee_test_fixtures import employment_masters
            employment_values, employment_links = employment_masters(company)
            for index, label in enumerate(["Amit", "Jagmohan", "Amandeep", "Harsh", "Vishal"]):
                row = save_employee(dict(employee_code=token + str(index), company="ui-company",
                    first_name=label, last_name="Native Rehearsal", status="Active", gender="Male",
                    date_of_birth="1990-01-01", current_company_joining_date="2026-09-01",
                    original_joining_date="2026-09-01", **employment_values),
                    {("Company", "ui-company"): company, **employment_links})
                employee_names.append(row["name"])
                employee = frappe.get_doc("Employee", row["name"])
                employee.holiday_list = holiday.name
                employee.default_shift = shift.name
                employee.save()
                assignment = insert("Shift Assignment", employee=employee.name, shift_type=shift.name,
                    start_date="2026-09-01", end_date="2026-09-30")
                assignment.submit()
                salary = insert("Salary Structure Assignment", employee=employee.name,
                    salary_structure=structure.name, company=company, currency="INR",
                    from_date="2026-09-01", base=25000)
                salary.submit()
                if monthly_leave:
                    if index == 0:
                        earned_type = insert("Leave Type", leave_type_name=token + " Monthly Earned",
                            is_earned_leave=1, earned_leave_frequency="Monthly", allocate_on_day="First Day",
                            rounding="0.5", max_leaves_allowed=18)
                        earned_policy = insert("Leave Policy", title=token,
                            leave_policy_details=[dict(leave_type=earned_type.name, annual_allocation=18)])
                        earned_policy.submit()
                    policy_assignment = insert("Leave Policy Assignment", employee=employee.name,
                        company=company, leave_policy=earned_policy.name,
                        effective_from="2026-01-01", effective_to="2026-12-31")
                    policy_assignment.submit()
                    # Fixed clock keeps this September-joining scenario reproducible.
                    allocation = frappe.db.get_value("Leave Allocation", {
                        "leave_policy_assignment": policy_assignment.name, "docstatus": 1},
                        ["name", "new_leaves_allocated"], as_dict=True)
                    assert allocation.new_leaves_allocated == 3
                    if index == 2:
                        application = insert("Leave Application", employee=employee.name, company=company,
                            leave_type=earned_type.name, from_date="2026-09-15", to_date="2026-09-15",
                            posting_date="2026-09-15", status="Open", description="Native paid-leave payroll test")
                        application.status = "Approved"
                        application.submit()
                punches = []
                for day in days:
                    if day.weekday() < 5 and not (monthly_leave and index == 2 and day.day == 15):
                        for kind, at in [("IN", "10:00:00"), ("OUT", "19:00:00")]:
                            punches.append(dict(employee=employee.name, log_type=kind, time=f"{day} {at}"))
                from sr_hrms.api.standard_device import ingest_punches
                imported = ingest_punches(token, punches)
                retried = ingest_punches(token, punches)
                expected_punches = 42 if monthly_leave and index == 2 else 44
                assert imported["imported_count"] == expected_punches and imported["duplicate_count"] == 0
                assert retried["imported_count"] == 0 and retried["duplicate_count"] == expected_punches
            shift.process_auto_attendance()
            shift.process_auto_attendance()
            if extra_work:
                from sr_hrms.services.native_work_benefit import approve_extra_pay, approve_compensatory_leave
                extra_component = insert("Salary Component", salary_component=token + " Weekly Off",
                    salary_component_abbr="W" + frappe.generate_hash(length=6), type="Earning",
                    depends_on_payment_days=0)
                comp_type = insert("Leave Type", leave_type_name=token + " Comp Off", is_compensatory=1)
                if not frappe.db.exists("Leave Period", {"company": company,
                        "from_date": ["<=", "2026-09-20"], "to_date": [">=", "2026-09-20"], "is_active": 1}):
                    insert("Leave Period", company=company, from_date="2026-01-01", to_date="2026-12-31", is_active=1)
                worked = []
                for employee in employee_names[:2]:
                    worked.append(insert("Attendance", employee=employee, company=company,
                        attendance_date="2026-09-19", status="Present", working_hours=9,
                        shift=shift.name).submit())
                pay = approve_extra_pay(worked[0].name, extra_component.name, 25000)
                assert pay.amount == 833.33
                assert approve_extra_pay(worked[0].name, extra_component.name, 25000).name == pay.name
                leave = approve_compensatory_leave(worked[1].name, comp_type.name, "Verified holiday work")
                assert approve_compensatory_leave(worked[1].name, comp_type.name, "Retry").name == leave.name
                assert frappe.db.get_value("Leave Allocation", leave.leave_allocation, "total_leaves_allocated") == 1
                for operation in (
                    lambda: approve_compensatory_leave(worked[0].name, comp_type.name, "Conflicting benefit"),
                    lambda: approve_extra_pay(worked[1].name, extra_component.name, 25000),
                    lambda: approve_extra_pay(worked[0].name, extra_component.name, -1),
                ):
                    try:
                        operation()
                    except frappe.ValidationError:
                        pass
                    else:
                        raise AssertionError("Both benefits were allowed for one work date")
                weekday = frappe.db.get_value("Attendance", {"employee": employee_names[0],
                    "attendance_date": "2026-09-01", "docstatus": 1}, "name")
                try:
                    approve_extra_pay(weekday, extra_component.name, 25000)
                except frappe.ValidationError:
                    pass
                else:
                    raise AssertionError("Ordinary work day was credited as extra work")
                frappe.set_user("Guest")
                try:
                    try:
                        approve_extra_pay(worked[0].name, extra_component.name, 25000)
                    except frappe.PermissionError:
                        pass
                    else:
                        raise AssertionError("Guest could approve a payment")
                finally:
                    frappe.set_user("Administrator")
                result.update(native_additional_salary_verified=True,
                    native_compensatory_leave_verified=True, work_benefit_retry_no_duplicates=True,
                    mutually_exclusive_work_benefits=True, invalid_rate_and_weekday_rejected=True,
                    unauthorized_payment_rejected=True)
            company_doc = frappe.get_doc("Company", company)
            entry = insert("Payroll Entry", company=company, currency="INR", exchange_rate=1,
                payroll_frequency="Monthly", start_date="2026-09-01", end_date="2026-09-30",
                posting_date="2026-09-30", cost_center=company_doc.cost_center,
                payroll_payable_account=company_doc.default_payroll_payable_account)
            # Restrict the rehearsal to its own synthetic employees.
            entry.set("employees", [dict(employee=employee) for employee in employee_names])
            entry.save()
            def surface_payroll_failure(stage, payroll, error):
                raise error
            # Standard batch generation logs errors after rollback; surface the
            # original exception instead of a misleading missing-entry error.
            with patch("hrms.payroll.doctype.payroll_entry.payroll_entry.log_payroll_failure", surface_payroll_failure):
                entry.submit()
            totals = []
            for employee in employee_names:
                attendance = frappe.get_all("Attendance", filters={"employee": employee, "docstatus": 1},
                    fields=["status", "working_hours"])
                count = 23 if extra_work and employee in employee_names[:2] else 22
                paid_leave = int(monthly_leave and employee == employee_names[2])
                assert len(attendance) == count
                assert sum(r.status == "On Leave" for r in attendance) == paid_leave
                assert all(r.status in {"Present", "On Leave"} for r in attendance)
                assert sum(r.working_hours for r in attendance) == (count - paid_leave) * 9
                slips = frappe.get_all("Salary Slip", filters={"employee": employee, "payroll_entry": entry.name}, pluck="name")
                assert len(slips) == 1
                slip = frappe.get_doc("Salary Slip", slips[0])
                extra = 833.33 if extra_work and employee == employee_names[0] else 0
                assert (slip.gross_pay, slip.total_deduction, slip.net_pay) == (25000 + extra, 6000, 19000 + extra)
                totals.append(dict(gross=slip.gross_pay, pf=slip.total_deduction, net=slip.net_pay,
                    present_days=count - paid_leave, paid_leave_days=paid_leave,
                    hours=sum(r.working_hours for r in attendance)))
            result.update(employees=5, punches=218 if monthly_leave else 220, salary_results=totals,
                monthly_leave_credit_verified=monthly_leave, paid_leave_payroll_verified=monthly_leave,
                native_device_ingestion_tested=True, device_retry_no_duplicates=True,
                attendance_retry_no_duplicates=True, suppressed_commits=commits.call_count,
                payroll_entry_tested=True, salary_slips_submitted=False, payment_sent=False)
    finally:
        frappe.db.rollback()
        frappe.clear_cache()
        frappe.flags.current_date = previous_date
    result["rollback_verified"] = not any(frappe.db.exists("Employee", name) for name in employee_names)
    assert result["rollback_verified"]
    return result
