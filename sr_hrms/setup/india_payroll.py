from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import get_first_day, getdate, today

from sr_hrms.services.payroll import require_company_payroll_manager

EPFO_REFERENCE = "https://www.epfindia.gov.in/site_docs/PDFs/MiscPDFs/ContributionRate.pdf"
ESIC_REFERENCE = "https://www.esic.gov.in/attachments/publicationfile/6f673bcd3d6110170f790d2909767b4f.pdf"
TAX_REFERENCE = "https://www.incometax.gov.in/iec/foportal/help/individual/return-applicable-1"
BONUS_REFERENCE = "https://labour.gov.in/sites/default/files/the_payment_of_bonus_act_1965_0.pdf"


@frappe.whitelist(methods=["POST"])
def create_india_payroll_template(company, effective_from=None):
    """Create editable draft rules; no statutory rule is activated automatically."""
    require_company_payroll_manager(company)
    if not employee_gateway.exists("Company", company):
        frappe.throw(_("Company {0} does not exist.").format(company))
    effective_from = getdate(effective_from or get_first_day(today()))
    settings = _ensure_settings(company)

    component_specs = {
        "BASIC": ("Basic", "Earning", "Earning"),
        "HRA": ("House Rent Allowance", "Earning", "Earning"),
        "SPECIAL": ("Special Allowance", "Earning", "Earning"),
        "BONUS": ("Bonus / Incentive", "Earning", "Earning"),
        "STATUTORY_BONUS": ("Statutory Bonus", "Earning", "Earning"),
        "OVERTIME": ("Overtime", "Earning", "Earning"),
        "ARREARS": ("Salary Arrears", "Earning", "Earning"),
        "REIMBURSEMENT": ("Reimbursement", "Earning", "Reimbursement"),
        "LEAVE_ENCASHMENT": ("Leave Encashment", "Earning", "Earning"),
        "GRATUITY": ("Gratuity Provision", "Earning", "Employer Contribution"),
        "EPF_EMPLOYEE": ("Employee HRO EPF", "Deduction", "Employee Deduction"),
        "VPF_EMPLOYEE": ("Voluntary PF", "Deduction", "Employee Deduction"),
        "EPF_EMPLOYER": ("Employer EPF", "Earning", "Employer Contribution"),
        "EPS_EMPLOYER": ("Employer EPS", "Earning", "Employer Contribution"),
        "EDLI_EMPLOYER": ("Employer EDLI", "Earning", "Employer Contribution"),
        "ESI_EMPLOYEE": ("Employee HRO ESI", "Deduction", "Employee Deduction"),
        "ESI_EMPLOYER": ("Employer ESI", "Earning", "Employer Contribution"),
        "PROFESSIONAL_TAX": ("Professional Tax", "Deduction", "Employee Deduction"),
        "LWF": ("Labour Welfare Fund", "Deduction", "Employee Deduction"),
        "TDS_NEW": ("TDS - New Regime", "Deduction", "Employee Deduction"),
        "TDS_OLD": ("TDS - Old Regime", "Deduction", "Employee Deduction"),
        "LOAN_RECOVERY": ("Loan / Advance Recovery", "Deduction", "Employee Deduction"),
    }
    components = {code: _ensure_component(company, code, *values) for code, values in component_specs.items()}

    standard_rules = [
        _rule("BASIC", "Basic", components, "Formula", formula="monthly_gross * 0.5"),
        _rule("HRA", "House Rent Allowance", components, "Formula", formula="basic * 0.4"),
        _rule(
            "SPECIAL",
            "Special Allowance",
            components,
            "Formula",
            formula="max(monthly_gross - basic - hra, 0)",
        ),
        _rule("BONUS", "Bonus and Incentive", components, "Manual Input", proration_method="None"),
        _rule(
            "STATUTORY_BONUS",
            "Statutory Bonus",
            components,
            "Formula",
            formula="min(basic, bonus_calculation_ceiling) * bonus_rate / 100",
            condition_expression="monthly_gross <= bonus_eligibility_limit",
            parameters={
                "bonus_calculation_ceiling": 7000,
                "bonus_eligibility_limit": 21000,
                "bonus_rate": 8.33,
            },
            proration_method="Attendance",
            is_statutory=1,
            statutory_reference=BONUS_REFERENCE,
        ),
        _rule(
            "OVERTIME",
            "Overtime",
            components,
            "Quantity x Rate",
            quantity_variable="overtime_hours",
            proration_method="None",
        ),
        _rule("ARREARS", "Salary Arrears", components, "Manual Input", proration_method="None"),
        _rule(
            "REIMBURSEMENT",
            "Approved Reimbursement",
            components,
            "Manual Input",
            proration_method="None",
            affects_gross=0,
            affects_net_pay=1,
            affects_ctc=0,
            affects_taxable_income=0,
        ),
        _rule("LEAVE_ENCASHMENT", "Leave Encashment", components, "Manual Input", proration_method="None"),
        _rule(
            "LOAN_RECOVERY",
            "Loan and Advance Recovery",
            components,
            "Manual Input",
            proration_method="None",
            affects_gross=0,
            affects_net_pay=1,
            affects_ctc=0,
            affects_taxable_income=0,
        ),
        _rule(
            "PROFESSIONAL_TAX",
            "State Professional Tax",
            components,
            "Manual Input",
            proration_method="None",
            is_statutory=1,
            statutory_reference=(
                "State-specific law; configure and approve for the Company Payroll Settings jurisdiction."
            ),
        ),
        _rule(
            "LWF",
            "State Labour Welfare Fund",
            components,
            "Manual Input",
            proration_method="None",
            is_statutory=1,
            statutory_reference=(
                "State-specific law; configure and approve for the Company Payroll Settings jurisdiction."
            ),
        ),
    ]
    statutory_rules = [
        _rule(
            "EPF_EMPLOYEE",
            "Employee HRO EPF",
            components,
            "Formula",
            formula="min(basic, pf_wage_limit) * pf_employee_rate / 100",
            parameters={"pf_wage_limit": 15000, "pf_employee_rate": 12},
            is_statutory=1,
            statutory_reference=EPFO_REFERENCE,
            affects_gross=0,
            affects_net_pay=1,
            affects_ctc=0,
            affects_taxable_income=0,
        ),
        _rule(
            "EPF_EMPLOYER",
            "Employer EPF",
            components,
            "Formula",
            formula="min(basic, pf_wage_limit) * epf_employer_rate / 100",
            parameters={"pf_wage_limit": 15000, "epf_employer_rate": 3.67},
            is_statutory=1,
            statutory_reference=EPFO_REFERENCE,
            affects_gross=0,
            affects_net_pay=0,
            affects_ctc=1,
            affects_taxable_income=0,
        ),
        _rule(
            "VPF_EMPLOYEE",
            "Voluntary PF",
            components,
            "Formula",
            formula="min(basic, pf_wage_limit) * vpf_rate / 100",
            parameters={"pf_wage_limit": 15000, "vpf_rate": 0},
            condition_expression="vpf_rate > 0",
            is_statutory=1,
            statutory_reference=EPFO_REFERENCE,
            affects_gross=0,
            affects_net_pay=1,
            affects_ctc=0,
            affects_taxable_income=0,
        ),
        _rule(
            "EPS_EMPLOYER",
            "Employer EPS",
            components,
            "Formula",
            formula="min(basic, pf_wage_limit) * eps_employer_rate / 100",
            parameters={"pf_wage_limit": 15000, "eps_employer_rate": 8.33},
            is_statutory=1,
            statutory_reference=EPFO_REFERENCE,
            affects_gross=0,
            affects_net_pay=0,
            affects_ctc=1,
            affects_taxable_income=0,
        ),
        _rule(
            "EDLI_EMPLOYER",
            "Employer EDLI",
            components,
            "Formula",
            formula="min(basic, pf_wage_limit) * edli_rate / 100",
            parameters={"pf_wage_limit": 15000, "edli_rate": 0.5},
            is_statutory=1,
            statutory_reference=EPFO_REFERENCE,
            affects_gross=0,
            affects_net_pay=0,
            affects_ctc=1,
            affects_taxable_income=0,
        ),
        _rule(
            "ESI_EMPLOYEE",
            "Employee HRO ESI",
            components,
            "Formula",
            formula="gross * esi_employee_rate / 100 if esi_eligibility_wages <= esi_wage_limit else 0",
            parameters={"esi_wage_limit": 21000, "esi_employee_rate": 0.75},
            is_statutory=1,
            statutory_reference=ESIC_REFERENCE,
            affects_gross=0,
            affects_net_pay=1,
            affects_ctc=0,
            affects_taxable_income=0,
            proration_method="None",
        ),
        _rule(
            "ESI_EMPLOYER",
            "Employer ESI",
            components,
            "Formula",
            formula="gross * esi_employer_rate / 100 if esi_eligibility_wages <= esi_wage_limit else 0",
            parameters={"esi_wage_limit": 21000, "esi_employer_rate": 3.25},
            is_statutory=1,
            statutory_reference=ESIC_REFERENCE,
            affects_gross=0,
            affects_net_pay=0,
            affects_ctc=1,
            affects_taxable_income=0,
            proration_method="None",
        ),
        _rule(
            "GRATUITY",
            "Gratuity Provision",
            components,
            "Formula",
            formula="basic * gratuity_rate / 100",
            parameters={"gratuity_rate": 4.81},
            is_statutory=1,
            statutory_reference=(
                "Draft accounting provision; validate eligibility and final-settlement "
                "treatment before approval."
            ),
            affects_gross=0,
            affects_net_pay=0,
            affects_ctc=1,
            affects_taxable_income=0,
        ),
        _tds_rule("TDS_NEW", "TDS - New Regime", components, _new_regime_slabs(), effective_from),
        _tds_rule("TDS_OLD", "TDS - Old Regime", components, _old_regime_slabs(), effective_from),
    ]
    created_rules = [_ensure_rule(company, effective_from, spec) for spec in standard_rules + statutory_rules]
    structure = _ensure_structure(company, components)
    return {
        "settings": settings.name,
        "salary_structure": structure.name,
        "components": list(components.values()),
        "rules": [rule.name for rule in created_rules],
        "message": _(
            "Draft statutory rules require independent payroll/legal review and maker-checker approval."
        ),
    }


def _ensure_settings(company):
    if employee_gateway.exists("Company Payroll Settings", company):
        return employee_gateway.get_doc("Company Payroll Settings", company)
    return employee_gateway.get_doc(
        {
            "doctype": "Company Payroll Settings",
            "company": company,
            "currency": employee_gateway.get_value("Company", company, "default_currency") or "INR",
            "company_state": employee_gateway.get_value("Company", company, "state"),
            "maker_checker_required": 1,
            "configurable_engine_enabled": 1,
        }
    ).insert(ignore_permissions=True)


def _ensure_component(company, code, label, component_type, category):
    name = employee_gateway.get_value("Salary Component", {"company": company, "component_name": label}, "name")
    if name:
        return name
    return (
        employee_gateway.get_doc(
            {
                "doctype": "Salary Component",
                "company": company,
                "component_name": label,
                "component_type": component_type,
                "payroll_category": category,
                "abbr": code,
                "depends_on_payment_days": 0,
                "is_basic": int(code == "BASIC"),
                "is_statutory": int(
                    code.startswith(("EPF", "EPS", "EDLI", "ESI", "TDS", "VPF"))
                    or code in {"PROFESSIONAL_TAX", "LWF", "GRATUITY", "STATUTORY_BONUS"}
                ),
                "is_taxable": int(category == "Earning"),
            }
        )
        .insert(ignore_permissions=True)
        .name
    )


def _rule(code, label, components, method, **values):
    data = {
        "template_code": code,
        "rule_name": label,
        "salary_component": components[code],
        "category": _category_for_code(code),
        "calculation_method": method,
        "proration_method": "Attendance",
        "affects_gross": 1,
        "affects_net_pay": int(_category_for_code(code) == "Employee Deduction"),
        "affects_ctc": int(_category_for_code(code) != "Employee Deduction"),
        "affects_taxable_income": int(_category_for_code(code) == "Earning"),
        "change_reason": "Draft India payroll template; validate before approval.",
    }
    data.update(values)
    return data


def _category_for_code(code):
    if code in {
        "EPF_EMPLOYEE",
        "VPF_EMPLOYEE",
        "ESI_EMPLOYEE",
        "PROFESSIONAL_TAX",
        "LWF",
        "TDS_NEW",
        "TDS_OLD",
        "LOAN_RECOVERY",
    }:
        return "Employee Deduction"
    if code in {"EPF_EMPLOYER", "EPS_EMPLOYER", "EDLI_EMPLOYER", "ESI_EMPLOYER", "GRATUITY"}:
        return "Employer Contribution"
    if code == "REIMBURSEMENT":
        return "Reimbursement"
    return "Earning"


def _tds_rule(code, label, components, slabs, effective_from):
    spec = _rule(
        code,
        label,
        components,
        "Slab Based",
        calculation_base=(
            "annual_projected_taxable_income"
        ),
        slab_mode="Progressive",
        post_calculation_formula=(
            "max(if(annual_projected_taxable_income <= rebate_limit, 0, "
            "if(marginal_relief_enabled, min(calculated_amount, annual_projected_taxable_income - rebate_limit), calculated_amount)) "
            "* (1 + surcharge_rate / 100) * (1 + cess_rate / 100) "
            "- previous_employer_tds - tds_deducted_ytd, 0) / months_remaining"
        ),
        parameters={"rebate_limit": 1200000 if code == "TDS_NEW" else 500000, "cess_rate": 4,
                    "marginal_relief_enabled": 1 if code == 'TDS_NEW' else 0},
        slabs=slabs,
        condition_expression="new_regime" if code == "TDS_NEW" else "old_regime",
        proration_method="None",
        is_statutory=1,
        statutory_reference=TAX_REFERENCE,
        affects_gross=0,
        affects_net_pay=1,
        affects_ctc=0,
        affects_taxable_income=0,
    )
    spec["effective_from"] = effective_from
    return spec


def _new_regime_slabs():
    return [
        {"from_amount": 0, "to_amount": 400000, "rate": 0},
        {"from_amount": 400000, "to_amount": 800000, "rate": 5},
        {"from_amount": 800000, "to_amount": 1200000, "rate": 10},
        {"from_amount": 1200000, "to_amount": 1600000, "rate": 15},
        {"from_amount": 1600000, "to_amount": 2000000, "rate": 20},
        {"from_amount": 2000000, "to_amount": 2400000, "rate": 25},
        {"from_amount": 2400000, "rate": 30},
    ]


def _old_regime_slabs():
    return [
        {"from_amount": 0, "to_amount": 250000, "rate": 0},
        {"from_amount": 250000, "to_amount": 500000, "rate": 5},
        {"from_amount": 500000, "to_amount": 1000000, "rate": 20},
        {"from_amount": 1000000, "rate": 30},
    ]


def _ensure_rule(company, effective_from, spec):
    existing = employee_gateway.get_value(
        "Payroll Rule",
        {"company": company, "template_code": spec["template_code"], "effective_from": effective_from},
        "name",
    )
    if existing:
        return employee_gateway.get_doc("Payroll Rule", existing)
    data = {
        "doctype": "Payroll Rule",
        "company": company,
        "effective_from": spec.pop("effective_from", effective_from),
        **spec,
    }
    data["parameters"] = [
        {"parameter_name": key, "value": value} for key, value in data.pop("parameters", {}).items()
    ]
    data["slabs"] = data.pop("slabs", [])
    return employee_gateway.get_doc(data).insert(ignore_permissions=True)


def _ensure_structure(company, components):
    name = employee_gateway.get_value(
        "Salary Structure", {"company": company, "structure_name": "India Configurable Payroll"}, "name"
    )
    if name:
        return employee_gateway.get_doc("Salary Structure", name)
    earning_codes = [
        "BASIC",
        "HRA",
        "SPECIAL",
        "BONUS",
        "STATUTORY_BONUS",
        "OVERTIME",
        "ARREARS",
        "REIMBURSEMENT",
        "LEAVE_ENCASHMENT",
        "GRATUITY",
        "EPF_EMPLOYER",
        "EPS_EMPLOYER",
        "EDLI_EMPLOYER",
        "ESI_EMPLOYER",
    ]
    deduction_codes = [
        "EPF_EMPLOYEE",
        "VPF_EMPLOYEE",
        "ESI_EMPLOYEE",
        "PROFESSIONAL_TAX",
        "LWF",
        "TDS_NEW",
        "LOAN_RECOVERY",
    ]
    return employee_gateway.get_doc(
        {
            "doctype": "Salary Structure",
            "company": company,
            "structure_name": "India Configurable Payroll",
            "currency": employee_gateway.get_value("Company", company, "default_currency") or "INR",
            "earnings": [
                {
                    "salary_component": components[code],
                    "component_type": "Earning",
                    "rule_mode": "Approved Payroll Rule",
                }
                for code in earning_codes
            ],
            "deductions": [
                {
                    "salary_component": components[code],
                    "component_type": "Deduction",
                    "rule_mode": "Approved Payroll Rule",
                }
                for code in deduction_codes
            ],
        }
    ).insert(ignore_permissions=True)
