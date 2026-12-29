from sr_hrms.single_company import can_manage_operational_document
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, get_first_day, get_last_day, now_datetime, today

from sr_hrms.services.attendance.rules import validate_company_immutable, validate_company_link
from sr_hrms.services.payroll import (
    calculate_employee_payroll_detail,
    require_company_payroll_manager,
    validate_monthly_payroll_dates,
)
from sr_hrms.services.payroll_rules import company_payroll_settings

FINAL_STATUSES = {"Submitted", "Paid/Locked", "Reversed", "Cancelled"}


class Rules(Document):
    def _lock_saved_action(self):
        """Authorize submitted actions against locked database state."""
        if self.is_new() or not frappe.db.get_value(self.doctype, self.name, 'name', for_update=True):
            frappe.throw(_('Save the payroll before using workflow actions.'))
        self.reload()
        require_company_payroll_manager(self.company)

    def before_validate(self):
        stored_currency = employee_gateway.get_value("Payroll Entry", self.name, "currency") if not self.is_new() else None
        self.currency = stored_currency or frappe.get_cached_value("Company", self.company, "default_currency")
        if self.is_new():
            self.status = "Draft"
        self.payroll_frequency = "Monthly"
        if self.payroll_period and not self.start_date and not self.end_date:
            period = employee_gateway.get_value("Payroll Cycle", self.payroll_period,
                ["from_date", "to_date"], as_dict=True)
            if (period and getdate(period.from_date) == get_first_day(period.from_date)
                    and getdate(period.to_date) == get_last_day(period.from_date)):
                self.start_date, self.end_date = period.from_date, period.to_date
        self.posting_date = self.posting_date or today()
        self.payment_date = self.payment_date or self.end_date

    def validate(self):
        if self.is_new():
            from sr_hrms.services.payroll_center import guard_creation
            guard_creation(self)
        else:
            from sr_hrms.services.payroll_center import guard
            guard(self.name, self.company)
        validate_company_immutable(self)
        validate_monthly_payroll_dates(self)
        from sr_hrms.services.attendance.period_scope import payroll_period
        payroll_period(self)
        old = self.get_doc_before_save()
        from sr_hrms.services.payroll_coverage import validate as validate_coverage, frozen
        validate_coverage(self)
        frozen(self, old)
        if old and old.status != 'Draft' and (
                any((old.get(k) or '') != (self.get(k) or '')
                    for k in ('attendance_period', 'employee', 'department'))
                or any(getdate(old.get(k)) != getdate(self.get(k))
                       for k in ('start_date', 'end_date'))):
            frappe.throw(_('Payroll dates and employee selection cannot change after calculation.'))
        validate_company_link(self, "department", "Department")
        if self.employee and employee_gateway.get_value("Employee HRO", self.employee, "company") != self.company:
            frappe.throw(_("Employee HRO must belong to company {0}.").format(self.company))
        if self.payroll_type != "Regular" and not self.employee:
            frappe.throw(_("Employee HRO is required for off-cycle, adjustment, or full-and-final payroll."))
        if self.payroll_period:
            period = employee_gateway.get_value(
                "Payroll Cycle",
                self.payroll_period,
                ["company", "from_date", "to_date", "status"],
                as_dict=True,
            )
            if not period:
                frappe.throw(_("Payroll Cycle {0} does not exist.").format(self.payroll_period))
            if period.company != self.company:
                frappe.throw(_("Payroll Cycle must belong to company {0}.").format(self.company))
            if period.status == "Closed":
                frappe.throw(_("Payroll Cycle is closed."))
            if getdate(self.start_date) < getdate(period.from_date) or getdate(self.end_date) > getdate(
                period.to_date
            ):
                frappe.throw(_("Payroll Entry dates must be inside the Payroll Cycle."))
        self._validate_duplicate()
        if self.replaces_payroll_entry:
            original = employee_gateway.get_doc('Payroll Entry', self.replaces_payroll_entry)
            from sr_hrms.services.payroll_coverage import mapping
            if mapping(original) != mapping(self):
                frappe.throw(_('Replacement must preserve original employee attendance coverage.'))
            if any((original.get(key) or '') != (self.get(key) or '')
                   for key in ('attendance_period', 'employee', 'department')):
                frappe.throw(_('Replacement payroll must preserve the original employee selection.'))
            if (original.company != self.company or original.status not in ('Cancelled', 'Reversed')
                    or getdate(original.start_date) != getdate(self.start_date)
                    or getdate(original.end_date) != getdate(self.end_date)):
                frappe.throw(_('Replacement payroll must reference a cancelled or reversed payroll for the same company and dates.'))
        self._validate_status_change()

    def _validate_duplicate(self):
        if self.payroll_type != "Regular":
            return
        employee_gateway.get_doc("Company", self.company, for_update=True)
        rows = frappe.db.get_values(
            "Payroll Entry",
            filters={
                "company": self.company,
                "start_date": ["<=", self.end_date],
                "end_date": [">=", self.start_date],
                "payroll_type": "Regular",
                "name": ["!=", self.name or ""],
            },
            fieldname=["name", "status", "start_date", "end_date", "attendance_period"],
            as_dict=True,
            for_update=True,
        )
        from sr_hrms.services.attendance.period_scope import employees, intersects
        from sr_hrms.services.payroll_coverage import scope
        selected = scope(self)
        rows = [row for row in rows if intersects(selected, scope(employee_gateway.get_doc('Payroll Entry', row.name)))]
        active = [row.name for row in rows if row.status not in {"Cancelled", "Reversed"}]
        if active:
            frappe.throw(
                _("Payroll Entry already exists for this company and period: {0}.").format(active[0])
            )
        same_period = [row for row in rows if getdate(row.start_date) == getdate(self.start_date)
                       and getdate(row.end_date) == getdate(self.end_date)]
        if same_period and not self.replaces_payroll_entry:
            frappe.throw(_("Create a replacement from the reversed or cancelled Payroll Entry."))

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
            frappe.throw(_("Use Employee Separation for final settlement after submitting the final-month salary slip."))
        if self.payroll_type != "Regular":
            frappe.throw(_("Off-cycle, Adjustment and Full and Final calculations are not implemented. "
                           "Use a reviewed replacement Regular payroll for corrections."))
        if self.status not in {"Draft", "Calculated"}:
            frappe.throw(_("Salary days can only be calculated for Draft or Calculated payroll entries."))
        validate_monthly_payroll_dates(self)
        self._validate_attendance_period_closed()
        self._validate_no_pending_requests()
        employees = self._employees_for_payroll()
        if not employees:
            frappe.throw(_("No eligible employees found for this payroll. Check the department and employee setup."))
        self.employees = []
        for employee in employees:
            detail = calculate_employee_payroll_detail(employee.name, self)
            if detail:
                self.append("employees", detail)
        self.flags.workflow_action = True
        self.status = "Calculated"
        from sr_hrms.services.payroll_readiness import enforce
        enforce(self)
        self._update_totals()
        self.save(ignore_permissions=True)
        return [row.employee for row in self.employees]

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
        if not self.employees:
            frappe.throw(_("Calculate salary days for eligible employees before generating salary slips."))
        if self.get('attendance_period'):
            from sr_hrms.services.attendance.period_scope import payroll_period, employees
            selected = employees(payroll_period(self, closed=True))
            allowed = {row.name for row in self._employees_for_payroll()} if selected is not None else None
            if allowed is not None and any(row.employee not in allowed for row in self.employees):
                frappe.throw(_('Payroll rows contain an employee outside the selected attendance period.'))
        if self.get('custom_sr_attendance_coverage'):
            from sr_hrms.services.payroll_coverage import validate, scope
            validate(self)
            if {row.employee for row in self.employees} != scope(self):
                frappe.throw(_('Payroll rows must match the saved employee selection.'))
        from sr_hrms.services.payroll_readiness import enforce
        enforce(self)
        created = []
        for row in self.employees:
            if employee_gateway.exists("Salary Slip", {"payroll_entry": self.name, "employee": row.employee}):
                continue
            slip = employee_gateway.get_doc(
                {
                    "doctype": "Salary Slip",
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
        from sr_hrms.services.payroll_readiness import enforce
        enforce(self, verify=True)
        slips = employee_gateway.get_all("Salary Slip", filters={"payroll_entry": self.name}, pluck="name")
        if not slips:
            frappe.throw(_("Generate Salary Slips before submitting payroll."))
        for slip_name in slips:
            slip = employee_gateway.get_doc("Salary Slip", slip_name)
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
        from sr_hrms.services.payroll_center import inside
        approved_return = self.status == 'Approved' and inside.get() == self.name
        if (self.status not in {"Generated", "Reviewed"} and not approved_return) or not (reason or "").strip():
            frappe.throw(_("A Generated or Reviewed payroll and a reason are required."))
        slips = employee_gateway.get_all("Salary Slip", filters={"payroll_entry": self.name}, pluck="name")
        for slip_name in slips:
            slip = employee_gateway.get_doc("Salary Slip", slip_name)
            if slip.status != "Draft":
                frappe.throw(_("Submitted Salary Slip {0} prevents withdrawal.").format(slip_name))
            slip.flags.payroll_withdrawal = True
            from sr_hrms.services.record_lifecycle import delete_payroll_draft
            delete_payroll_draft(slip, reason)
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
        self._lock_saved_action()
        from sr_hrms.services.payroll_demo import require_completed_month
        require_completed_month(self.end_date)
        require_company_payroll_manager(self.company)
        if self.status != "Submitted":
            frappe.throw(_("Only Submitted Payroll Entries can be marked paid and locked."))
        from sr_hrms.services.payroll_readiness import enforce
        enforce(self, verify=True)
        self.flags.workflow_action = True
        self.status = "Paid/Locked"
        self.locked_by = frappe.session.user
        self.locked_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reverse_payroll(self, reason):
        self._lock_saved_action()
        require_company_payroll_manager(self.company)
        if self.status != "Submitted" or not (reason or "").strip():
            frappe.throw(_("A Submitted unpaid payroll and a reversal reason are required."))
        for slip_name in employee_gateway.get_all("Salary Slip", filters={"payroll_entry": self.name}, pluck="name"):
            slip = employee_gateway.get_doc("Salary Slip", slip_name)
            if slip.status == "Submitted":
                slip.flags.payroll_reversal = True
                slip.cancel_slip()
        self.flags.workflow_action = True
        self.status = "Reversed"
        self.change_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def create_replacement(self, reason=None):
        self._lock_saved_action()
        require_company_payroll_manager(self.company)
        if self.status not in {"Reversed", "Cancelled"}:
            frappe.throw(_("Only Reversed or Cancelled Payroll Entries can be replaced."))
        replacement = employee_gateway.get_doc(
            {
                "doctype": "Payroll Entry",
                "company": self.company,
                "payroll_period": self.payroll_period,
                "attendance_period": self.get('attendance_period'),
                "custom_sr_attendance_coverage": self.get("custom_sr_attendance_coverage"),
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
        self._lock_saved_action()
        require_company_payroll_manager(self.company)
        if self.status != "Submitted":
            frappe.throw(_("Only Submitted Payroll Entries can be cancelled."))
        if company_payroll_settings(self.company).configurable_engine_enabled:
            frappe.throw(_("Use Reverse Payroll for submitted configurable payroll."))
        for slip_name in employee_gateway.get_all("Salary Slip", filters={"payroll_entry": self.name}, pluck="name"):
            slip = employee_gateway.get_doc("Salary Slip", slip_name)
            if slip.status == "Submitted":
                slip.flags.payroll_reversal = True
                slip.cancel_slip()
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self._update_totals()
        self.save(ignore_permissions=True)

    def _validate_no_pending_requests(self):
        from sr_hrms.services.attendance.period_scope import employees, employee_filter
        from sr_hrms.services.payroll_coverage import scope
        selected = scope(self)
        if self.employee: selected = {self.employee}
        permission_filters = dict(company=self.company, status='Pending Approval',
            attendance_date=['between', [self.start_date, self.end_date]])
        permission_filters.update(employee_filter(selected))
        if frappe.db.exists('Attendance Permission Request', permission_filters):
            frappe.throw('Review pending Attendance Permission requests before payroll.')
        pending_checks = (
            (
                "Leave Application",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.end_date],
                    "to_date": [">=", self.start_date],
                },
            ),
            (
                "Attendance Request",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.end_date],
                    "to_date": [">=", self.start_date],
                },
            ),
            (
                "Attendance Regularization",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "attendance_date": ["between", [self.start_date, self.end_date]],
                },
            ),
            (
                "Holiday Work Request",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "work_date": ["between", [self.start_date, self.end_date]],
                },
            ),
            (
                "Additional Salary",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "payroll_date": ["between", [self.start_date, self.end_date]],
                },
            ),
        )
        for doctype, filters in pending_checks:
            filters.update(employee_filter(selected))
            if employee_gateway.exists(doctype, filters):
                frappe.throw(_("{0} has pending records for this payroll period.").format(doctype))

    def _validate_attendance_period_closed(self):
        if self.get('custom_sr_attendance_coverage'):
            from sr_hrms.services.payroll_coverage import validate
            validate(self)
            return
        from sr_hrms.services.attendance.period_scope import payroll_period, employees
        if self.get('attendance_period'):
            payroll_period(self, closed=True)
            return
        periods = employee_gateway.get_all(
            "Attendance Period",
            {
                "company": self.company,
                "from_date": ["<=", self.start_date],
                "to_date": [">=", self.end_date],
                "status": "Closed",
            },
            pluck='name',
        )
        if not any(employees(name) is None for name in periods):
            frappe.throw(_("Close the covering Attendance Period before calculating payroll."))

    def _employees_for_payroll(self):
        if self.get('custom_sr_attendance_coverage'):
            from sr_hrms.services.payroll_coverage import validate, scope
            validate(self)
            return frappe.get_all('Employee', filters={'company': self.company, 'name': ['in', sorted(scope(self))]}, fields=['name', 'employee_name as full_name'])
        if self.get('attendance_period'):
            from sr_hrms.services.attendance.period_scope import payroll_period, employees
            selected = employees(payroll_period(self, closed=True))
            if selected is not None:
                names = {self.employee} if self.employee else selected
                filters = {'company': self.company, 'name': ['in', sorted(names)]}
                if self.department: filters['department'] = self.department
                rows = frappe.get_all('Employee', filters=filters,
                    fields=['name', 'employee_name as full_name', 'custom_sr_status'])
                if any(row.custom_sr_status == 'Pending Onboarding' for row in rows):
                    frappe.throw(_('Complete employee onboarding before generating payroll.'))
                return rows
        if self.employee:
            if employee_gateway.get_value('Employee HRO', self.employee, 'status') == 'Pending Onboarding':
                frappe.throw(_('Complete employee onboarding before generating payroll.'))
            return [
                frappe._dict(
                    name=self.employee,
                    full_name=employee_gateway.get_value("Employee HRO", self.employee, "full_name"),
                )
            ]
        filters = {"company": self.company, "status": ["!=", "Pending Onboarding"]}
        if self.department:
            filters["department"] = self.department
        employees = {
            row.name: row
            for row in employee_gateway.get_all(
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
        for parent in employee_gateway.get_all(
            "Employee Company History HRO",
            filters=history_filters,
            pluck="parent",
            limit_page_length=0,
        ):
            if parent not in employees and employee_gateway.get_value('Employee HRO', parent, 'status') != 'Pending Onboarding':
                employees[parent] = frappe._dict(
                    name=parent,
                    full_name=employee_gateway.get_value("Employee HRO", parent, "full_name"),
                )
        return list(employees.values())

    def _update_totals(self):
        rows = employee_gateway.get_all(
            "Salary Slip",
            filters={"payroll_entry": self.name, "status": ["!=", "Cancelled"]},
            fields=["gross_pay", "total_deduction", "net_pay"],
            limit_page_length=0,
        )
        self.total_employees = len(rows) if rows else len(self.employees or [])
        self.total_gross_pay = flt(sum(row.gross_pay or 0 for row in rows), 2)
        self.total_deductions = flt(sum(row.total_deduction or 0 for row in rows), 2)
        self.total_net_pay = flt(sum(row.net_pay or 0 for row in rows), 2)

    def on_trash(self):
        if self.status in {"Submitted", "Paid/Locked", "Reviewed", "Approved"}:
            frappe.throw(_("Reverse or cancel this payroll through its workflow before deletion. Paid payroll remains locked."))
        if not can_manage_operational_document(self):
            frappe.throw(_("Payroll Entries cannot be deleted; cancel them instead."), frappe.PermissionError)
