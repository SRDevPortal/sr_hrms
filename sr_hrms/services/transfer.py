from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, today


def process_scheduled_transfers():
    from sr_hrms.single_company import company
    if company():
        return
    names = frappe.get_all(
        "Employee Company Transfer HRO",
        filters={"status": "Scheduled", "effective_date": ["<=", today()]},
        pluck="name",
    )
    for name in names:
        frappe.enqueue(
            "sr_hrms.services.transfer.execute_transfer",
            transfer_name=name,
            queue="short",
            enqueue_after_commit=True,
            job_id=f"employee-transfer::{name}",
            deduplicate=True,
        )


def execute_transfer(transfer_name):
    from sr_hrms.single_company import reject_transfer
    reject_transfer()
    transfer = frappe.get_doc("Employee Company Transfer HRO", transfer_name)
    if transfer.status != "Scheduled" or getdate(transfer.effective_date) > getdate(today()):
        return

    savepoint = f"employee_transfer_{transfer.name.replace('-', '_')}"
    frappe.db.savepoint(savepoint)
    try:
        employee = frappe.get_doc("Employee HRO", transfer.employee)
        if (
            employee.company != transfer.source_company
            or employee.employee_code != transfer.source_employee_code
        ):
            frappe.throw(_("Employee HRO source assignment changed before transfer execution."))
        if frappe.db.exists(
            "Employee HRO",
            {
                "company": transfer.destination_company,
                "employee_code": transfer.destination_employee_code,
                "name": ["!=", employee.name],
            },
        ):
            frappe.throw(_("Destination Employee HRO Code is no longer available."))
        if frappe.db.exists(
            "Employee Profile Change Request HRO",
            {"employee": employee.name, "status": ["in", ["Pending Review", "Approved"]]},
        ):
            frappe.throw(_("An open Employee Profile Change Request HRO blocks transfer execution."))

        # Re-run destination validation at execution time so disabled or moved
        # masters cannot create an inconsistent employee assignment.
        transfer._validate_destination()

        _close_source_effective_assignments(employee.name, transfer.effective_date)

        history_from = employee.current_company_joining_date or employee.original_joining_date
        history_to = add_days(transfer.effective_date, -1)
        if getdate(history_to) < getdate(history_from):
            history_to = transfer.effective_date

        employee.append(
            "company_history",
            {
                "company": employee.company,
                "employee_code": employee.employee_code,
                "department": employee.department,
                "designation": employee.designation,
                "work_location": employee.work_location,
                "employee_grade": employee.employee_grade,
                "employment_type": employee.employment_type,
                "reports_to": employee.reports_to,
                "confirmation_date": employee.confirmation_date,
                "probation_end_date": employee.probation_end_date,
                "contract_end_date": employee.contract_end_date,
                "from_date": history_from,
                "to_date": history_to,
                "transfer": transfer.name,
                "reason": transfer.reason,
            },
        )
        employee.company = transfer.destination_company
        employee.employee_code = transfer.destination_employee_code
        employee.department = transfer.new_department
        employee.designation = transfer.new_designation
        employee.work_location = transfer.new_work_location
        employee.employee_grade = transfer.new_employee_grade
        employee.employment_type = transfer.new_employment_type
        employee.reports_to = transfer.new_reports_to
        employee.current_company_joining_date = transfer.effective_date
        employee.confirmation_date = None
        employee.probation_end_date = None
        employee.contract_end_date = None
        employee.flags.company_transfer = True
        employee.save(ignore_permissions=True)

        transfer.flags.workflow_action = True
        transfer.status = "Completed"
        transfer.executed_on = now_datetime()
        transfer.execution_error = None
        transfer.save(ignore_permissions=True)
    except Exception:
        traceback = frappe.get_traceback()
        frappe.db.rollback(save_point=savepoint)

        failed_transfer = frappe.get_doc("Employee Company Transfer HRO", transfer_name)
        failed_transfer.flags.workflow_action = True
        failed_transfer.flags.skip_transfer_validation = True
        failed_transfer.status = "Execution Failed"
        failed_transfer.execution_error = traceback[-10000:]
        failed_transfer.save(ignore_permissions=True)
        frappe.log_error(title=f"Employee HRO transfer failed: {transfer_name}", message=traceback)
        _notify_transfer_failure(failed_transfer)


def _notify_transfer_failure(transfer):
    users = set()
    for company in (transfer.source_company, transfer.destination_company):
        users.update(
            frappe.get_all(
                "User Permission",
                filters={"allow": "Company HRO", "for_value": company},
                pluck="user",
            )
        )

    for user in users:
        if "HR Manager HRO" not in frappe.get_roles(user):
            continue
        frappe.get_doc(
            {
                "doctype": "Notification Log",
                "subject": _("Employee HRO transfer {0} failed").format(transfer.name),
                "email_content": _("Review the execution error and retry the transfer after correcting it."),
                "for_user": user,
                "type": "Alert",
                "document_type": transfer.doctype,
                "document_name": transfer.name,
            }
        ).insert(ignore_permissions=True)


def _close_source_effective_assignments(employee, effective_date):
    assignment_end = add_days(effective_date, -1)
    assignments = (
        ("Work Schedule Assignment HRO", "from_date", "to_date"),
        ("Shift Assignment HRO", "from_date", "to_date"),
        ("Leave Policy Assignment HRO", "from_date", "to_date"),
        ("Salary Structure Assignment HRO", "from_date", "to_date"),
        ("Employee Payroll Profile HRO", "effective_from", "effective_to"),
        ("Employee Biometric Mapping HRO", "valid_from", "valid_to"),
    )
    for doctype, from_field, to_field in assignments:
        if not frappe.db.table_exists(doctype):
            continue
        names = frappe.get_all(
            doctype,
            filters={
                "employee": employee,
                "status": ["in", ["Active", "Approved"]] if doctype == "Salary Structure Assignment HRO" else "Active",
                from_field: ["<=", effective_date],
            },
            pluck="name",
            limit_page_length=0,
        )
        for name in names:
            assignment = frappe.get_doc(doctype, name)
            if doctype == "Salary Structure Assignment HRO":
                assignment.flags.workflow_action = True
            existing_end = assignment.get(to_field)
            assignment_start = assignment.get(from_field)
            if existing_end and getdate(existing_end) < getdate(effective_date):
                continue
            if getdate(assignment_start) <= getdate(assignment_end):
                assignment.set(to_field, assignment_end)
            else:
                assignment.status = "Retired" if doctype == "Salary Structure Assignment HRO" else "Inactive"
                assignment.set(to_field, assignment_start)
            assignment.save(ignore_permissions=True)
