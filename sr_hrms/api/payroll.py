import frappe

from sr_hrms.services import employee_gateway


@frappe.whitelist(methods=["GET"])
def download_payslip(name):
    """Render the existing payslip template without remote Desk CSS dependencies."""
    doc = employee_gateway.get_doc("Salary Slip", name)
    doc.check_permission("read")
    doc.check_permission("print")
    if doc.status != "Submitted":
        frappe.throw("Submit the salary slip before downloading its PDF.")
    body = frappe.render_template("templates/print_formats/hrms_payslip.html", {"doc": doc})
    html = ('<!doctype html><html><head><meta charset="utf-8">'
            '<style>body{margin:0}.print-format{padding:0} '
            '@page{size:A4;margin:15mm}</style></head>'
            '<body class="print-format">' + body + '</body></html>')
    from frappe.utils.pdf import get_pdf
    import re
    content = get_pdf(html, options={"page-size":"A4", "margin-top":"15mm",
        "margin-bottom":"15mm", "margin-left":"15mm", "margin-right":"15mm",
        "disable-javascript":"", "disable-local-file-access":""})
    frappe.local.response.update(type="pdf", filename="Payslip-" + re.sub(r"[^a-zA-Z0-9_-]", "_", doc.name) + ".pdf",
        filecontent=content)


@frappe.whitelist(methods=["POST"])
def create_replacement(payroll_entry):
    """Create a successor without attempting to edit the cancelled source."""
    doc = employee_gateway.get_doc("Payroll Entry", payroll_entry)
    doc.check_permission("read")
    # The workflow method enforces company payroll-manager permissions,
    # source status, dates and duplicate-period protection.
    return doc.create_replacement()
