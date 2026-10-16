"""Local-only synthetic controller rehearsal, always rolled back.

Not a migration or HTTP endpoint. Run main from a standalone bench-env Python
process, not bench execute (which commits). Only sr-hro-test.local is allowed.
Standard auto-attendance commits are intercepted ONLY inside this test harness.
"""
import json
import traceback
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import frappe


def run():
    if frappe.local.site != "sr-hro-test.local":
        raise RuntimeError("Rehearsal is restricted to local sr-hro-test.local")
    if frappe.session.user != "Administrator":
        raise RuntimeError("Run local rehearsal as Administrator")
    token = frappe.generate_hash(length=8)
    prefix = "MIG-" + token
    original_company = frappe.conf.get("sr_hrms_company")
    frappe.conf.sr_hrms_company = prefix  # Isolated process-only fixture configuration.
    created = []
    report = {"scope": "synthetic local controller rehearsal, rolled back", "checks": [],
              "fixture": {"month": "2026-09", "shift": "10:00-19:00",
                          "gross": 25000, "fixed_pf": 6000, "weekends": "Saturday/Sunday"}}

    def insert(dt, **values):
        doc = frappe.get_doc(dict(doctype=dt, **values)).insert()
        created.append((dt, doc.name))
        return doc

    def check(name, operation):
        try:
            value = operation()
            report["checks"].append({"name": name, "passed": True, "result": value})
            return value
        except Exception as exc:
            report["checks"].append({"name": name, "passed": False,
                                      "error": str(exc), "traceback": traceback.format_exc()})
            raise

    def scenario():
        company = insert("Company", company_name=prefix, abbr=token.upper(),
                         country="India", default_currency="INR", gst_category="Unregistered",
                         chart_of_accounts="Standard")
        check("company_controller", lambda: {"created": bool(company.name),
               "accounts": frappe.db.count("Account", {"company": company.name})})
        existing_year = frappe.db.get_value("Fiscal Year", {
            "year_start_date": "2026-04-01", "year_end_date": "2027-03-31", "disabled": 0})
        if existing_year:
            fiscal = frappe.get_doc("Fiscal Year", existing_year)
            if fiscal.companies:
                fiscal.set("companies", [dict(company=company.name)])
                fiscal.save()  # Rolled back with all other rehearsal writes.
        else:
            insert("Fiscal Year", year=prefix, year_start_date="2026-04-01",
                   year_end_date="2027-03-31", companies=[dict(company=company.name)])
        holidays = []
        weekdays = []
        for n in range(30):
            day = date(2026, 9, 1) + timedelta(days=n)
            if day.weekday() >= 5:
                holidays.append(dict(holiday_date=str(day), description="Weekly Off", weekly_off=1))
            else:
                weekdays.append(str(day))
        holiday = insert("Holiday List", holiday_list_name=prefix, from_date="2026-09-01",
                         to_date="2026-09-30", holidays=holidays)
        shift = insert("Shift Type", name=prefix, start_time="10:00:00", end_time="19:00:00",
                       enable_auto_attendance=1, holiday_list=holiday.name,
                       determine_check_in_and_check_out="Strictly based on Log Type in Employee Checkin",
                       working_hours_calculation_based_on="Every Valid Check-in and Check-out",
                       working_hours_threshold_for_half_day=4.5,
                       working_hours_threshold_for_absent=1,
                       process_attendance_after="2026-09-01", last_sync_of_checkin="2026-10-01 23:59:59")
        employees = []
        for label in ["Amit", "Jagmohan", "Amandeep", "Harsh", "Vishal"]:
            employee = insert("Employee", first_name=prefix + " " + label,
                              naming_series="HR-EMP-", gender="Male", date_of_birth="1995-01-01",
                              date_of_joining="2026-09-01", company=company.name,
                              status="Active", holiday_list=holiday.name, default_shift=shift.name)
            employees.append(employee.name)
            assignment = insert("Shift Assignment", employee=employee.name, shift_type=shift.name,
                                start_date="2026-09-01", end_date="2026-09-30")
            assignment.submit()
            for day in weekdays:
                for log_type, at in [("IN", "10:00:00"), ("OUT", "19:00:00")]:
                    insert("Employee Checkin", employee=employee.name, log_type=log_type,
                           time=day + " " + at, device_id=prefix)
        check("five_employees_and_220_punches", lambda: {"employees": len(employees),
              "punches": frappe.db.count("Employee Checkin", {"employee": ["in", employees]})})
        shift.process_auto_attendance()
        def attendance_result():
            results = []
            for employee in employees:
                rows = frappe.get_all("Attendance", filters={"employee": employee, "docstatus": 1},
                                      fields=["status", "working_hours"])
                assert len(rows) == 22, f"Expected 22 weekday records, got {len(rows)}"
                assert all(row.status == "Present" for row in rows)
                hours = sum(row.working_hours for row in rows)
                assert hours == 198, hours
                results.append({"present": len(rows), "hours": hours})
            return results
        check("standard_auto_attendance", attendance_result)
        shift.process_auto_attendance()
        check("attendance_retry_no_duplicates", attendance_result)
        def device_result():
            from sr_hrms.api.standard_device import ingest_punches
            batch = [{"employee": employees[0], "timestamp": "2026-09-01 10:00:00", "log_type": "IN"}]
            result = ingest_punches(prefix, batch)
            assert result["duplicate_count"] == 1 and result["imported_count"] == 0
            conflict_blocked = False
            try:
                ingest_punches(prefix, [dict(batch[0], log_type="OUT")])
            except frappe.ValidationError:
                conflict_blocked = True
            assert conflict_blocked
            employee = frappe.get_doc("Employee", employees[0])
            employee.attendance_device_id = prefix
            employee.save()
            fresh = [{"biometric_user_id": prefix, "timestamp": "2026-10-01 " + hour, "log_type": kind}
                     for hour, kind in [("10:00:00", "IN"), ("19:00:00", "OUT")]]
            assert ingest_punches(prefix, fresh)["imported_count"] == 2
            assert ingest_punches(prefix, fresh)["duplicate_count"] == 2
            return {"duplicate_skipped": True, "conflicting_punch_blocked": True,
                    "biometric_mapping_inserted_two": True, "retry_skipped_two": True}
        check("standard_device_adapter", device_result)
        basic = insert("Salary Component", salary_component=prefix + " Basic",
                       salary_component_abbr="B" + token, type="Earning", depends_on_payment_days=1)
        pf = insert("Salary Component", salary_component=prefix + " PF",
                    salary_component_abbr="P" + token, type="Deduction", depends_on_payment_days=1)
        structure = insert("Salary Structure", name=prefix, company=company.name, currency="INR",
                           payroll_frequency="Monthly", is_active="Yes",
                           earnings=[dict(salary_component=basic.name, amount=25000)],
                           deductions=[dict(salary_component=pf.name, amount=6000)])
        structure.submit()
        for employee in employees:
            assignment = insert("Salary Structure Assignment", employee=employee,
                                salary_structure=structure.name, company=company.name,
                                currency="INR", from_date="2026-09-01", base=25000)
            assignment.submit()
        company.reload()
        def payroll_entry_result():
            entry = insert("Payroll Entry", company=company.name, currency="INR", exchange_rate=1,
                           payroll_frequency="Monthly", start_date="2026-09-01", end_date="2026-09-30",
                           posting_date="2026-09-30", cost_center=company.cost_center,
                           payroll_payable_account=company.default_payroll_payable_account)
            entry.fill_employee_details()
            assert len(entry.employees) == 5, len(entry.employees)
            entry.save()
            entry.submit()
            return {"employees": len(entry.employees), "slips": len(entry.get_linked_salary_slips())}
        check("payroll_entry_generation", payroll_entry_result)
        def salary_results():
            results = []
            for employee in employees:
                names = frappe.get_all("Salary Slip", filters={"employee": employee}, pluck="name")
                assert len(names) == 1, names
                slip = frappe.get_doc("Salary Slip", names[0])
                assert (slip.gross_pay, slip.total_deduction, slip.net_pay) == (25000, 6000, 19000), (
                    slip.gross_pay, slip.total_deduction, slip.net_pay)
                results.append({"gross": slip.gross_pay, "deductions": slip.total_deduction,
                                "net": slip.net_pay, "payment_days": slip.payment_days})
            return results
        check("salary_slip_calculation", salary_results)

        def payroll_accounting_result():
            for component, root_type in [(basic, "Expense"), (pf, "Liability")]:
                parents = frappe.get_all("Account", filters={"company": company.name,
                    "root_type": root_type, "is_group": 1}, fields=["name"], order_by="lft asc", limit=1)
                assert parents, f"Missing {root_type} account group"
                account = insert("Account", account_name=prefix + " " + root_type,
                                 company=company.name, parent_account=parents[0].name,
                                 is_group=0, account_currency="INR")
                component.append("accounts", dict(company=company.name, account=account.name))
                component.save()
            entry = frappe.get_doc("Payroll Entry", frappe.db.get_value("Payroll Entry", {"company": company.name}))
            entry.submit_salary_slips()
            rows = entry.get_linked_salary_slips()
            assert len(rows) == 5 and all(row.docstatus == 1 for row in rows), rows
            journals = frappe.get_all("Journal Entry", filters={"company": company.name, "docstatus": 1},
                                      fields=["name", "total_debit", "total_credit"])
            assert journals, "No submitted payroll journal"
            assert all(row.total_debit == row.total_credit for row in journals), journals
            return {"submitted_slips": len(rows), "journals": len(journals),
                    "total_debit": sum(row.total_debit for row in journals),
                    "total_credit": sum(row.total_credit for row in journals), "payment_sent": False}
        check("payroll_accounting_submission", payroll_accounting_result)

        def leave_result():
            employee = insert("Employee", first_name=prefix + " Leave Fixture",
                              naming_series="HR-EMP-", gender="Male", date_of_birth="1995-01-01",
                              date_of_joining="2026-09-01", company=company.name,
                              status="Active", holiday_list=holiday.name)
            leave_type = insert("Leave Type", leave_type_name=prefix, max_leaves_allowed=12)
            allocation = insert("Leave Allocation", employee=employee.name, leave_type=leave_type.name,
                                from_date="2026-09-01", to_date="2026-09-30", new_leaves_allocated=2)
            allocation.submit()
            application = insert("Leave Application", employee=employee.name, leave_type=leave_type.name,
                                 from_date="2026-09-02", to_date="2026-09-02", status="Approved",
                                 posting_date="2026-09-01", leave_approver="Administrator")
            application.submit()
            from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
            balance = get_leave_balance_on(employee.name, leave_type.name, "2026-09-02")
            assert balance == 1, balance
            application.cancel()
            balance_after_cancel = get_leave_balance_on(employee.name, leave_type.name, "2026-09-02")
            assert balance_after_cancel == 2, balance_after_cancel
            return {"allocated": 2, "after_one_day_leave": balance, "after_cancel": balance_after_cancel}
        check("leave_allocation_application_cancellation", leave_result)

        def existing_role_results():
            results = []
            for role in ["Employee HRO", "HR HRO", "Admin HRO"]:
                user = insert("User", email=token + role.split()[0].lower() + "@example.com",
                              first_name="Migration Permission Fixture", enabled=1,
                              send_welcome_email=0, user_type="System User", hro_role=role,
                              roles=[dict(role=role)])
                results.append({"role": role,
                    "standard_employee_read": bool(frappe.has_permission("Employee", "read", user=user.name)),
                    "standard_salary_assignment_create": bool(frappe.has_permission("Salary Structure Assignment", "create", user=user.name)),
                    "standard_payroll_create": bool(frappe.has_permission("Payroll Entry", "create", user=user.name)),
                    "hro_employee_auto_created": bool(frappe.db.exists("Employee HRO", {"user_id": user.name}))})
            return results
        check("existing_hro_roles_standard_access_probe", existing_role_results)
        def standard_permissions_result():
            user = insert("User", email=token + "native-hr@example.com", first_name="Native HR Fixture",
                          enabled=1, send_welcome_email=0, user_type="System User", roles=[dict(role="HR Manager")])
            assert not frappe.db.exists("Employee HRO", {"user_id": user.name})
            insert("User Permission", user=user.name, allow="Company", for_value=company.name,
                   apply_to_all_doctypes=1)
            assert frappe.has_permission("Employee", "read", doc=employees[0], user=user.name)
            assert frappe.has_permission("Payroll Entry", "create", user=user.name)
            denied = False
            try:
                insert("Company", company_name=prefix + " Other", abbr=token.upper() + "O",
                       country="India", default_currency="INR", gst_category="Unregistered",
                       chart_of_accounts="Standard")
            except frappe.PermissionError:
                denied = True
            assert denied, "Administrator must not create a second company"
            return {"native_hr_allowed": True, "second_company_creation_denied_for_administrator": True,
                    "no_legacy_employee_created": True}
        check("standard_hr_permissions_and_provisioning", standard_permissions_result)

    try:
        # Suppress persistence and async work, not document permission/validation.
        # No existing user, salary approval, or source business data is modified.
        with patch.object(frappe.db, "commit") as commits, \
                patch.object(frappe, "enqueue") as jobs, \
                patch.object(frappe, "sendmail") as emails:
            try:
                scenario()
            except Exception:
                if not report["checks"] or report["checks"][-1]["passed"]:
                    report["checks"].append({"name": "fixture_or_controller_setup", "passed": False,
                                             "traceback": traceback.format_exc()})
            report["suppressed_commits"] = commits.call_count
            report["suppressed_jobs"] = jobs.call_count
            report["suppressed_emails"] = emails.call_count
    finally:
        frappe.db.rollback()
        frappe.conf.sr_hrms_company = original_company
        frappe.clear_cache()
    remaining = [dt for dt, name in created if frappe.db.exists(dt, name)]
    report["rollback_verified"] = not remaining
    report["rollback_checked_explicit_records"] = len(created)
    report["remaining_explicit_records"] = remaining
    report["remaining_company_records"] = {
        dt: frappe.db.count(dt, {"company": prefix}) for dt in
        ["Account", "Employee", "Attendance", "Salary Slip", "Payroll Entry", "Journal Entry", "GL Entry"]}
    report["rollback_verified"] = report["rollback_verified"] and not any(report["remaining_company_records"].values())
    report["limitations"] = ["No persistence/worker/email test", "No existing data migrated",
                              "Full own/other-company permission matrix and existing-record migration not yet exercised"]
    return report


def main(output):
    frappe.init(site="sr-hro-test.local")
    frappe.connect()
    try:
        report = run()
        Path(output).write_text(json.dumps(report, indent=2, default=str) + "\n")
        print(json.dumps(report, default=str))
        if not report["rollback_verified"] or not all(row["passed"] for row in report["checks"]):
            raise SystemExit(1)
    finally:
        frappe.destroy()
