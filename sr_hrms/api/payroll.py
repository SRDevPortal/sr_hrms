import frappe

from sr_hrms.services import employee_gateway


@frappe.whitelist(methods=["POST"])
def create_replacement(payroll_entry):
    """Create a successor without attempting to edit the cancelled source."""
    doc = employee_gateway.get_doc("Payroll Entry", payroll_entry)
    doc.check_permission("read")
    # The workflow method enforces company payroll-manager permissions,
    # source status, dates and duplicate-period protection.
    return doc.create_replacement()
