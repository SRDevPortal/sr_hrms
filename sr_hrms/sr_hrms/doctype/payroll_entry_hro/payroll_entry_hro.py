import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, now_datetime, today

from sr_hrms.services.attendance.rules import validate_company_immutable, validate_company_link
from sr_hrms.services.payroll import (
    calculate_employee_payroll_detail,
    require_company_payroll_manager,
    validate_monthly_payroll_dates,
)
from sr_hrms.services.payroll_rules import company_payroll_settings

FINAL_STATUSES = {"Submitted", "Paid/Locked", "Reversed", "Cancelled"}


class PayrollEntryHRO(Document):
    def before_validate(self):
        stored_currency = frappe.db.get_value("Payroll Entry HRO", self.name, "currency") if not self.is_new() else None
        self.currency = stored_currency or frappe.get_cached_value("Company HRO", self.company, "default_currency")
        if self.is_new():
            self.status = "Draft"
        self.payroll_frequency = "Monthly"
        self.posting_date = self.posting_date or today()
        self.payment_date = self.payment_date or self.end_date

    def validate(self):
        validate_company_immutable(self)
        validate_monthly_payroll_dates(self)
        validate_company_link(self, "department", "Department HRO")
        if self.employee and frappe.db.get_value("Employee HRO", self.employee, "company") != self.company:
            frappe.throw(_("Employee HRO must belong to company {0}.").format(self.company))
        if self.payroll_type != "Regular" and not self.employee:
            frappe.throw(_("Employee HRO is required for off-cycle, adjustment, or full-and-final payroll."))
        if self.payroll_period:
            period = frappe.db.get_value(
                "Payroll Period HRO",
                self.payroll_period,
                ["company", "from_date", "to_date", "status"],
                as_dict=True,
            )
            if not period:
                frappe.throw(_("Payroll Period HRO {0} does not exist.").format(self.payroll_period))
            if period.company != self.company:
                frappe.throw(_("Payroll Period HRO must belong to company {0}.").format(self.company))
            if period.status == "Closed":
                frappe.throw(_("Payroll Period HRO is closed."))
            if getdate(self.start_date) < getdate(period.from_date) or getdate(self.end_date) > getdate(
                period.to_date
            ):
                frappe.throw(_("Payroll Entry HRO dates must be inside the Payroll Period HRO."))
        self._validate_duplicate()
        self._validate_status_change()

    def _validate_duplicate(self):
        if self.payroll_type != "Regular":
            return
        frappe.get_doc("Company HRO", self.company, for_update=True)
        rows = frappe.db.get_values(
            "Payroll Entry HRO",
            filters={
                "company": self.company,
                "start_date": ["<=", self.end_date],
                "end_date": [">=", self.start_date],
                "payroll_type": "Regular",
                "name": ["!=", self.name or ""],
            },
            fieldname=["name", "status", "start_date", "end_date"],
            as_dict=True,
            for_update=True,
        )
        active = [row.name for row in rows if row.status not in {"Cancelled", "Reversed"}]
        if active:
            frappe.throw(
                _("Payroll Entry HRO already exists for this company and period: {0}.").format(active[0])
            )
        same_period = [row for row in rows if getdate(row.start_date) == getdate(self.start_date)
                       and getdate(row.end_date) == getdate(self.end_date)]
        if same_period and not self.replaces_payroll_entry:
            frappe.throw(_("Create a replacement from the reversed or cancelled Payroll Entry HRO."))

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use payroll actions to change Status."))
        if (
            old_doc
            and old_doc.status in FINAL_STATUSES | {"Reviewed", "Approved"}
            and old_doc.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Final Payroll Entries cannot be edited."))

    @frappe.whitelist(methods=["POST"])
    def calculate_salary_days(self):
        require_company_payroll_manager(self.company)
        if self.payroll_type == "Full and Final":
            frappe.throw(_("Use Employee Exit HRO for final settlement after submitting the final-month salary slip."))
        if self.payroll_type != "Regular":
            frappe.throw(_("Off-cycle, Adjustment and Full and Final calculations are not implemented. "
                           "Use a reviewed replacement Regular payroll for corrections."))
        if self.status not in {"Draft", "Calculated"}:
            frappe.throw(_("Salary days can only be calculated for Draft or Calculated payroll entries."))
        validate_monthly_payroll_dates(self)
        self._validate_attendance_period_closed()
        self._validate_no_pending_requests()
        self.employee_details = []
        for employee in self._employees_for_payroll():
            detail = calculate_employee_payroll_detail(employee.name, self)
            if detail:
                self.append("employee_details", detail)
        self.flags.workflow_action = True
        self.status = "Calculated"
        self._update_totals()
        self.save(ignore_permissions=True)
        return [row.employee for row in self.employee_details]

    @frappe.whitelist(methods=["POST"])
    def generate_salary_slips(self):
        require_company_payroll_manager(self.company)
        if self.payroll_type != "Regular":
            frappe.throw(_("Non-regular payroll cannot generate slips until its calculation rules are implemented."))
        if self.status == "Draft":
            self.calculate_salary_days()
            self.reload()
        if self.status not in {"Calculated", "Generated"}:
            frappe.throw(_("Salary slips can only be generated for Calculated or Generated payroll entries."))
        created = []
        for row in self.employee_details:
            if frappe.db.exists("Salary Slip HRO", {"payroll_entry": self.name, "employee": row.employee}):
                continue
            slip = frappe.get_doc(
                {
                    "doctype": "Salary Slip HRO",
                    "company": self.company,
                    "employee": row.employee,
                    "payroll_entry": self.name,
                    "payroll_employee_detail": row.name,
                    "start_date": self.start_date,
                    "end_date": self.end_date,
                    "payment_date": self.payment_date,
                }
            ).insert(ignore_permissions=True)
            created.append(slip.name)
        self.flags.workflow_action = True
        self.status = "Generated"
        self._update_totals()
        self.save(ignore_permissions=True)
        return created

    @frappe.whitelist(methods=["POST"])
    def submit_payroll(self):
        from sr_hrms.services.payroll_demo import require_completed_month
        require_completed_month(self.end_date)
        require_company_payroll_manager(self.company)
        settings = company_payroll_settings(self.company)
        allowed_status = "Approved" if settings.maker_checker_required else "Generated"
        if self.status != allowed_status:
            frappe.throw(_("Only {0} Payroll Entries can be submitted.").format(allowed_status))
        slips = frappe.get_all("Salary Slip HRO", filters={"payroll_entry": self.name}, pluck="name")
        if not slips:
            frappe.throw(_("Generate Salary Slips before submitting payroll."))
        for slip_name in slips:
            slip = frappe.get_doc("Salary Slip HRO", slip_name)
            if slip.status == "Draft":
                slip.submit_slip()
            elif slip.status != "Submitted":
                frappe.throw(_("All Salary Slips must be submitted before payroll submission."))
        self.flags.workflow_action = True
        self.status = "Submitted"
        self._update_totals()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def mark_reviewed(self, remarks=None):
        require_company_payroll_manager(self.company)
        if self.status != "Generated":
            frappe.throw(_("Only Generated Payroll Entries can be reviewed."))
        self.flags.workflow_action = True
        self.status = "Reviewed"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_remarks = (remarks or "").strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve_payroll(self):
        require_company_payroll_manager(self.company)
        if self.status != "Reviewed":
            frappe.throw(_("Only Reviewed Payroll Entries can be approved."))
        if self.owner == frappe.session.user and frappe.session.user != "Administrator":
            frappe.throw(_("The payroll creator cannot approve the same payroll."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.approved_by = frappe.session.user
        self.approved_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def withdraw_for_recalculation(self, reason):
        require_company_payroll_manager(self.company)
        if self.status not in {"Generated", "Reviewed"} or not (reason or "").strip():
            frappe.throw(_("A Generated or Reviewed payroll and a reason are required."))
        slips = frappe.get_all("Salary Slip HRO", filters={"payroll_entry": self.name}, pluck="name")
        for slip_name in slips:
            slip = frappe.get_doc("Salary Slip HRO", slip_name)
            if slip.status != "Draft":
                frappe.throw(_("Submitted Salary Slip HRO {0} prevents withdrawal.").format(slip_name))
            slip.flags.payroll_withdrawal = True
            slip.delete(ignore_permissions=True)
        self.flags.workflow_action = True
        self.status = "Calculated"
        self.change_reason = reason.strip()
        self.reviewed_by = None
        self.reviewed_on = None
        self.approved_by = None
        self.approved_on = None
        self._update_totals()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def mark_paid_and_lock(self):
        from sr_hrms.services.payroll_demo import require_completed_month
        require_completed_month(self.end_date)
        require_company_payroll_manager(self.company)
        if self.status != "Submitted":
            frappe.throw(_("Only Submitted Payroll Entries can be marked paid and locked."))
        self.flags.workflow_action = True
        self.status = "Paid/Locked"
        self.locked_by = frappe.session.user
        self.locked_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reverse_payroll(self, reason):
        require_company_payroll_manager(self.company)
        if self.status != "Submitted" or not (reason or "").strip():
            frappe.throw(_("A Submitted unpaid payroll and a reversal reason are required."))
        for slip_name in frappe.get_all("Salary Slip HRO", filters={"payroll_entry": self.name}, pluck="name"):
            slip = frappe.get_doc("Salary Slip HRO", slip_name)
            if slip.status == "Submitted":
                slip.flags.payroll_reversal = True
                slip.cancel_slip()
        self.flags.workflow_action = True
        self.status = "Reversed"
        self.change_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def create_replacement(self, reason=None):
        require_company_payroll_manager(self.company)
        if self.status not in {"Reversed", "Cancelled"}:
            frappe.throw(_("Only Reversed or Cancelled Payroll Entries can be replaced."))
        replacement = frappe.get_doc(
            {
                "doctype": "Payroll Entry HRO",
                "company": self.company,
                "payroll_period": self.payroll_period,
                "department": self.department,
                "employee": self.employee,
                "payroll_type": self.payroll_type,
                "posting_date": today(),
                "start_date": self.start_date,
                "end_date": self.end_date,
                "payment_date": self.payment_date,
                "replaces_payroll_entry": self.name,
                "change_reason": (reason or self.change_reason or "Replacement payroll").strip(),
            }
        ).insert(ignore_permissions=True)
        return replacement.name

    @frappe.whitelist(methods=["POST"])
    def cancel_payroll(self):
        require_company_payroll_manager(self.company)
        if self.status != "Submitted":
            frappe.throw(_("Only Submitted Payroll Entries can be cancelled."))
        if company_payroll_settings(self.company).configurable_engine_enabled:
            frappe.throw(_("Use Reverse Payroll for submitted configurable payroll."))
        for slip_name in frappe.get_all("Salary Slip HRO", filters={"payroll_entry": self.name}, pluck="name"):
            slip = frappe.get_doc("Salary Slip HRO", slip_name)
            if slip.status == "Submitted":
                slip.flags.payroll_reversal = True
                slip.cancel_slip()
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self._update_totals()
        self.save(ignore_permissions=True)

    def _validate_no_pending_requests(self):
        pending_checks = (
            (
                "Leave Application HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.end_date],
                    "to_date": [">=", self.start_date],
                },
            ),
            (
                "Attendance Request HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.end_date],
                    "to_date": [">=", self.start_date],
                },
            ),
            (
                "Attendance Regularization HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "attendance_date": ["between", [self.start_date, self.end_date]],
                },
            ),
            (
                "Comp Off Request HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "work_date": ["between", [self.start_date, self.end_date]],
                },
            ),
            (
                "Payroll Variable Input HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "payroll_date": ["between", [self.start_date, self.end_date]],
                },
            ),
        )
        for doctype, filters in pending_checks:
            if frappe.db.exists(doctype, filters):
                frappe.throw(_("{0} has pending records for this payroll period.").format(doctype))

    def _validate_attendance_period_closed(self):
        period = frappe.db.exists(
            "Attendance Period HRO",
            {
                "company": self.company,
                "from_date": ["<=", self.start_date],
                "to_date": [">=", self.end_date],
                "status": "Closed",
            },
        )
        if not period:
            frappe.throw(_("Close the covering Attendance Period HRO before calculating payroll."))

    def _employees_for_payroll(self):
        if self.employee:
            if frappe.db.get_value('Employee HRO', self.employee, 'status') == 'Pending Onboarding':
                frappe.throw(_('Complete employee onboarding before generating payroll.'))
            return [
                frappe._dict(
                    name=self.employee,
                    full_name=frappe.db.get_value("Employee HRO", self.employee, "full_name"),
                )
            ]
        filters = {"company": self.company, "status": ["!=", "Pending Onboarding"]}
        if self.department:
            filters["department"] = self.department
        employees = {
            row.name: row
            for row in frappe.get_all(
                "Employee HRO",
                filters=filters,
                fields=["name", "full_name"],
                order_by="employee_code asc",
                limit_page_length=0,
            )
        }
        history_filters = {
            "company": self.company,
            "from_date": ["<=", self.end_date],
            "to_date": [">=", self.start_date],
        }
        if self.department:
            history_filters["department"] = self.department
        for parent in frappe.get_all(
            "Employee Company History HRO",
            filters=history_filters,
            pluck="parent",
            limit_page_length=0,
        ):
            if parent not in employees and frappe.db.get_value('Employee HRO', parent, 'status') != 'Pending Onboarding':
                employees[parent] = frappe._dict(
                    name=parent,
                    full_name=frappe.db.get_value("Employee HRO", parent, "full_name"),
                )
        return list(employees.values())

    def _update_totals(self):
        rows = frappe.get_all(
            "Salary Slip HRO",
            filters={"payroll_entry": self.name, "status": ["!=", "Cancelled"]},
            fields=["gross_pay", "total_deduction", "net_pay"],
            limit_page_length=0,
        )
        self.total_employees = len(rows) if rows else len(self.employee_details or [])
        self.total_gross_pay = flt(sum(row.gross_pay or 0 for row in rows), 2)
        self.total_deductions = flt(sum(row.total_deduction or 0 for row in rows), 2)
        self.total_net_pay = flt(sum(row.net_pay or 0 for row in rows), 2)

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Payroll Entries cannot be deleted; cancel them instead."), frappe.PermissionError)
