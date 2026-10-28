from sr_hrms.single_company import can_manage_operational_document
"""Application rules supplement, rather than replace, standard controllers."""
import frappe
from sr_hrms.setup.native_master_schema import LABELS


def before_naming(doc, method=None):
    if doc.doctype in {"Employee Grade", "Shift Type"} and doc.get(LABELS[doc.doctype]) and not doc.name:
        doc.name = frappe.generate_hash(length=10)


def validate(doc, method=None):
    label = LABELS[doc.doctype]
    if doc.get(label):
        doc.set(label, " ".join(doc.get(label).split()))
    elif doc.doctype == "Employee Grade":
        doc.grade_name = doc.name
    old = doc.get_doc_before_save()
    if old and old.get("company") != doc.get("company"):
        frappe.throw("Company cannot be changed after this record is created.")
    if doc.get("company") and doc.get(label) and frappe.db.exists(doc.doctype, {
            "company": doc.company, label: doc.get(label), "name": ["!=", doc.name or ""]}):
        frappe.throw("This employment master already exists in the company.")
    if doc.doctype == "Department" and doc.parent_department:
        parent = frappe.db.get_value("Department", doc.parent_department, ["company", "is_group"], as_dict=True)
        if not parent or not parent.is_group or parent.company not in (None, "", doc.company):
            frappe.throw("Parent Department must be a group in the same company or the standard root.")
    if doc.doctype == "Shift Type":
        _shift_policy(doc)


def _shift_policy(doc):
    if doc.get("shift_name"):
        doc.enable_auto_attendance = 0
    from frappe.utils import get_time, flt
    doc.is_overnight_shift = int(get_time(doc.end_time) <= get_time(doc.start_time))
    if min(doc.begin_check_in_before_shift_start_time or 0, doc.allow_check_out_after_shift_end_time or 0) < 0:
        frappe.throw("Shift check-in window values cannot be negative.")
    if not doc.get("attendance_policy"):
        if doc.get("shift_name"):
            frappe.throw("Select an Attendance Policy for this shift.")
        return  # Unmanaged native shifts keep their upstream configuration.
    policy = frappe.get_doc("Attendance Policy", doc.attendance_policy)
    if policy.company != doc.company or policy.disabled:
        frappe.throw("Choose an enabled Attendance Policy from this company.")
    doc.working_hours_threshold_for_half_day = flt(policy.minimum_hours_present)
    doc.working_hours_threshold_for_absent = flt(policy.minimum_hours_half_day)
    doc.determine_check_in_and_check_out = "Strictly based on Log Type in Employee Checkin"
    doc.working_hours_calculation_based_on = (
        "First Check-in and Last Check-out" if policy.checkin_pairing_method == "First IN / Last OUT"
        else "Every Valid Check-in and Check-out")
    doc.enable_late_entry_marking = 1
    doc.enable_early_exit_marking = 1
    doc.late_entry_grace_period = policy.late_entry_grace_minutes or 0
    doc.early_exit_grace_period = policy.early_exit_grace_minutes or 0


def on_trash(doc, method=None):
    if not can_manage_operational_document(doc):
        frappe.throw("Disable company masters instead of deleting them.", frappe.PermissionError)
