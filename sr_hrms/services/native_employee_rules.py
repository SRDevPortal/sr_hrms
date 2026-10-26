"""Existing employee-form rules applied to standard Employee storage."""
import re

import frappe
from frappe.utils import getdate, now_datetime, flt


def validate_employee(doc, contract, old=None):
    mapping = contract["mapping"]

    def target(key):
        return mapping[key]["target"]

    def get(key):
        value = doc.get(target(key))
        child_mapping = contract.get("child_mappings", {}).get(key)
        if child_mapping:
            return [frappe._dict({source: row.get(destination) for source, destination in child_mapping.items()})
                    for row in value or []]
        return value

    def set_value(key, value):
        doc.set(target(key), value)

    for key in ("first_name", "middle_name", "last_name", "preferred_name"):
        set_value(key, " ".join((get(key) or "").split()))
    set_value("original_joining_date", get("current_company_joining_date"))
    if get("date_of_birth") and get("current_company_joining_date"):
        if getdate(get("date_of_birth")) >= getdate(get("current_company_joining_date")):
            frappe.throw("Date of birth must precede joining date.")
    if get("status") != "Pending Onboarding":
        required = ("date_of_birth", "gender", "department", "designation", "employment_type",
                    "current_company_joining_date")
        missing = [key for key in required if not get(key)]
        if missing:
            frappe.throw("Complete employee details before activation: " + ", ".join(missing), frappe.MandatoryError)
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_/-]{0,29}", doc.employee_number or ""):
        frappe.throw("Employee code must contain 1–30 letters, digits, hyphens, underscores or slashes.")
    for key in ("department", "designation", "employment_type", "employee_grade", "work_location"):
        if not get(key):
            continue
        field = doc.meta.get_field(target(key))
        linked = frappe.get_doc(field.options, get(key))
        if linked.get("company") and linked.company != doc.company:
            frappe.throw("Linked record is outside the configured company.", frappe.PermissionError)
        if linked.get("disabled"):
            frappe.throw(key + " is disabled.")
    for key in ("manager", "reports_to"):
        if not get(key):
            continue
        manager = frappe.db.get_value("Employee", get(key), ["company", "status"], as_dict=True)
        if get(key) == doc.name or not manager or manager.company != doc.company:
            frappe.throw("Choose a reporting employee from this company other than this employee.")
        if (key == "manager" and manager.status != "Active") or manager.status == "Left":
            frappe.throw("Choose an active reporting employee.")
    visited = {doc.name}
    current = get("reports_to")
    while current:
        if current in visited:
            frappe.throw("The reporting structure contains a cycle.")
        visited.add(current)
        current = frappe.db.get_value("Employee", current, "reports_to")
    for first, last in (("current_company_joining_date", "confirmation_date"),
                        ("current_company_joining_date", "probation_end_date"),
                        ("current_company_joining_date", "contract_end_date"),
                        ("resignation_date", "last_working_date"), ("last_working_date", "relieving_date")):
        if get(first) and get(last) and getdate(get(first)) > getdate(get(last)):
            frappe.throw(first + " cannot be after " + last)
    if get("status") == "Exited" and not get("last_working_date"):
        frappe.throw("Last Working Date is required for an exited employee.")

    primary = set()
    for row in get("addresses") or []:
        if row.pin_code and not re.fullmatch(r"[0-9]{6}", row.pin_code):
            frappe.throw("Address PIN Code must contain 6 digits.")
        if row.is_primary:
            if row.address_type in primary:
                frappe.throw("Only one primary address of each type is allowed.")
            primary.add(row.address_type)
    if sum(bool(row.is_primary) for row in get("emergency_contacts") or []) > 1:
        frappe.throw("Only one primary Emergency Contact is allowed.")
    if sum(flt(row.nomination_percentage) for row in get("dependants") or [] if row.is_nominee) > 100:
        frappe.throw("Total dependant nomination percentage cannot exceed 100%.")
    for row in get("education") or []:
        if not row.qualification or not row.institution:
            frappe.throw("Education qualification and institution are required.", frappe.MandatoryError)
        if row.from_year and row.to_year and row.from_year > row.to_year:
            frappe.throw("Education From Year cannot exceed To Year.")
        if row.to_year and row.to_year > now_datetime().year + 10:
            frappe.throw("Education To Year is not reasonable.")
    for row in get("previous_experience") or []:
        if not all(row.get(key) for key in ("employer", "designation", "from_date", "to_date")):
            frappe.throw("Previous employment requires employer, designation and both dates.", frappe.MandatoryError)
        if row.from_date and row.to_date and getdate(row.from_date) > getdate(row.to_date):
            frappe.throw("Experience From Date cannot exceed To Date.")
    old_documents = {r.name: r for r in old.get(target("employee_documents")) or []} if old else {}
    for row in get("employee_documents") or []:
        if row.issue_date and row.expiry_date and getdate(row.issue_date) > getdate(row.expiry_date):
            frappe.throw("Document Issue Date cannot exceed Expiry Date.")
        previous = old_documents.get(row.name)
        if previous and previous.document_file != row.document_file:
            row.verification_status = 'Pending'
        if row.verification_status == "Verified":
            already_verified = previous and previous.verification_status == "Verified"
            row.verified_by = previous.verified_by if already_verified else frappe.session.user
            row.verified_on = previous.verified_on if already_verified else now_datetime()
        else:
            row.verified_by = row.verified_on = None

    patterns = {"pan_number": r"[A-Z]{5}[0-9]{4}[A-Z]", "aadhaar_number": r"[2-9][0-9]{11}",
                "uan": r"[0-9]{12}", "pf_member_id": r"[A-Z0-9/-]{5,30}", "esic_ip_number": r"[0-9]{10,17}"}
    masks = {"bank_account_number": "bank_account_masked", "pan_number": "pan_masked",
             "aadhaar_number": "aadhaar_masked", "uan": "uan_masked",
             "pf_member_id": "pf_member_id_masked", "esic_ip_number": "esic_ip_number_masked"}
    for key, mask in masks.items():
        raw = get(key)
        value = str(raw) if raw and set(str(raw)) != {"*"} else ""
        if not value and not doc.is_new():
            value = doc.get_password(target(key), raise_exception=False) or ""
        if value and key in patterns:
            value = re.sub(r"\s+", "", value).upper()
            if not re.fullmatch(patterns[key], value):
                frappe.throw(key + " has an invalid format.")
            if raw and set(str(raw)) != {"*"}:
                set_value(key, value)
        set_value(mask, "X" * max(len(value) - 4, 0) + value[-4:] if value else "")
    if get("ifsc"):
        value = get("ifsc").replace(" ", "").upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", value):
            frappe.throw("IFSC has an invalid format.")
        set_value("ifsc", value)
    files = [get("image"), get("cancelled_cheque")]
    for table, field in (("education", "document"), ("previous_experience", "document"),
                         ("employee_documents", "document_file")):
        files.extend(row.get(field) for row in get(table) or [])
    for url in filter(None, files):
        if not str(url).startswith("/private/files/") and not frappe.db.get_value("File", {"file_url": url}, "is_private"):
            frappe.throw("Employee attachments must be private files.")
    history = get("company_history") or []
    previous_history = old.get(target("company_history")) or [] if old else []
    def history_values(rows):
        return [{f.fieldname: row.get(f.fieldname) for f in row.meta.fields
                 if f.fieldtype not in {"Section Break", "Column Break"}} for row in rows]
    if history_values(history) != history_values(previous_history):
        frappe.throw("Employment history cannot be edited directly.")
