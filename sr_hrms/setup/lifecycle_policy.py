"""Additive schema only: never enable rules or rewrite existing records on migrate."""
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def fields():
    company = [
        dict(fieldname="lifecycle_section", fieldtype="Section Break", label="Training and Notice Buyout"),
        dict(fieldname="lifecycle_effective_from", fieldtype="Date", label="Lifecycle Policy Effective From"),
        dict(fieldname="training_enabled", fieldtype="Check", label="Enable Training Tracking", default="0"),
        dict(fieldname="training_designation", fieldtype="Link", options="Designation", label="Training Designation"),
        dict(fieldname="training_days", fieldtype="Int", label="Training Calendar Days", default="5"),
        dict(fieldname="notice_buyout_enabled", fieldtype="Check", label="Enable Automatic Notice Buyout", default="0"),
        dict(fieldname="notice_required_days", fieldtype="Int", label="Required Notice Calendar Days", default="30"),
        dict(fieldname="notice_divisor", fieldtype="Select", label="Basic Salary Daily Rate Divisor",
             options="Fixed 30\nCalendar days in exit month", default="Fixed 30",
             description="Opt-in for NEW managed exits only. Existing exit snapshots are preserved. Recovery uses the full monthly Basic component effective on the last working date."),
    ]
    separation = [
        dict(fieldname="notice_section", fieldtype="Section Break", label="Automatic Notice Buyout", depends_on="eval:doc.custom_sr_notice_snapshot"),
        dict(fieldname="notice_snapshot", fieldtype="Long Text", label="Notice Policy Snapshot", read_only=1, hidden=1),
        dict(fieldname="notice_start", fieldtype="Date", label="First Notice-Service Date",
             description="Start and last working date both count. For zero days served, use the day after the last working date."),
        dict(fieldname="notice_waived_days", fieldtype="Int", label="Notice Days Proposed for Waiver", default="0"),
        dict(fieldname="notice_waiver_reason", fieldtype="Small Text", label="Waiver Reason / Approval Evidence"),
        dict(fieldname="notice_served", fieldtype="Int", label="Notice Days Served", read_only=1),
        dict(fieldname="notice_shortfall", fieldtype="Int", label="Notice Shortfall Before Waiver", read_only=1),
        dict(fieldname="notice_basic", fieldtype="Currency", options="currency", label="Full Monthly Basic", read_only=1),
        dict(fieldname="notice_divisor_days", fieldtype="Int", label="Daily Rate Divisor", read_only=1),
        dict(fieldname="notice_assignment", fieldtype="Link", options="Salary Structure Assignment", label="Basic Salary Source", read_only=1),
        dict(fieldname="notice_amount", fieldtype="Currency", options="currency", label="Notice Recovery Included in Deductions", read_only=1),
        dict(fieldname="notice_evidence", fieldtype="Small Text", label="Notice Calculation", read_only=1),
    ]
    for rows in (company, separation):
        previous = None
        for row in rows:
            row["fieldname"] = "custom_sr_" + row["fieldname"]
            if previous:
                row["insert_after"] = previous
            previous = row["fieldname"]
    return {"Company": company, "Employee Separation": separation}


def install():
    create_custom_fields(fields(), update=True)
