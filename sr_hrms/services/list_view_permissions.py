"""Optional list-view metadata must not require additional HRMS privileges."""
import frappe


@frappe.whitelist()
def get_kanban_boards(doctype):
    from sr_hrms.single_company import company, effective_roles
    from frappe.desk.doctype.kanban_board.kanban_board import get_kanban_boards as native

    # Limit compatibility behavior to this app's configured HRMS users. Do not
    # grant board access or mask errors for users who are entitled to use Kanban.
    if (company() and set(effective_roles()) &
            {'Employee HRO', 'HR HRO', 'Admin HRO', 'HR Manager HRO', 'HR User HRO'}
            and not frappe.has_permission('Kanban Board', 'read')):
        return []
    return native(doctype)
