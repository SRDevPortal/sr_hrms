from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
from datetime import date

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, flt, cint
from sr_hrms.services.payroll import set_payroll_display_currency

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_date_range,
    validate_employee_immutable,
)


class EmployeePayrollProfile(Document):
    def before_validate(self):
        set_employee_details(self)
        set_payroll_display_currency(self)
        self.pf_calculation_method = self.pf_calculation_method or 'Percentage'
        for field in ("pf_percent", "pf_fixed_amount", "pf_wage_limit", "tds_monthly_amount"):
            self.set(field, flt(self.get(field)))
        for field in ("pf_applicable", "pf_wage_limit_applicable", "tds_applicable",
                      "professional_tax_applicable", "esi_applicable"):
            self.set(field, cint(self.get(field)))

    def validate(self):
        validate_employee_immutable(self)
        validate_date_range(self.effective_from, self.effective_to, "Effective From", "Effective To")
        if (self.pf_percent or 0) < 0:
            frappe.throw(_("PF Percent cannot be negative."))
        if (self.pf_wage_limit or 0) < 0:
            frappe.throw(_("PF Wage Limit cannot be negative."))
        if (self.tds_monthly_amount or 0) < 0:
            frappe.throw(_("TDS Monthly Amount cannot be negative."))
        if self.pf_calculation_method == 'Fixed Amount':
            if self.pf_fixed_amount < 0:
                frappe.throw(_("Monthly employee PF amount cannot be negative."))
            self.pf_wage_limit_applicable = 0
        if self.pf_applicable and self.pf_calculation_method != 'Fixed Amount' and (self.pf_percent or 0) <= 0:
            frappe.throw(_("Enter an explicit PF Percent when PF is applicable."))
        if self.pf_applicable and self.pf_wage_limit_applicable and (self.pf_wage_limit or 0) <= 0:
            frappe.throw(_("Enter an explicit PF Wage Limit when the limit is applicable."))
        if not self.pf_applicable:
            self.pf_wage_limit_applicable = 0
        if not self.tds_applicable:
            self.tds_monthly_amount = 0
        self._validate_overlap()

    def _validate_overlap(self):
        if self.status != "Active":
            return
        proposed_start = getdate(self.effective_from)
        proposed_end = getdate(self.effective_to) if self.effective_to else date.max
        rows = employee_gateway.get_all(
            "Employee Payroll Profile",
            filters={
                "employee": self.employee,
                "status": "Active",
                "name": ["!=", self.name or ""],
            },
            fields=["name", "effective_from", "effective_to"],
            limit_page_length=0,
        )
        for row in rows:
            existing_start = getdate(row.effective_from)
            existing_end = getdate(row.effective_to) if row.effective_to else date.max
            if proposed_start <= existing_end and existing_start <= proposed_end:
                frappe.throw(_("This payroll profile overlaps with {0}.").format(row.name))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Employee HRO Payroll Profiles cannot be deleted; mark them Inactive instead."),
                frappe.PermissionError,
            )
