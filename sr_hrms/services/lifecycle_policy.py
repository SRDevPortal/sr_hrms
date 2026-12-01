"""Opt-in training and notice recovery; existing exits keep their original rules."""
import calendar
import json
import re
from contextvars import ContextVar
from decimal import Decimal, ROUND_HALF_UP

import frappe
from frappe.utils import add_days, cint, date_diff, flt, getdate, today
from sr_hrms.services import employee_gateway as g
from sr_hrms.services.attendance.rules import require_company_hr_manager

PREFIX = "custom_sr_"
ENROLLING = ContextVar("hr_training_enrolling", default=False)


def settings(company):
    doc = frappe.get_doc("Company", company)
    return {key: doc.get(PREFIX + key) for key in (
        "lifecycle_effective_from", "training_enabled", "training_designation", "training_days",
        "notice_buyout_enabled", "notice_required_days", "notice_divisor")}


def validate_company(doc, method=None):
    if not (doc.get(PREFIX + "training_enabled") or doc.get(PREFIX + "notice_buyout_enabled")):
        return
    if not doc.get(PREFIX + "lifecycle_effective_from"):
        frappe.throw("Set the lifecycle policy effective date before enabling it.")
    if doc.get(PREFIX + "training_enabled"):
        if not doc.get(PREFIX + "training_designation") or not 1 <= cint(doc.get(PREFIX + "training_days")) <= 365:
            frappe.throw("Training needs a designation and 1–365 calendar days.")
    if doc.get(PREFIX + "notice_buyout_enabled"):
        if not 1 <= cint(doc.get(PREFIX + "notice_required_days")) <= 365:
            frappe.throw("Required notice must be 1–365 days.")
        if doc.get(PREFIX + "notice_divisor") not in ("Fixed 30", "Calendar days in exit month"):
            frappe.throw("Select the notice-buyout divisor.")


def applies(cfg, day, feature):
    return bool(cint(cfg.get(feature)) and cfg.get("lifecycle_effective_from") and
                getdate(day) >= getdate(cfg["lifecycle_effective_from"]))


def enroll(employee):
    """Caller must be HR, or the trusted activation hook; no email/payroll changes."""
    emp = frappe.get_doc("Employee", employee, for_update=True)
    cfg = settings(emp.company)
    if (emp.status != "Active" or emp.get("custom_sr_status") not in (None, "", "Active") or
            not applies(cfg, emp.date_of_joining, "training_enabled") or
            emp.designation != cfg.get("training_designation")):
        return None
    existing = frappe.db.get_value("HR Employee Training", {"employee": emp.name}, "name")
    if existing:
        return existing
    doc = frappe.get_doc(dict(doctype="HR Employee Training", employee=emp.name))
    token = ENROLLING.set(True)
    try:
        doc.insert(ignore_permissions=True)
    finally:
        ENROLLING.reset(token)
    return doc.name


def on_employee_update(doc, method=None):
    old = doc.get_doc_before_save()
    if doc.status == "Active" and (not old or old.status != "Active" or
            old.get("custom_sr_status") != doc.get("custom_sr_status")):
        enroll(doc.name)


@frappe.whitelist(methods=["POST"])
def enroll_training(employee):
    emp = frappe.get_doc("Employee", employee)
    require_company_hr_manager(emp.company)
    name = enroll(employee)
    if not name:
        frappe.throw("This employee is not eligible under the enabled training policy.")
    return name


def notice_math(required, start, end, waived, basic, divisor):
    """Calendar notice includes start and last working date; rounding happens once."""
    required, waived = cint(required), cint(waived)
    if not 1 <= required <= 365 or getdate(start) > getdate(add_days(end, 1)):
        frappe.throw("Notice start cannot be later than the day after last working date; check required days.")
    served = min(required, date_diff(end, start) + 1)
    shortfall = required - served
    if waived < 0 or waived > shortfall:
        frappe.throw("Waived days must be between zero and the notice shortfall.")
    if not Decimal(str(basic)).is_finite() or Decimal(str(basic)) < 0:
        frappe.throw("Basic salary must be a finite non-negative amount.")
    if divisor not in ("Fixed 30", "Calendar days in exit month"):
        frappe.throw("Invalid notice divisor.")
    days = 30 if divisor == "Fixed 30" else calendar.monthrange(getdate(end).year, getdate(end).month)[1]
    recovery_days = shortfall - waived
    amount = (Decimal(str(basic)) * recovery_days / days).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return dict(served=served, shortfall=shortfall, recovery_days=recovery_days,
                divisor=days, amount=float(amount))


def monthly_basic(employee, company, day):
    from sr_hrms.services.payroll import get_active_salary_assignment
    from sr_hrms.services.salary_preview import assignment_breakdown
    assignment = get_active_salary_assignment(employee, company, day, day)
    if not assignment:
        frappe.throw("Notice buyout needs an active salary assignment on the last working date.")
    doc = g.get_doc("Salary Structure Assignment", assignment.name)
    values = doc.as_dict()
    values["from_date"] = str(day)
    result = assignment_breakdown(values)
    if not result.get("basic_complete") or flt(result.get("monthly_basic")) <= 0:
        frappe.throw("Notice buyout needs a positive, fully calculated Basic salary component.")
    return flt(result["monthly_basic"]), assignment.name


def calculate_notice(doc):
    old = doc.get_doc_before_save()
    if old and doc.status == "Cancelled":
        # Cancelling an unused draft must not depend on a still-active salary
        # assignment. Keep its last estimate as historical evidence only.
        for field in doc.meta.fields:
            if field.fieldname.startswith(PREFIX + "notice_"):
                doc.set(field.fieldname, old.get(field.fieldname))
        return flt(old.get(PREFIX + "notice_amount"))
    snapshot = old.get(PREFIX + "notice_snapshot") if old else None
    # Never enrol an existing exit implicitly, including legacy exits saved after migration.
    if doc.is_new():
        cfg = settings(doc.company)
        snapshot = json.dumps(dict(enabled=1, required=cint(cfg["notice_required_days"]),
            divisor=cfg["notice_divisor"], effective_from=str(cfg["lifecycle_effective_from"]))) if applies(
                cfg, doc.last_working_date, "notice_buyout_enabled") else None
    doc.set(PREFIX + "notice_snapshot", snapshot)
    for key in ("notice_amount", "notice_basic", "notice_served", "notice_shortfall", "notice_divisor_days"):
        doc.set(PREFIX + key, 0)
    doc.set(PREFIX + "notice_evidence", "")
    doc.set(PREFIX + "notice_assignment", None)
    if not snapshot:
        return 0
    if any(row.category == "Deduction" and re.search(r"\bnotice\b", row.description or "", re.I)
           for row in doc.settlement_items or []):
        frappe.throw("Automatic notice buyout is enabled. Remove the manual notice deduction to avoid double recovery.")
    cfg = json.loads(snapshot)
    if getdate(doc.last_working_date) < getdate(cfg["effective_from"]):
        frappe.throw("Last working date cannot precede this exit's notice-policy effective date.")
    start = doc.get(PREFIX + "notice_start")
    if not start:
        doc.set(PREFIX + "notice_evidence", "Pending: enter the first notice-service date before settlement approval.")
        return 0
    emp = g.get_doc("Employee HRO", doc.employee)
    if getdate(start) < getdate(emp.current_company_joining_date):
        frappe.throw("Notice service cannot start before joining this company.")
    waived = doc.get(PREFIX + "notice_waived_days") or 0
    if flt(waived) != cint(waived):
        frappe.throw("Waived notice days must be whole calendar days.")
    if cint(waived) and not (doc.get(PREFIX + "notice_waiver_reason") or "").strip():
        frappe.throw("Record the waiver reason; the settlement approver approves this waiver.")
    result = notice_math(cfg["required"], start, doc.last_working_date, waived, 0, cfg["divisor"])
    basic, assignment = (monthly_basic(doc.employee, doc.company, doc.last_working_date)
                         if result["recovery_days"] else (0, None))
    result = notice_math(cfg["required"], start, doc.last_working_date, waived, basic, cfg["divisor"])
    for key, value in dict(notice_amount=result["amount"], notice_basic=basic,
                           notice_served=result["served"], notice_shortfall=result["shortfall"],
                           notice_divisor_days=result["divisor"], notice_assignment=assignment).items():
        doc.set(PREFIX + key, value)
    evidence = (f"Required {cfg['required']} days; served {result['served']} (inclusive calendar dates); "
                f"shortfall {result['shortfall']}; waived {cint(waived)}; "
                f"Basic {basic:.2f} / {result['divisor']} x {result['recovery_days']} = {result['amount']:.2f}. "
                "Waiver, if any, requires final settlement approval. Do not add a duplicate manual notice deduction.")
    doc.set(PREFIX + "notice_evidence", evidence)
    return result["amount"]


def require_notice_ready(doc):
    if doc.get(PREFIX + "notice_snapshot") and not doc.get(PREFIX + "notice_start"):
        frappe.throw("Enter the first notice-service date before approving settlement.")
    if doc.get(PREFIX + "notice_snapshot") and frappe.db.get_value("Employee", doc.employee, "user_id") == frappe.session.user:
        frappe.throw("Another authorised reviewer must approve your notice settlement.", frappe.PermissionError)
