"""Apply the requested Bharat layout once; later HR choices remain configurable."""
def execute():
    import frappe
    from frappe.utils import cint
    from sr_hrms.single_company import company
    if company() != 'Bharat Homeopathy Private Limited':
        return
    marker = 'sr_hrms.bharat_appointment_layout_v1'
    if frappe.db.exists('Patch Log', {'patch': marker}):
        return
    names = frappe.get_all('Appointment Letter Template', filters={
        'company': company(), 'title': 'Bharat Appointment Letter - Khushboo Mishra'}, pluck='name')
    if not names:
        return
    from sr_hrms.services.appointments import save
    for name in names:
        doc = frappe.get_doc('Appointment Letter Template', name)
        doc.hide_employee_code = 1
        doc.heading_alignment = 'Center'
        doc.revision = cint(doc.revision) + 1
        save(doc)
    frappe.get_doc({'doctype': 'Patch Log', 'patch': marker}).insert(ignore_permissions=True)
