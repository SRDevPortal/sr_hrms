"""Read-only salary structure calculations for appointment drafts."""

import hashlib
import json
from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import getdate

from sr_hrms.services import appointment_salary, salary_preview
from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.single_company import company, require_admin

GROUPS = {
    "Earning": "Earnings",
    "Employee Deduction": "Employee deductions",
    "Employer Contribution": "Employer contributions",
}


def structures():
    return frappe.get_all(
        "Salary Structure",
        filters={
            "company": company(),
            "is_active": "Yes",
            "custom_sr_is_active": 1,
            "custom_sr_archived": 0,
            "docstatus": 1,
        },
        fields=["name", "structure_name", "currency"],
        order_by="structure_name",
    )


def template_salary(doc):
    raw = frappe.parse_json(doc.get("salary_breakup") or "null") or {}
    if not isinstance(raw, dict):
        return None, appointment_salary.normalize(raw)
    return raw.get("offer_structure"), appointment_salary.normalize(raw if "rows" in raw else None)


def split_default(doc):
    raw = frappe.parse_json(doc.get("salary_breakup") or "null") or {}
    return bool(isinstance(raw, dict) and raw.get("offer_ctc_split"))


def template_labels(doc):
    raw = frappe.parse_json(doc.get("salary_breakup") or "null")
    return raw.get("offer_labels", {}) if isinstance(raw, dict) else {}


def label_components():
    """Use component IDs so payroll renames do not change letter labels."""
    active = [s.name for s in structures()]
    if not active:
        return []
    rows = frappe.get_all("Salary Detail",
        filters={"parenttype": "Salary Structure", "parent": ["in", active],
                 "parentfield": ["in", ["earnings", "deductions"]]},
        fields=["parent", "salary_component", "parentfield", "payroll_rule"], order_by="parentfield desc, idx asc")
    if not rows:
        return []
    rules = list({r.payroll_rule for r in rows if r.payroll_rule})
    categories = {r.name: r.category for r in frappe.get_all("Payroll Rule",
        filters={"company": company(), "name": ["in", rules]}, fields=["name", "category"])} if rules else {}
    components = {c.name: c for c in frappe.get_all("Salary Component",
        filters={"company": company(), "name": ["in", list({r.salary_component for r in rows})]},
        fields=["name", "salary_component", "component_name", "payroll_category"])}
    result = []
    for row in rows:
        c = components.get(row.salary_component)
        if c:
            result.append(dict(structure=row.parent, component=c.name,
                label=c.salary_component or c.component_name or c.name,
                group=categories.get(row.payroll_rule) or ("Employee Deduction" if row.parentfield == "deductions" else c.payroll_category or "Earning")))
    return result


def validate_labels(values):
    if not isinstance(values, dict):
        frappe.throw("Enter salary labels by component.")
    labels = {}
    for key, value in values.items():
        if (not isinstance(value, str) or len(value.strip()) > 100
                or not value.isprintable() or "<" in value or ">" in value):
            frappe.throw("Use plain text up to 100 characters for each letter label.")
        if value.strip():
            labels[key] = value.strip()
    if labels:
        rows = label_components()
        if labels.keys() - {r["component"] for r in rows}:
            frappe.throw("Review salary labels. A component is no longer in an active company structure.")
        seen = {}
        for row in rows:
            component = row["component"]
            label = labels.get(component, row["label"])
            key = (row["structure"], row["group"], label.strip().casefold())
            if seen.setdefault(key, component) != component:
                frappe.throw("Use distinct letter labels within each salary group.")
    return labels


def apply_labels(lines, template_name):
    if not template_name:
        return
    from sr_hrms.services.appointments import TEMPLATE
    if not isinstance(template_name, str):
        frappe.throw("Select an appointment template.")
    doc = frappe.get_doc(TEMPLATE, template_name)
    if doc.company != company() or doc.letter_kind != "Appointment Letter":
        frappe.throw("Invalid appointment template.", frappe.PermissionError)
    labels = template_labels(doc)
    for line in lines:
        if line.get("component") in labels:
            line["label"] = labels[line["component"]]


def save_defaults(doc, values):
    previous, existing = template_salary(doc)
    structure = values.get("offer_structure", previous) or None
    if doc.letter_kind != "Appointment Letter":
        structure = None
    split = bool(structure and values.get("offer_ctc_split", split_default(doc)) in (1,"1"))
    previous_labels = template_labels(doc)
    labels = values.get("offer_labels", previous_labels) if structure else {}
    if split != split_default(doc) or labels != previous_labels:
        require_admin()
    if labels != previous_labels:
        labels = validate_labels(labels)
    if structure != previous:
        require_admin()
        if structure and structure not in {r.name for r in structures()}:
            frappe.throw("Select an active company salary structure.")
    salary = appointment_salary.normalize(values.get("salary_breakup", existing))
    if structure:
        salary = dict(salary or {}, offer_structure=structure)
    if split:
        salary["offer_ctc_split"] = 1
    if labels:
        salary["offer_labels"] = labels
    return json.dumps(salary)


def annual_amount(value, basis):
    try:
        import re

        text = str(value).strip()
        if not re.fullmatch(
            r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:[.][0-9]{1,2})?", text
        ):
            raise ValueError()
        amount = Decimal(text.replace(",", ""))
        if basis not in ("Monthly", "Annual") or not amount.is_finite() or not 0 < amount <= 1200000000:
            raise ValueError()
        annual = amount * (12 if basis == "Monthly" else 1)
        if amount != amount.quantize(Decimal(".01")) or annual * 100 % 12:
            raise ValueError()
        return annual.quantize(Decimal(".01"))
    except (InvalidOperation, ValueError):
        frappe.throw("Enter positive CTC that divides into twelve equal monthly amounts to two decimals.")


def assignment(employee, day):
    from sr_hrms.services.appointments import employee_defaults

    employee_defaults(employee)
    require_company_payroll_manager(company())
    if not day:
        frappe.throw("Choose a joining date.")
    records = frappe.get_all(
        "Salary Structure Assignment",
        filters={
            "employee": employee,
            "company": company(),
            "from_date": ["<=", day],
            "status": ["in", ["Approved", "Active"]],
        },
        fields=[
            "name",
            "salary_structure",
            "salary_basis",
            "annual_ctc",
            "to_date",
            "pf_override_method",
            "pf_cost_mode",
            "esi_cost_mode",
            "modified",
        ],
        order_by="from_date desc",
    )
    matches = [r for r in records if not r.to_date or getdate(r.to_date) >= getdate(day)]
    if len(matches) > 1:
        frappe.throw("Resolve overlapping salary assignments first.")
    if not matches:
        return None
    row = matches[0]
    row.modified = str(row.modified)
    if row.salary_basis != "Annual CTC":
        row.annual_ctc = None
    return row


def validate_pf_share(line, currency):
    """Require payroll to enforce the same ceiling on each side of an INR offer."""
    if currency != "INR":
        return
    try:
        limit = Decimal(str(frappe.conf.get("hro_offer_pf_limit_per_share", 3000)))
    except InvalidOperation:
        frappe.throw("Review the site PF limit per share.")
    cap = line.get("pf_cap")
    if not limit.is_finite() or not 0 < limit <= 3000:
        frappe.throw("Review the site PF limit per share.")
    configured = Decimal(str(cap or 0))
    if not 0 < configured <= limit or not 0 <= Decimal(str(line["amount"])) <= configured:
        frappe.throw(
            f"Review {line['label']}. Set the approved monthly payroll contribution cap "
            f"to at most INR {limit:,.2f} for this share before calculating the offer."
        )


def assigned_quote(employee, day, current, label_template=None):
    """Read the dated assignment server-side, including cost sharing and overrides."""
    from sr_hrms.services.company_workflows import settings_for

    config = settings_for(company())
    if not config or not config.assignment_import or not current:
        frappe.throw("Enable salary import and choose a current assignment.")
    assigned = frappe.get_doc("Salary Structure Assignment", current.name)
    if (assigned.company != company() or assigned.employee != employee or
            assigned.get("custom_sr_archived") or assigned.docstatus == 2 or
            assigned.salary_structure not in {s.name for s in structures()}):
        frappe.throw("Invalid assignment for this company.", frappe.PermissionError)
    values = assigned.as_dict()
    values["from_date"] = str(getdate(day))
    result = salary_preview.assignment_breakdown(values)
    if result["warnings"] or result["incomplete"] or result["totals"]["additions"] or result["notices"]:
        frappe.throw("Resolve incomplete payroll inputs or warnings before importing fixed amounts.")
    apply_labels(result["lines"], label_template)
    rows, rules = [], {}
    for line in result["lines"]:
        if line["category"] not in GROUPS or line["amount"] is None:
            frappe.throw("Review variable salary components before importing.")
        if line.get("rule"):
            rule = frappe.get_doc("Payroll Rule", line["rule"])
            if rule.company != assigned.company:
                frappe.throw("Invalid payroll rule.", frappe.PermissionError)
            rules[rule.name] = str(rule.modified)
            if rule.template_code in ("EPF_EMPLOYEE", "EPF_EMPLOYER") and line["amount"]:
                validate_pf_share(line, result["currency"])
        rows.append(dict(group=GROUPS[line["category"]], label=line["label"],
                         monthly=line["amount"], is_recovery=int(bool(line.get("is_recovery")))))
    salary = appointment_salary.normalize(dict(currency=result["currency"], rows=rows,
        notes="Full-month salary from the effective assignment. Actual pay depends on attendance and adjustments."), strict=True)
    for key in ("gross", "net", "ctc", "deductions", "employer"):
        if Decimal(salary["totals"][key]["monthly"]) != Decimal(str(result["totals"][key])).quantize(Decimal("0.01")):
            frappe.throw("Assignment totals do not reconcile. Review payroll settings.")
    inputs = dict(source="assignment", structure=assigned.salary_structure, basis="Annual",
                  amount=salary["totals"]["ctc"]["annual"], pf="", esi="")
    if label_template:
        inputs["label_template"] = label_template
    record = dict(inputs=inputs, rules=rules, employee=employee, day=str(getdate(day)),
                  assignment=current.name, assignment_modified=str(assigned.modified),
                  structure_modified=str(frappe.db.get_value("Salary Structure", assigned.salary_structure, "modified")))
    record["quote"] = hashlib.sha256(json.dumps([record, salary], sort_keys=True).encode()).hexdigest()
    return dict(record=record, salary=salary, lines=result["lines"], assignment=current)


def calculate(employee, day, options):
    if not isinstance(options, dict):
        frappe.throw("Enter salary calculation inputs.")
    label_template = options.get("label_template")
    current = assignment(employee, day)
    if options.get("source") == "assignment":
        return assigned_quote(employee, day, current, label_template)
    structure = options.get("structure")
    if not isinstance(structure, str) or structure not in {r.name for r in structures()}:
        frappe.throw("Choose an active salary structure for this company.")
    if options.get("pf") not in ("Company rule", "Not applicable") or options.get("esi") not in ("Yes", "No"):
        frappe.throw("Confirm PF and ESIC eligibility before calculating.")
    split = options.get("ctc_split") in (1,"1")
    if split and current:
        for applicable, mode in ((options["pf"]=="Company rule", current.pf_cost_mode),
                                 (options["esi"]=="Yes", current.esi_cost_mode)):
            if applicable and mode != "Both shares from salary":
                frappe.throw("The assignment uses a different contribution basis. Review salary setup.")
    if current and not split and (
        current.pf_cost_mode == "Both shares from salary"
        or current.esi_cost_mode == "Both shares from salary"
    ):
        frappe.throw("Salary assignment recovers employer costs. Review cost sharing or use manual entry.")
    if current:
        assigned = frappe.get_doc("Salary Structure Assignment", current.name)
        if (
            assigned.get("rule_overrides")
            or (split and current.pf_cost_mode == "Both shares from salary"
                and assigned.get("pf_share_method") != "Approved company rules")
            or current.pf_override_method not in (None, "", "Company Rule", "Not Applicable")
            or (
                current.pf_cost_mode == "Employer share paid extra"
                and assigned.get("pf_share_method") != "Approved company rules"
            )
        ):
            frappe.throw("This assignment has custom payroll overrides. Review the terms manually.")
    annual = annual_amount(options.get("amount"), options.get("basis"))
    inputs = dict(
        structure=structure,
        basis=options["basis"],
        amount=str(options["amount"]),
        pf=options["pf"],
        esi=options["esi"],
    )
    basis = dict(salary_basis="Annual CTC", annual_ctc=float(annual))
    if split:
        inputs["ctc_split"] = 1
        basis = dict(salary_basis="Monthly Gross", monthly_gross=float(annual / 12),
                     pf_share_method="Approved company rules",
                     pf_cost_mode="Both shares from salary" if inputs["pf"]=="Company rule" else "Use existing setup",
                     esi_cost_mode="Both shares from salary" if inputs["esi"]=="Yes" else "Use existing setup")
    result = salary_preview.assignment_breakdown(
        dict(
            employee=employee,
            salary_structure=structure,
            from_date=str(getdate(day)),
            **basis,
            pf_override_method="Company Rule" if inputs["pf"] == "Company rule" else "Not Applicable",
            manage_payroll_profile=1,
            payroll_esi_applicable=int(inputs["esi"] == "Yes"),
            payroll_tds_applicable=0,
        )
    )
    if (not split and result["totals"]["recovery"]) or result["totals"]["additions"] or result["warnings"]:
        frappe.throw("Review payroll cost sharing and structure warnings before using automatic CTC.")
    # Keep each employer share once. Payroll also exposes it as a recovery row.
    expected = {key: Decimal(str(amount)).quantize(Decimal("0.01")) for key, amount in result["totals"].items()}
    if split:
        if expected["recovery"] != expected["employer"]:
            frappe.throw("Employer shares do not match the CTC allocation. Review the payroll rules.")
        expected["gross"] -= expected["recovery"]
        expected["deductions"] -= expected["recovery"]
        result["lines"] = [line for line in result["lines"] if not line.get("is_recovery")]
    apply_labels(result["lines"], label_template)
    if label_template:
        inputs["label_template"] = label_template
    rows, rules, deferred, codes = [], {}, [], []
    for line in result["lines"]:
        if line["category"] not in GROUPS:
            frappe.throw("Review the component group for " + line["label"])
        code = ""
        if line.get("rule"):
            rule = frappe.get_doc("Payroll Rule", line["rule"])
            rules[rule.name] = str(rule.modified)
            code = rule.template_code or ""
            codes.append(code)
            if code in ("ESI_EMPLOYEE", "ESI_EMPLOYER"):
                from sr_hrms.services.payroll_rules import validate_esi_eligibility

                validate_esi_eligibility(rule)
            if rule.condition_expression:
                line["eligibility"] = "Eligibility: " + rule.condition_expression
        if line["amount"] is None:
            if not code.startswith("TDS"):
                frappe.throw("Payroll cannot estimate " + line["label"] + ". Review this item manually.")
            deferred.append(line["label"])
            continue
        if code in ("EPF_EMPLOYEE", "EPF_EMPLOYER") and inputs["pf"] == "Company rule":
            validate_pf_share(line, result["currency"])
            line["eligibility"] = f"Monthly PF cap for this share: {line['pf_cap']:,.2f}"
        rows.append(dict(group=GROUPS[line["category"]], label=line["label"], monthly=line["amount"]))
    for prefix, enabled in [("EPF", inputs["pf"] == "Company rule"), ("ESI", inputs["esi"] == "Yes")]:
        counts = [codes.count(prefix + "_" + side) for side in ("EMPLOYEE", "EMPLOYER")]
        if (enabled or any(counts)) and counts != [1, 1]:
            frappe.throw("Check approved employee and employer rules for " + prefix + ".")
    notes = "Estimated full-month salary before TDS. Actual pay depends on attendance and payroll deductions."
    if deferred:
        notes += " Excludes tax calculated during payroll (" + ", ".join(deferred) + ")."
    salary = appointment_salary.normalize(
        dict(currency=result["currency"], rows=rows, notes=notes,ctc_split=split), strict=True
    )
    totals = salary["totals"]
    if Decimal(totals["ctc"]["annual"]) != annual or any(
        # The payroll engine adds employer shares as floats. Compare in paise.
        Decimal(totals[key]["monthly"]) != expected[key]
        for key in ("gross", "net", "ctc", "deductions", "employer")
    ):
        frappe.throw("The salary table and payroll totals do not reconcile. Review the structure or CTC.")
    record = dict(
        inputs=inputs,
        rules=rules,
        employee=employee,
        day=str(getdate(day)),
        structure_modified=str(frappe.db.get_value("Salary Structure", structure, "modified")),
        assignment=current.name if current else None,
        assignment_modified=current.modified if current else None,
    )
    record["quote"] = hashlib.sha256(json.dumps([record, salary], sort_keys=True).encode()).hexdigest()
    return dict(record=record, salary=salary, lines=result["lines"], assignment=current)


def checked(employee, day, record, salary):
    if not isinstance(record, dict):
        frappe.throw("Review the calculated salary again.")
    fresh = calculate(employee, day, record.get("inputs") or {})
    if (
        record.get("quote") != fresh["record"]["quote"]
        or appointment_salary.normalize(salary) != fresh["salary"]
    ):
        frappe.throw("Salary inputs, rules or amounts changed. Recalculate and review the annexure.")
    return fresh["record"]


def attach(doc, details, values, old):
    offer = values.get("offer")
    if any(row.get("is_recovery") for row in (details.get("salary_breakup") or {}).get("rows", [])):
        if not offer or offer.get("inputs", {}).get("source") != "assignment":
            frappe.throw("Import the assignment to use employer cost recovery.")
    if offer:
        if not details["template_snapshot"].get("offer_structure"):
            frappe.throw("Ask an administrator to enable automatic calculation on this template.")
        if details["template_snapshot"].get("letter_kind") != "Appointment Letter":
            frappe.throw("Choose an appointment letter template.")
        if not all(details["values"].get(k) for k in ("joining_date", "annual_ctc", "monthly_ctc")):
            frappe.throw("Confirm joining date and both CTC amounts before saving.")
        if offer.get("inputs", {}).get("source") != "assignment" and bool(details["template_snapshot"].get("offer_ctc_split")) != bool(offer.get("inputs", {}).get("ctc_split")):
            frappe.throw("Calculation basis has changed. Recalculate the offer.")
        snapshot = details["template_snapshot"]
        expected_template = snapshot["name"] if snapshot.get("offer_labels") else None
        if offer.get("inputs", {}).get("label_template") != expected_template:
            frappe.throw("Salary label settings changed. Recalculate the offer.")
        details["offer"] = checked(
            doc.employee, details["values"]["joining_date"], offer, details["salary_breakup"]
        )
        appointment_salary.validate_letter(details["salary_breakup"], details["values"])
        salary = details["salary_breakup"]
        expected = salary["currency"] + " " + salary["totals"]["ctc"]["monthly"] + " per month (CTC)"
        if details["values"].get("salary") != expected:
            frappe.throw("Salary wording changed. Recalculate the CTC or switch to manual entry.")
    elif old.get("offer") or values.get("override_reason"):
        reason = str(values.get("override_reason") or "").strip()
        if not reason or len(reason) > 500:
            frappe.throw("Enter a reason for replacing calculated salary rows (up to 500 characters).")
        details["history"].append(
            dict(
                action="Manual salary override",
                reason=reason,
                actor=frappe.session.user,
                at=frappe.utils.now(),
            )
        )
