"""HR HRO salary register with salary, benefits and deduction breakdowns.

This is a read-only export of saved slips, never a second payroll calculator.
"""

import re

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import flt, getdate

from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.single_company import effective_roles


HEADERS = (
    "SR", "Emp ID", "Employee HRO Name", "Designation", "Date of Joining",
    "Bank Account No.", "IFSC Code", "Bank Name", "UAN",
    "Month Days", "Paid Leave Days", "Unpaid Days", "Payable Days",
    "Comp-off Earned (Days)", "Comp-off Used (Days)", "Comp-off Balance (Days)",
    "Monthly Gross", "Monthly Basic", "Monthly HRA", "Monthly Other Allowances",
    "Earned Basic", "Earned HRA", "Earned Other Allowances",
    "Holiday HRO / Weekly-off Extra Pay", "Leave Encashment", "Arrears", "Other Earnings",
    "Gross Earnings", "Reimbursements / Other Net Additions",
    "Employee HRO PF", "TDS", "Other Deductions", "Total Deductions",
    "Employer PF (Informational)", "Net Payable", "Salary Slip", "Bonus", "Loan Recovery",
)
DETAIL_HEADERS = ("Emp ID", "Employee HRO Name", "Salary Slip", "Section", "Component",
                  "Category", "Monthly Amount", "Amount", "Included in Gross",
                  "Affects Net Pay", "Source Record", "Calculation")
EXPORT_STATUSES = {"Generated", "Reviewed", "Approved", "Submitted", "Paid/Locked"}


@frappe.whitelist(methods=["GET"])
def download_salary_excel(payroll_entry):
    entry = employee_gateway.get_doc("Payroll Entry", payroll_entry)
    require_company_payroll_manager(entry.company)
    if frappe.session.user != "Administrator" and "HR Manager HRO" not in effective_roles():
        frappe.throw(_("Only HR HRO and Admin HRO can download the salary register."), frappe.PermissionError)
    entry.check_permission("read")
    if entry.status not in EXPORT_STATUSES or entry.payroll_type != "Regular":
        frappe.throw(_("Generate salary slips before downloading the salary Excel file."))
    names = employee_gateway.get_all("Salary Slip", filters={
        "payroll_entry": entry.name, "company": entry.company,
        "status": ["in", ["Draft", "Submitted"]],
    }, pluck="name", order_by="employee asc")
    if not names:
        frappe.throw(_("No generated salary slips are available for this payroll."))
    rows, details = [], []
    for index, name in enumerate(names, 1):
        slip = employee_gateway.get_doc("Salary Slip", name)
        slip.check_permission("read")
        employee = employee_gateway.get_value("Employee HRO", {"name": slip.employee, "company": entry.company},
            ["employee_code", "full_name", "designation", "current_company_joining_date",
             "original_joining_date", "bank_account_number", "ifsc", "bank_name", "uan"], as_dict=True)
        if not employee:
            frappe.throw(_("Employee HRO is not available in this payroll company."), frappe.PermissionError)
        # Password fields contain masks in SQL; only the authorized HR HRO endpoint decrypts them.
        employee_doc = employee_gateway.get_doc("Employee HRO", slip.employee)
        for field in ("bank_account_number", "uan"):
            employee[field] = employee_doc.get_password(field, raise_exception=False) or ""
        if employee.designation:
            employee.designation = frappe.get_cached_value(
                "Designation", employee.designation, "designation_name") or employee.designation
        rows.append(salary_row(index, slip, employee))
        for section in ("earnings", "deductions"):
            for line in slip.get(section):
                details.append([employee.employee_code or slip.employee, slip.employee_name,
                    slip.name, section.title(), line.component_name or line.salary_component,
                    ("Employee Deduction" if section == "deductions" and not line.payroll_rule
                     else line.payroll_category),
                    None if section == "deductions" else flt(line.monthly_amount, 2), flt(line.amount, 2),
                    "Yes" if line.affects_gross else "No",
                    "Yes" if line.affects_gross or line.affects_net_pay else "No",
                    line.holiday_work_request or line.leave_settlement or line.payroll_rule or "",
                    component_explanation(slip, line)])
    filename = re.sub(r"[^\w.-]+", "_", f"Salary_{entry.company}_{entry.start_date}_{entry.end_date}")
    frappe.local.response.filename = filename + ".xlsx"
    frappe.local.response.filecontent = build_salary_workbook(rows, details, entry)
    frappe.local.response.type = "binary"
    frappe.local.response.display_content_as = "attachment"


def component_kind(row):
    if row.get("holiday_work_request"):
        return "holiday_extra"
    if row.get("leave_settlement"):
        return "leave_encashment"
    component = frappe.get_cached_doc("Salary Component", row.salary_component)
    code = (component.get("abbr") or "").upper()
    label = (row.component_name or component.component_name or "").lower()
    if component.get("is_basic") or code == "BASIC":
        return "basic"
    if code in {"HRA", "DHRA"} or "house rent allowance" in label or label == "hra":
        return "hra"
    if code == "ARREARS" or "arrear" in label:
        return "arrears"
    if code == "EPF_EMPLOYER" or label == "employer epf":
        return "employer_pf"
    if "leave encashment" in label:
        return "leave_encashment"
    if "bonus" in label or "incentive" in label:
        return "bonus"
    if "loan" in label or "advance recovery" in label:
        return "loan"
    if not row.get("depends_on_payment_days"):
        return "extra"
    return "other"


def salary_row(index, slip, employee):
    monthly = dict(basic=0, hra=0, other=0)
    earned = dict(basic=0, hra=0, other=0, arrears=0, holiday_extra=0, leave_encashment=0, bonus=0)
    loan = 0
    employer_pf = 0
    has_employer_pf = False
    for line in [*slip.earnings, *slip.deductions]:
        kind = component_kind(line)
        if line in slip.deductions and kind == "loan":
            loan += flt(line.amount)
        if kind == "employer_pf":
            employer_pf += flt(line.amount)
            has_employer_pf = True
        if line not in slip.earnings or not line.affects_gross:
            continue
        if kind in earned:
            earned[kind] += flt(line.amount)
        if kind in monthly:
            monthly[kind] += flt(line.monthly_amount)
    if not has_employer_pf:
        employer_pf = flt(slip.pf_employer_contribution)
    # Mixed structures contain multiple full monthly rates. Do not sum them as one rate.
    rates = [None, None, None] if slip.salary_basis == "Effective-dated Mixed" else [
        flt(monthly[key], 2) for key in ("basic", "hra", "other")
    ]
    joined = employee.current_company_joining_date or employee.original_joining_date
    gross = flt(slip.gross_pay, 2)
    deductions = flt(slip.total_deduction, 2)
    other_earnings = flt(gross - sum(earned.values()), 2)
    additions = flt(slip.net_pay - gross + deductions, 2)
    return [
        index, employee.employee_code or slip.employee, slip.employee_name or employee.full_name,
        employee.designation or "", getdate(joined) if joined else None,
        employee.bank_account_number or "", employee.ifsc or "", employee.bank_name or "", employee.uan or "",
        flt(slip.payroll_month_days), flt(slip.paid_leave_days), flt(slip.unpaid_days), flt(slip.payable_days),
        flt(slip.comp_off_earned), flt(slip.comp_off_used), flt(slip.comp_off_balance), flt(slip.monthly_gross, 2),
        *rates, flt(earned["basic"], 2), flt(earned["hra"], 2), flt(earned["other"], 2),
        flt(earned["holiday_extra"], 2), flt(earned["leave_encashment"], 2), flt(earned["arrears"], 2),
        other_earnings, gross, additions, flt(slip.pf_employee_contribution, 2), flt(slip.tds_amount, 2),
        flt(deductions - flt(slip.pf_employee_contribution) - flt(slip.tds_amount) - loan, 2), deductions,
        flt(employer_pf, 2), flt(slip.net_pay, 2), slip.name, flt(earned['bonus'], 2), flt(loan, 2),
    ]


def component_explanation(slip, line):
    """Explain saved results, never recalculate historical slips from current profiles."""
    if line.calculation_explanation:
        return line.calculation_explanation
    component = frappe.get_cached_doc("Salary Component", line.salary_component)
    amount = flt(line.amount)
    if component.get("is_pf"):
        if not amount:
            return "No employee PF deducted in this saved slip."
        wages = flt(slip.pf_wages)
        if wages:
            rate = amount / wages * 100
            return (f"Saved PF wages {wages:,.2f} x {rate:g}% = {amount:,.2f}. "
                    "PF wages already include the applicable wage cap and attendance proration.")
        return f"Employee HRO PF deducted: {amount:,.2f}. Refer to the saved payroll calculation."
    if component.get("is_tds"):
        return f"Fixed monthly TDS from the payroll profile, saved on this slip: {amount:,.2f}."
    if line.formula:
        explanation = f"Monthly formula: {line.formula}."
        if line.depends_on_payment_days:
            explanation += (f" Monthly {flt(line.monthly_amount):,.2f} x saved proration factor "
                            f"{flt(slip.salary_proration_factor):.6f}; earned {amount:,.2f}.")
        return explanation
    return f"Saved {'deduction' if line.component_type == 'Deduction' else 'earning'}: {amount:,.2f}."


def build_salary_workbook(rows, details=None, entry=None):
    from sr_hrms.services.salary_workbook import build_workbook
    return build_workbook(rows, details, entry, HEADERS)
