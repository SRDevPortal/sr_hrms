from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP, Decimal

import frappe
from sr_hrms.services import employee_gateway, payroll_preview_reads
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate

CORE_VARIABLES = {
    "annual_ctc",
    "monthly_gross",
    "base_salary",
    "basic",
    "hra",
    "gross",
    "esi_applicable",
    "esi_eligibility_wages",
    "taxable_income",
    "payable_days",
    "month_days",
    "payroll_month_days",
    "working_days",
    "scheduled_working_days",
    "calendar_days",
    "salary_proration_factor",
    "calendar_proration_factor",
    "overtime_hours",
    "leave_without_pay_days",
    "absent_days",
    "calculated_amount",
    "annual_exemptions",
    "annual_deductions",
    "standard_deduction",
    "previous_employer_income",
    "previous_employer_tds",
    "tds_deducted_ytd",
    "taxable_income_ytd",
    "tds_applicable",
    "annual_projected_taxable_income",
    "months_remaining",
    "surcharge_rate",
    "new_regime",
    "old_regime",
}
SAFE_FUNCTIONS = {"min", "max", "round", "if_"}
ROUNDING = {
    "Half Up": ROUND_HALF_UP,
    "Half Even": ROUND_HALF_EVEN,
    "Up": ROUND_UP,
    "Down": ROUND_DOWN,
}


@dataclass
class RuleResult:
    monthly_amount: float
    amount: float
    explanation: str
    snapshot: str
    category: str
    affects_gross: bool
    affects_net_pay: bool
    affects_ctc: bool
    affects_taxable_income: bool
    pf_wages: float | None = None


def company_payroll_settings(company):
    if employee_gateway.exists("Company Payroll Settings", company):
        return employee_gateway.get_doc("Company Payroll Settings", company)
    return frappe._dict(
        company=company,
        currency=employee_gateway.get_value("Company", company, "default_currency") or "INR",
        salary_basis="Monthly Gross",
        proration_basis="Calendar Days",
        fixed_month_days=30,
        rounding_method="Half Up",
        decimal_precision=2,
        allow_negative_net_pay=0,
        maker_checker_required=0,
        configurable_engine_enabled=0,
    )


def allowed_names_for_rule(rule):
    names = set(CORE_VARIABLES)
    names.update(row.parameter_name for row in rule.parameters if row.parameter_name)
    names.update(
        (abbr or "").lower()
        for abbr in employee_gateway.get_all(
            "Salary Component", filters={"company": rule.company}, pluck="abbr", limit_page_length=0
        )
        if abbr
    )
    return names


def validate_rule_document(rule):
    if rule.get('status') == 'Approved':
        validate_esi_eligibility(rule)
    from sr_hrms.services.employer_cost_recovery import validate as validate_recovery
    validate_recovery(rule)
    method = rule.calculation_method
    if method == "Fixed Amount" and rule.fixed_amount is None:
        frappe.throw(_("Fixed Amount is required."))
    if method == "Percentage":
        if rule.percentage is None or not rule.calculation_base:
            frappe.throw(_("Percentage and Calculation Base are required."))
    if method == "Formula" and not rule.formula:
        frappe.throw(_("Formula is required."))
    if method == "Slab Based" and (not rule.calculation_base or not rule.slabs):
        frappe.throw(_("Calculation Base and at least one slab are required."))
    if method == "Quantity x Rate" and not rule.quantity_variable:
        frappe.throw(_("Quantity Variable is required."))

    parameter_names = []
    for parameter in rule.parameters:
        name = (parameter.parameter_name or "").strip()
        if not name.isidentifier() or name in SAFE_FUNCTIONS:
            frappe.throw(_("Invalid payroll parameter name: {0}.").format(name))
        if name in parameter_names:
            frappe.throw(_("Payroll parameter {0} is repeated.").format(name))
        parameter.parameter_name = name
        parameter_names.append(name)

    allowed = allowed_names_for_rule(rule)
    from sr_hrms.services.company_pf import validate_policy
    validate_policy(rule, allowed)
    if rule.get('use_recorded_overtime'):
        if (method != 'Quantity x Rate' or rule.quantity_variable != 'overtime_hours'
                or rule.proration_method != 'None' or (rule.get('overtime_rate_method') != 'Policy Rate' and not rule.get('overtime_rate_formula'))):
            frappe.throw('Recorded overtime requires Quantity x Rate, overtime_hours, no proration and an hourly rate formula.')
        if rule.get('overtime_rate_method') not in (None,'','Formula','Policy Rate'):
            frappe.throw('Choose Formula or Policy Rate for overtime.')
        if rule.get('overtime_rate_method') != 'Policy Rate': validate_expression(rule.overtime_rate_formula, allowed)
    for expression, label in (
        (rule.calculation_base, "Calculation Base"),
        (rule.formula, "Formula"),
        (rule.condition_expression, "Eligibility Condition"),
        (rule.post_calculation_formula, "Post-calculation Formula"),
    ):
        if expression:
            validate_expression(expression, allowed, label)

    if flt(rule.minimum_amount) < 0 or flt(rule.maximum_amount) < 0:
        frappe.throw(_("Minimum and Maximum Amount cannot be negative."))
    from sr_hrms.services.company_pf import contribution_cap
    cap = contribution_cap(rule)
    if cap is not None and flt(rule.minimum_amount) > cap:
        frappe.throw(_("Minimum Amount cannot exceed Maximum Amount."))
    _validate_slabs(rule)


def _validate_slabs(rule):
    if rule.calculation_method != "Slab Based":
        return
    previous_to = None
    ordered = sorted(rule.slabs, key=lambda row: flt(row.from_amount))
    for index, slab in enumerate(ordered):
        start = flt(slab.from_amount)
        end = flt(slab.to_amount) if flt(slab.to_amount) > 0 else None
        if start < 0 or (end is not None and end <= start):
            frappe.throw(_("Each slab must have a valid increasing range."))
        if end is None and index != len(ordered) - 1:
            frappe.throw(_("Only the final Payroll Rule slab can have no upper limit."))
        if previous_to is not None and start < previous_to:
            frappe.throw(_("Payroll Rule slabs cannot overlap."))
        if flt(slab.rate) < 0 or flt(slab.fixed_amount) < 0:
            frappe.throw(_("Slab Rate and Fixed Amount cannot be negative."))
        previous_to = end


def validate_expression(expression, allowed_names, label="Expression"):
    normalized = _normalize_expression(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError:
        frappe.throw(_("Invalid {0}: {1}").format(label, expression))
    referenced = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} - SAFE_FUNCTIONS
    unknown = sorted(referenced - set(allowed_names))
    if unknown:
        frappe.throw(_("Unknown variables in {0}: {1}").format(label, ", ".join(unknown)))
    _validate_node(tree.body)


def expression_names(*expressions):
    names = set()
    for expression in expressions:
        if not expression:
            continue
        tree = ast.parse(_normalize_expression(expression), mode="eval")
        names.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name))
    return names - SAFE_FUNCTIONS


def validate_rule_dependencies(candidate):
    """Reject dependency cycles when a rule version is approved."""
    on_date = candidate.effective_from
    active = employee_gateway.get_all(
        "Payroll Rule",
        filters={
            "company": candidate.company,
            "status": "Approved",
            "effective_from": ["<=", on_date],
        },
        fields=["name", "salary_component", "effective_to"],
        limit_page_length=0,
    )
    rules = {}
    for row in active:
        if not row.effective_to or getdate(row.effective_to) >= getdate(on_date):
            rules[row.salary_component] = employee_gateway.get_doc("Payroll Rule", row.name)
    rules[candidate.salary_component] = candidate
    _dependency_order(rules)


def ordered_rule_rows(rows, company, on_date):
    """Return structure rows in dependency order, preserving unrelated row order."""
    rows = list(rows)
    rules = {}
    rule_rows = {}
    for row in rows:
        if row.rule_mode != "Approved Payroll Rule":
            continue
        rule = approved_rule(company, row.salary_component, on_date)
        rules[row.salary_component] = rule
        rule_rows[row.salary_component] = row
    # Legacy and approved earnings share one dependency graph. In particular,
    # employer contributions must see the completed gross, not an initial zero.
    by_name = {row.salary_component: row for row in rows}
    aliases = {}
    for name in by_name:
        component = employee_gateway.get_doc('Salary Component', name)
        if component.abbr:
            aliases[component.abbr.lower()] = name
        if component.is_basic:
            aliases['basic'] = name
    gross_rows = {name for name, row in by_name.items()
                  if row.component_type == 'Earning'
                  and (name not in rules or rules[name].affects_gross)}
    graph = {}
    for name, row in by_name.items():
        rule = rules.get(name)
        refs = expression_names(rule.formula, rule.calculation_base,
                                rule.condition_expression, rule.post_calculation_formula,
                                rule.get('overtime_rate_formula'), rule.get('pf_wage_base')) if rule else expression_names(row.formula)
        if rule and rule.get('use_recorded_overtime') and rule.get('overtime_rate_method') == 'Policy Rate':
            refs.add('basic')
        graph[name] = {aliases[ref] for ref in refs if ref in aliases and aliases[ref] != name}
        if rule and rule.category == 'Employer Contribution':
            graph[name].update(gross_rows - {name})
    ordered, visiting, visited = [], set(), set()
    def visit(name):
        if name in visiting:
            frappe.throw(_('Circular salary component dependency detected at {0}.').format(name))
        if name in visited:
            return
        visiting.add(name)
        for dependency in by_name:
            if dependency in graph[name]:
                visit(dependency)
        visiting.remove(name)
        visited.add(name)
        ordered.append(by_name[name])
    for name in by_name:
        visit(name)
    return ordered


def _dependency_order(rules):
    abbreviations = {
        (employee_gateway.get_value("Salary Component", component, "abbr") or "").lower(): component
        for component in rules
    }
    graph = {}
    for component, rule in rules.items():
        names = expression_names(
            rule.calculation_base,
            rule.formula,
            rule.condition_expression,
            rule.post_calculation_formula,
            rule.get('pf_wage_base'),
        )
        graph[component] = {
            abbreviations[name]
            for name in names
            if name in abbreviations and abbreviations[name] != component
        }
        own_abbr = (employee_gateway.get_value("Salary Component", component, "abbr") or "").lower()
        if own_abbr and own_abbr in names:
            graph[component].add(component)

    ordered = []
    visiting = set()
    visited = set()

    def visit(component):
        if component in visiting:
            frappe.throw(_("Circular Payroll Rule dependency detected at {0}.").format(component))
        if component in visited:
            return
        visiting.add(component)
        for dependency in graph.get(component, set()):
            visit(dependency)
        visiting.remove(component)
        visited.add(component)
        ordered.append(component)

    for component in rules:
        visit(component)
    return ordered


def evaluate_expression(expression, context):
    normalized = _normalize_expression(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
        return _eval_node(tree.body, context)
    except (ZeroDivisionError, ValueError, TypeError):
        frappe.throw(_("Unable to evaluate payroll expression: {0}").format(expression))


def _normalize_expression(expression):
    return re.sub(r"\bif\s*\(", "if_(", (expression or "").strip())


def _validate_node(node):
    allowed = (
        ast.Constant,
        ast.Name,
        ast.UnaryOp,
        ast.BinOp,
        ast.BoolOp,
        ast.Compare,
        ast.IfExp,
        ast.Call,
        ast.Load,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Mod,
        ast.UAdd,
        ast.USub,
        ast.Not,
        ast.And,
        ast.Or,
        ast.Eq,
        ast.NotEq,
        ast.Lt,
        ast.LtE,
        ast.Gt,
        ast.GtE,
    )
    for item in ast.walk(node):
        if not isinstance(item, allowed):
            frappe.throw(_("Unsupported operation in payroll expression."))
        if isinstance(item, ast.Call) and not (
            isinstance(item.func, ast.Name) and item.func.id in SAFE_FUNCTIONS
        ):
            frappe.throw(_("Only min(), max(), round(), and if() are allowed in payroll formulas."))
        if isinstance(item, ast.Constant) and not isinstance(item.value, (int, float, bool)):
            frappe.throw(_("Only numeric and boolean constants are allowed in payroll formulas."))


def _eval_node(node, context):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in context:
            frappe.throw(_("Unknown payroll variable: {0}").format(node.id))
        return context[node.id]
    if isinstance(node, ast.UnaryOp):
        value = _eval_node(node.operand, context)
        if isinstance(node.op, ast.UAdd):
            return value
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.Not):
            return not value
    if isinstance(node, ast.BinOp):
        left, right = _eval_node(node.left, context), _eval_node(node.right, context)
        operations = {
            ast.Add: lambda: left + right,
            ast.Sub: lambda: left - right,
            ast.Mult: lambda: left * right,
            ast.Div: lambda: left / right,
            ast.Mod: lambda: left % right,
        }
        return operations[type(node.op)]()
    if isinstance(node, ast.BoolOp):
        values = (_eval_node(value, context) for value in node.values)
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, context)
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            right = _eval_node(comparator, context)
            checks = {
                ast.Eq: left == right,
                ast.NotEq: left != right,
                ast.Lt: left < right,
                ast.LtE: left <= right,
                ast.Gt: left > right,
                ast.GtE: left >= right,
            }
            if not checks[type(operator)]:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval_node(node.body if _eval_node(node.test, context) else node.orelse, context)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "if_":
            if len(node.args) != 3:
                frappe.throw(_("if() requires condition, true value, and false value."))
            branch = node.args[1] if _eval_node(node.args[0], context) else node.args[2]
            return _eval_node(branch, context)
        args = [_eval_node(arg, context) for arg in node.args]
        if node.func.id == "min":
            return min(args)
        if node.func.id == "max":
            return max(args)
        if node.func.id == "round":
            return round(*args)
    frappe.throw(_("Unsupported payroll expression."))


@payroll_preview_reads.cached
def approved_rule(company, salary_component, on_date):
    rows = employee_gateway.get_all(
        "Payroll Rule",
        filters={
            "company": company,
            "salary_component": salary_component,
            "status": "Approved",
            "effective_from": ["<=", on_date],
        },
        fields=["name", "effective_from", "effective_to"],
        order_by="effective_from desc",
        limit_page_length=0,
    )
    matching = [row for row in rows if not row.effective_to or getdate(row.effective_to) >= getdate(on_date)]
    if not matching:
        frappe.throw(_("No approved Payroll Rule covers {0} for {1}.").format(salary_component, on_date))
    if len(matching) > 1:
        frappe.throw(_("Multiple approved Payroll Rules cover {0} on {1}.").format(salary_component, on_date))
    return employee_gateway.get_doc("Payroll Rule", matching[0].name)


@payroll_preview_reads.cached
def approved_rule_segments(company, salary_component, start_date, end_date):
    start_date, end_date = getdate(start_date), getdate(end_date)
    rows = employee_gateway.get_all(
        "Payroll Rule",
        filters={
            "company": company,
            "salary_component": salary_component,
            "status": "Approved",
            "effective_from": ["<=", end_date],
        },
        fields=["name", "effective_from", "effective_to"],
        order_by="effective_from asc",
        limit_page_length=0,
    )
    segments = []
    cursor = start_date
    for row in rows:
        rule_end = getdate(row.effective_to) if row.effective_to else end_date
        if rule_end < start_date:
            continue
        segment_start = max(start_date, getdate(row.effective_from))
        segment_end = min(end_date, rule_end)
        if segment_start > cursor:
            frappe.throw(
                _("No approved Payroll Rule covers {0} from {1} to {2}.").format(
                    salary_component, cursor, add_days(segment_start, -1)
                )
            )
        if segment_start < cursor:
            frappe.throw(_("Approved Payroll Rules overlap for {0}.").format(salary_component))
        segments.append(
            frappe._dict(rule=employee_gateway.get_doc("Payroll Rule", row.name), start=segment_start, end=segment_end)
        )
        cursor = add_days(segment_end, 1)
        if cursor > end_date:
            break
    if cursor <= end_date:
        frappe.throw(
            _("No approved Payroll Rule covers {0} from {1} to {2}.").format(
                salary_component, cursor, end_date
            )
        )
    return segments


def calculate_effective_rule(
    company, salary_component, context, assignment, employee, start_date, end_date, settings=None,
    rule_segments=None,
):
    segments = rule_segments if rule_segments is not None else approved_rule_segments(company, salary_component, start_date, end_date)
    if len(segments) == 1:
        segment = segments[0]
        return segment.rule, calculate_rule(
            segment.rule, context, assignment, employee, start_date, end_date, settings
        )

    settings = settings or company_payroll_settings(company)
    employment_days = date_diff(end_date, start_date) + 1
    monthly_amount = amount = 0
    pf_wages = None
    details = []
    snapshots = []
    categories = {segment.rule.category for segment in segments}
    if len(categories) != 1:
        frappe.throw(_("Payroll Rule category cannot change inside one payroll period."))
    recovery_modes = {(bool(s.rule.get('recover_from_salary')),
        s.rule.get('salary_recovery_component') if s.rule.get('recover_from_salary') else None)
        for s in segments}
    if len(recovery_modes) != 1:
        frappe.throw('Employer cost recovery cannot change inside one payroll period. Use a month-boundary rule version.')
    for segment in segments:
        segment_context = frappe._dict(context.copy())
        uses_overtime = (segment.rule.get('use_recorded_overtime')
                         or 'overtime_hours' in (segment.rule.get('formula') or ''))
        if uses_overtime:
            from sr_hrms.services.policy_overtime import overtime_hours
            segment_context.overtime_hours = overtime_hours(employee, company, segment.start, segment.end)
        segment_context.salary_proration_factor = 1
        segment_context.calendar_proration_factor = 1
        result = calculate_rule(
            segment.rule,
            segment_context,
            assignment,
            employee,
            segment.start,
            segment.end,
            settings,
        )
        segment_days = date_diff(segment.end, segment.start) + 1
        weight = segment_days / employment_days
        if result.pf_wages is not None:
            factor = (weight * flt(context.salary_proration_factor) if segment.rule.proration_method == 'Attendance'
                      else segment_days / flt(context.payroll_month_days) if segment.rule.proration_method == 'Calendar'
                      else weight)
            pf_wages = (pf_wages or 0) + result.pf_wages * factor
        if segment.rule.calculation_method in {"Manual Input", "Quantity x Rate"} or uses_overtime:
            monthly_amount += result.monthly_amount
            amount += result.amount
        else:
            monthly_amount += result.monthly_amount * weight
            if segment.rule.proration_method == "Attendance":
                amount += result.monthly_amount * weight * flt(context.salary_proration_factor)
            elif segment.rule.proration_method == "Calendar":
                amount += result.monthly_amount * segment_days / flt(context.payroll_month_days, 6)
            else:
                amount += result.monthly_amount * weight
        details.append(f"{segment.start} to {segment.end}: {segment.rule.name} = {result.monthly_amount}")
        snapshots.append(json.loads(result.snapshot))
    last_rule = segments[-1].rule
    monthly_amount = round_amount(monthly_amount, last_rule.rounding_method, settings)
    amount = round_amount(amount, last_rule.rounding_method, settings)
    explanation = "Effective-dated split; " + "; ".join(details) + f"; result {amount}"
    snapshot = json.dumps(
        {
            "effective_segments": snapshots,
            "pf_wages": pf_wages,
            "monthly_amount": monthly_amount,
            "amount": amount,
            "explanation": explanation,
        },
        sort_keys=True,
        default=str,
    )
    return last_rule, RuleResult(
        monthly_amount=monthly_amount,
        amount=amount,
        explanation=explanation,
        snapshot=snapshot,
        category=last_rule.category,
        affects_gross=bool(last_rule.affects_gross),
        affects_net_pay=bool(last_rule.affects_net_pay),
        affects_ctc=bool(last_rule.affects_ctc),
        affects_taxable_income=bool(last_rule.affects_taxable_income),
        pf_wages=pf_wages,
    )


def assignment_override(assignment, salary_component):
    for row in assignment.get("rule_overrides") or []:
        if row.salary_component == salary_component:
            return row
    return None


def has_esi_eligibility(rule):
    if (rule.get('condition_expression') or '').strip():
        return True
    # Existing rules can encode eligibility inline; retain those explicit conditions.
    try:
        tree = ast.parse(rule.get('formula') or '', mode='eval')
    except SyntaxError:
        return False
    wage_names = {'gross', 'monthly_gross', 'base_salary', 'annual_ctc', 'esi_eligibility_wages'}
    return any(isinstance(node, ast.Compare) and any(
        isinstance(child, ast.Name) and child.id in wage_names for child in ast.walk(node))
        for node in ast.walk(tree))


def validate_esi_eligibility(rule):
    if rule.template_code not in ('ESI_EMPLOYEE', 'ESI_EMPLOYER') or has_esi_eligibility(rule):
        return
    message = ('Enter an explicit ESIC eligibility condition before activating this rule. '
               'Use esi_eligibility_wages and the company-approved limit, or an explicit wage condition in the formula.')
    frappe.local.response['payroll_rule_field_errors'] = {'condition_expression': message}
    frappe.throw(message)


def calculate_rule(rule, context, assignment, employee, start_date, end_date, settings=None):
    settings = settings or company_payroll_settings(rule.company)
    from sr_hrms.services.pf_cost_sharing import share_result
    explicit_shares = share_result(rule, context, assignment, settings)
    if explicit_shares is not None:
        return explicit_shares
    local_context = frappe._dict(context.copy())
    for parameter in rule.parameters:
        local_context[parameter.parameter_name] = flt(parameter.value, 6)

    override = assignment_override(assignment, rule.salary_component)
    if override and override.parameters_json:
        try:
            values = json.loads(override.parameters_json)
        except json.JSONDecodeError:
            frappe.throw(_("Invalid Parameter Overrides JSON for {0}.").format(rule.salary_component))
        for key, value in values.items():
            if key not in {row.parameter_name for row in rule.parameters}:
                frappe.throw(_("Unknown override parameter {0}.").format(key))
            local_context[key] = flt(value, 6)

    if override and override.disabled:
        return _result(rule, 0, 0, "Not applicable for this employee.", local_context, settings)
    is_esi = rule.template_code in {'ESI_EMPLOYEE', 'ESI_EMPLOYER'}
    if is_esi and 'esi_applicable' in local_context and not local_context.esi_applicable:
        return _result(rule, 0, 0, 'ESI disabled in the employee payroll profile.', local_context, settings)
    if is_esi and not has_esi_eligibility(rule):
        frappe.throw('Configure and approve an explicit ESIC eligibility condition for rule ' + rule.name + '. Use esi_eligibility_wages and the company-approved threshold; cost sharing does not define eligibility.')
    if rule.template_code in {'EPF_EMPLOYER', 'EPS_EMPLOYER', 'EDLI_EMPLOYER'} and assignment.get('pf_override_method') == 'Not Applicable':
        return _result(rule, 0, 0, 'PF not applicable on the salary assignment.', local_context, settings)
    if rule.get('pf_configurable_policy') and rule.template_code == 'EPF_EMPLOYEE':
        # Explicit employee choices precede the company's eligibility condition.
        explicit_pf = employee_statutory_override(rule, assignment, local_context, settings)
        if explicit_pf is not None:
            return explicit_pf
    if rule.template_code in {'TDS','TDS_NEW','TDS_OLD'}:
        explicit_tds = employee_statutory_override(rule, assignment, local_context, settings)
        if explicit_tds is not None:
            return explicit_tds
    def expression_value(expression):
        if is_esi and 'esi_eligibility_wages' in local_context:
            expression = esi_coverage_expression(expression)
        return evaluate_expression(expression, local_context)
    if rule.condition_expression and not expression_value(rule.condition_expression):
        return _result(rule, 0, 0, f"Condition not met: {rule.condition_expression}", local_context, settings)

    statutory_result = employee_statutory_override(
        rule, assignment, local_context, settings
    )
    if statutory_result is not None:
        return statutory_result
    if rule.get('pf_configurable_policy'):
        from sr_hrms.services.company_pf import policy_wages
        local_context['_company_pf_policy'] = policy_wages(rule, local_context)
    if rule.template_code in {'TDS','TDS_NEW','TDS_OLD'} and 'tds_applicable' in local_context and not local_context.tds_applicable:
        return _result(rule, 0, 0, 'Automatic TDS disabled in the employee payroll profile.', local_context, settings)

    method = rule.calculation_method
    expression = rule.formula
    if override and override.override_formula:
        method, expression = "Formula", override.override_formula

    if method == "Fixed Amount":
        monthly = (
            override.override_amount
            if override and override.override_amount is not None
            else rule.fixed_amount
        )
        detail = f"Fixed amount {flt(monthly, 2)}"
    elif method == "Percentage":
        base = flt(expression_value(rule.calculation_base), 6)
        percentage = (
            override.override_percentage
            if override and override.override_percentage is not None
            else rule.percentage
        )
        monthly = base * flt(percentage, 6) / 100
        detail = f"{rule.calculation_base} ({base}) x {flt(percentage, 6)}%"
    elif method == "Formula":
        monthly = expression_value(expression)
        detail = f"Formula: {expression}"
    elif method == "Slab Based":
        base = flt(expression_value(rule.calculation_base), 6)
        monthly = _calculate_slabs(base, rule.slabs, rule.slab_mode)
        detail = f"{rule.slab_mode} slabs on {rule.calculation_base} ({base})"
    elif method in {"Manual Input", "Quantity x Rate"}:
        inputs = [] if context.get('ctc_preview') else approved_variable_inputs(employee, rule.salary_component, start_date, end_date)
        if method == 'Quantity x Rate' and rule.get('use_recorded_overtime'):
            if inputs:
                frappe.throw('Manual salary inputs overlap automatic OT for this component. Use a separate adjustment component.')
            if not flt(local_context.get('overtime_hours')):
                return _result(rule, 0, 0, 'No payable recorded overtime under the effective HR policy.', local_context, settings)
            if rule.get('overtime_rate_method') == 'Policy Rate':
                from sr_hrms.services.overtime_policy import hourly_rate
                from sr_hrms.services.hr_policy import policy_for
                from sr_hrms.services.holiday_benefits import work_event
                rate,evidence=hourly_rate(policy_for(rule.company,start_date,employee),local_context,start_date,
                    work_event(employee,rule.company,start_date))
                local_context['_ot_rate_evidence']=evidence
            else:
                rate = evaluate_expression(rule.overtime_rate_formula, local_context)
            from sr_hrms.services.policy_math import number
            if number(rate) < 0:
                frappe.throw('Overtime hourly rate cannot be negative.')
            monthly = flt(local_context.get('overtime_hours')) * rate
            detail = f"Recorded overtime {local_context.get('overtime_hours', 0):g} hours x hourly rate {rate:g}"
        elif method == "Manual Input":
            monthly = sum(flt(row.amount) for row in inputs)
            detail = f"Approved manual inputs: {len(inputs)}"
        else:
            monthly = sum(
                flt(row.amount) if row.input_type == "Amount" else flt(row.quantity) * flt(row.rate)
                for row in inputs
            )
            detail = f"Approved quantity/rate inputs: {len(inputs)}"
    else:
        frappe.throw(_("Unsupported Payroll Rule calculation method: {0}").format(method))

    monthly = flt(monthly, 6)
    local_context.calculated_amount = monthly
    if rule.post_calculation_formula:
        monthly = flt(expression_value(rule.post_calculation_formula), 6)
    if rule.result_period == "Annual":
        monthly = monthly / 12
    if rule.get('pf_configurable_policy'):
        import math
        if not math.isfinite(monthly) or monthly < 0:
            frappe.throw('PF policy must produce a finite, non-negative contribution.')
    if rule.minimum_amount is not None:
        monthly = max(monthly, flt(rule.minimum_amount, 6))
    from sr_hrms.services.company_pf import contribution_cap
    cap = contribution_cap(rule)
    if cap is not None:
        monthly = min(monthly, cap)

    factor = 1
    if rule.proration_method == "Attendance":
        factor = flt(local_context.salary_proration_factor)
    elif rule.proration_method == "Calendar":
        factor = flt(local_context.calendar_proration_factor if local_context.calendar_proration_factor is not None else 1)
    amount = monthly * factor
    explanation = f"{detail}; proration {rule.proration_method} ({factor}); result {amount}"
    if is_esi and 'esi_eligibility_wages' in local_context:
        explanation += (f"; ESI eligibility wages {local_context.esi_eligibility_wages}"
                        f"; contribution gross {local_context.get('gross', 0)}")
    return _result(rule, monthly, amount, explanation, local_context, settings)


def esi_coverage_expression(expression):
    """Keep existing ESI ceiling comparisons on coverage wages, not paid OT.

    Multiplication/base expressions still use actual gross for contributions.
    New rules may use esi_eligibility_wages explicitly; old approved rule text
    is preserved and the effective context remains in the payslip snapshot.
    """
    class CoverageComparison(ast.NodeTransformer):
        def visit_Compare(self, node):
            for child in ast.walk(node):
                if isinstance(child, ast.Name) and child.id == 'gross':
                    child.id = 'esi_eligibility_wages'
            return node
    return ast.unparse(CoverageComparison().visit(ast.parse(_normalize_expression(expression), mode='eval')))


def employee_statutory_override(rule, assignment, context, settings):
    """Apply the governed, employee-specific PF/TDS choices on a salary revision."""
    template_code = rule.template_code or ""
    override = None
    monthly = 0
    factor = 1

    if template_code == "EPF_EMPLOYEE":
        mode = assignment.get("pf_override_method") or "Company Rule"
        if mode == 'Company Rule' and (rule.get('pf_configurable_policy') or (
                assignment.get('pf_cost_mode') in ('Both shares from salary', 'Employer share paid extra')
                and assignment.get('pf_share_method') == 'Approved company rules')):
            return None  # Use the approved rule's actual base, rate/formula and controls.
        if mode == "Company Rule":
            from sr_hrms.services.company_pf import monthly_pf
            monthly = monthly_pf(context)
            detail = 'Company Rule: 12% of Basic + HRA, deducted once'
            override = {'type': 'PF', 'method': mode,
                        'pf_wages': flt(context.get('basic')) + flt(context.get('hra'))}
        elif mode == "Not Applicable":
            detail = "Employee HRO-specific PF setting: Not Applicable"
            override = {"type": "PF", "method": mode, "pf_wages": 0}
        elif mode == "Fixed Employee Contribution":
            monthly = flt(assignment.get("pf_override_amount"), 6)
            detail = f"Employee HRO-specific fixed PF: {monthly}"
            override = {"type": "PF", "method": mode, "fixed_amount": monthly, "pf_wages": 0}
        elif mode in {"Percentage of Basic", "Percentage of Gross"}:
            base_name = "basic" if mode == "Percentage of Basic" else "monthly_gross"
            base = flt(context.get(base_name), 6)
            wage_limit = flt(assignment.get("pf_override_wage_limit"), 6)
            pf_wages = min(base, wage_limit) if wage_limit > 0 else base
            rate = flt(assignment.get("pf_override_rate"), 6)
            monthly = pf_wages * rate / 100
            detail = (
                f"Employee HRO-specific PF: {base_name} ({base})"
                f" capped at {wage_limit if wage_limit > 0 else 'no limit'} x {rate}%"
            )
            override = {
                "type": "PF",
                "method": mode,
                "base": base_name,
                "base_amount": base,
                "wage_limit": wage_limit,
                "rate": rate,
                "pf_wages": pf_wages,
            }
        else:
            frappe.throw(_("Unsupported employee PF calculation: {0}").format(mode))
    elif template_code in {"TDS", "TDS_NEW", "TDS_OLD"}:
        mode = assignment.get("tds_override_method") or "Automatic"
        if mode == "Automatic":
            return None
        if mode == "Not Applicable":
            detail = "Employee HRO-specific TDS setting: Not Applicable"
            override = {"type": "TDS", "method": mode}
        elif mode == "Fixed Monthly Amount":
            monthly = flt(assignment.get("tds_override_amount"), 6)
            detail = f"Employee HRO-specific fixed monthly TDS: {monthly}"
            override = {"type": "TDS", "method": mode, "fixed_amount": monthly}
        else:
            frappe.throw(_("Unsupported employee TDS calculation: {0}").format(mode))
    else:
        return None

    if override.get('type') == 'PF' and override.get('method') == 'Company Rule':
        monthly = max(monthly, flt(rule.get('minimum_amount')))
        if rule.get('maximum_amount'):
            monthly = min(monthly, flt(rule.maximum_amount))
        detail += f'; configured contribution limits applied: {monthly}'
    if rule.proration_method == "Attendance":
        factor = flt(context.salary_proration_factor)
    elif rule.proration_method == "Calendar":
        factor = flt(context.calendar_proration_factor if context.calendar_proration_factor is not None else 1)
    amount = monthly * factor
    if override.get("type") == "PF" and override.get("pf_wages"):
        override["pf_wages"] = flt(override["pf_wages"] * factor, 6)
    explanation = f"{detail}; proration {rule.proration_method} ({factor}); result {amount}"
    result = _result(rule, monthly, amount, explanation, context, settings)
    snapshot = json.loads(result.snapshot)
    snapshot["employee_override"] = {
        "salary_structure_assignment": assignment.name,
        **override,
    }
    if override.get('type') == 'PF':
        result.pf_wages = flt(override.get('pf_wages'))
        snapshot['pf_wages'] = result.pf_wages
    result.snapshot = json.dumps(snapshot, sort_keys=True, default=str)
    return result


def _calculate_slabs(value, slabs, mode):
    ordered = sorted(slabs, key=lambda row: flt(row.from_amount))
    if mode == "Single Slab":
        for slab in ordered:
            lower, upper = flt(slab.from_amount), flt(slab.to_amount) if slab.to_amount else None
            if value >= lower and (upper is None or value <= upper):
                return flt(slab.fixed_amount) + value * flt(slab.rate) / 100
        return 0
    total = 0
    for slab in ordered:
        lower, upper = flt(slab.from_amount), flt(slab.to_amount) if slab.to_amount else value
        taxable = max(min(value, upper) - lower, 0)
        total += flt(slab.fixed_amount) + taxable * flt(slab.rate) / 100 if taxable > 0 else 0
    return total


def approved_variable_inputs(employee, salary_component, start_date, end_date):
    return employee_gateway.get_all(
        "Additional Salary",
        filters={
            "employee": employee,
            "salary_component": salary_component,
            "status": "Approved",
            "payroll_date": ["between", [start_date, end_date]],
        },
        fields=["name", "input_type", "amount", "quantity", "rate", "reason", "reference"],
        limit_page_length=0,
    )


def employee_tax_context(employee, company, on_date, profile=None, settings=None):
    on_date = getdate(on_date)
    settings = settings or company_payroll_settings(company)
    from frappe.utils import add_months, get_first_day
    fiscal_month = int(settings.get('financial_year_start_month') or 4)
    start_year = on_date.year if on_date.month >= fiscal_month else on_date.year - 1
    financial_year_start = date(start_year, fiscal_month, 1)
    financial_year_end = getdate(add_days(add_months(financial_year_start, 12), -1))
    names = employee_gateway.get_all(
        "Payroll Tax Declaration",
        filters={
            "employee": employee,
            "company": company,
            "status": "Approved",
            "financial_year_start": ["<=", on_date],
            "financial_year_end": [">=", on_date],
        },
        pluck="name",
        limit_page_length=0,
    )
    if len(names) > 1:
        frappe.throw(_("Multiple approved tax declarations cover {0}.").format(on_date))
    declaration = employee_gateway.get_doc("Payroll Tax Declaration", names[0]) if names else frappe._dict()
    tds_deducted_ytd = frappe.db.sql(
        """
        select coalesce(sum(tds_amount), 0), coalesce(sum(taxable_income), 0)
        from `tabSalary Slip`
        where employee = %(employee)s
          and company = %(company)s
          and status = 'Submitted'
          and start_date >= %(financial_year_start)s
          and end_date < %(on_date)s
        """,
        {
            "employee": employee,
            "company": company,
            "financial_year_start": financial_year_start,
            "on_date": get_first_day(on_date),
        },
    )[0]
    regime = declaration.get("tax_regime") or (profile or {}).get('tax_regime')
    return frappe._dict(
        financial_year_start=financial_year_start,
        financial_year_end=financial_year_end,
        annual_exemptions=flt(declaration.get("annual_exemptions"), 6),
        annual_deductions=flt(declaration.get("annual_deductions"), 6),
        standard_deduction=flt(declaration.get("standard_deduction"), 6),
        previous_employer_income=flt(declaration.get("previous_employer_income"), 6),
        previous_employer_tds=flt(declaration.get("previous_employer_tds"), 6),
        tds_deducted_ytd=flt(tds_deducted_ytd[0], 6),
        taxable_income_ytd=flt(tds_deducted_ytd[1], 6),
        months_remaining=(financial_year_end.year-on_date.year)*12+financial_year_end.month-on_date.month+1,
        surcharge_rate=flt(declaration.get("surcharge_rate"), 6),
        new_regime=int(regime == "New"),
        old_regime=int(regime == "Old"),
    )


def _result(rule, monthly, amount, explanation, context, settings):
    rounded_monthly = round_amount(monthly, rule.rounding_method, settings)
    rounded_amount = round_amount(amount, rule.rounding_method, settings)
    snapshot = json.dumps(
        {
            "rule": rule.name,
            "rule_name": rule.rule_name,
            "template_code": rule.template_code,
            "recover_from_salary": bool(rule.get('recover_from_salary')),
            "salary_recovery_component": rule.get('salary_recovery_component'),
            "effective_formula": esi_coverage_expression(rule.formula)
                if rule.template_code in {'ESI_EMPLOYEE', 'ESI_EMPLOYER'} and rule.formula
                and 'esi_eligibility_wages' in context else rule.formula,
            "version_effective_from": str(rule.effective_from),
            "calculation_method": rule.calculation_method,
            "parameters": {row.parameter_name: row.value for row in rule.parameters},
            "formula": rule.formula,
            "condition": rule.condition_expression,
            "post_calculation_formula": rule.post_calculation_formula,
            "result_period": rule.result_period,
            "proration_method": rule.proration_method,
            **({'pf_cap_mode': rule.get('pf_cap_mode') or 'Existing limit',
                'pf_maximum_amount': rule.get('maximum_amount'),
                'pf_wage_base': rule.get('pf_wage_base')}
               if rule.get('pf_configurable_policy') else {}),
            "context": {key: value for key, value in context.items() if key in CORE_VARIABLES},
            "monthly_amount": rounded_monthly,
            "amount": rounded_amount,
            "explanation": explanation,
            **({'company_pf_policy': context['_company_pf_policy'],
                'pf_wages': context['_company_pf_policy']['pf_wages']}
               if context.get('_company_pf_policy') else {}),
            **({'recorded_overtime': True, 'overtime_rate_formula': rule.overtime_rate_formula}
               if rule.get('use_recorded_overtime') else {}),
            **({'policy_rate':context['_ot_rate_evidence']} if context.get('_ot_rate_evidence') else {}),
        },
        sort_keys=True,
        default=str,
    )
    return RuleResult(
        monthly_amount=rounded_monthly,
        amount=rounded_amount,
        explanation=explanation,
        snapshot=snapshot,
        category=rule.category,
        affects_gross=bool(rule.affects_gross),
        affects_net_pay=bool(rule.affects_net_pay),
        affects_ctc=bool(rule.affects_ctc),
        affects_taxable_income=bool(rule.affects_taxable_income),
        pf_wages=(context['_company_pf_policy']['pf_wages']
                  if context.get('_company_pf_policy') else
                  0 if rule.get('pf_configurable_policy') else None),
    )


def round_amount(value, method, settings):
    method = settings.rounding_method if method in {None, "", "Company Default"} else method
    precision = int(settings.decimal_precision or 2)
    quantum = Decimal("1").scaleb(-precision)
    return float(Decimal(str(value or 0)).quantize(quantum, rounding=ROUNDING.get(method, ROUND_HALF_UP)))
