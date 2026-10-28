"""Bootstrap empty absence setup; preserve all existing/disabled policy choices."""
import frappe

CATEGORIES = (
    dict(label='WFH', behavior='Work From Home', enabled=1, allow_half_day=1),
    dict(label='Party', behavior='Party', enabled=1, allow_half_day=0),
    dict(label='Leave', behavior='Leave', enabled=1, allow_half_day=1),
)
LEAVE_TYPES = ('Casual Leave', 'Sick Leave', 'Earned Leave', 'Leave Without Pay')


def install():
    from sr_hrms.single_company import resolve_company
    company = resolve_company(None)
    if not company or not frappe.db.exists('DocType', 'Absence Settings'):
        return
    # Serialize setup on the company; repeated migration must not duplicate rows.
    frappe.get_doc('Company', company, for_update=True)
    settings = frappe.get_single('Absence Settings')
    if not settings.categories:
        for values in CATEGORIES:
            settings.append('categories', dict(values))
        settings.save(ignore_permissions=True)
    # Do not re-enable disabled types or add choices to a customized company.
    if frappe.db.exists('Leave Type', {'company': company}):
        return
    for label in LEAVE_TYPES:
        unpaid = label == 'Leave Without Pay'
        frappe.get_doc(dict(doctype='Leave Type', company=company,
            leave_type_name=f'{label} [{company}]', disabled=0, allow_half_day=1,
            leave_category='Leave Without Pay' if unpaid else 'Paid Leave',
            is_leave_without_pay=int(unpaid))).insert(ignore_permissions=True)
