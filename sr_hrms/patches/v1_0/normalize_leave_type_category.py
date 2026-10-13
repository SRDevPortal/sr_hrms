import frappe


def execute():
    if not frappe.db.table_exists("Leave Type HRO"):
        return
    frappe.reload_doc("hrms", "doctype", "leave_type")
    frappe.db.sql(
        """
        update `tabLeave Type HRO`
        set leave_category = case
            when is_leave_without_pay = 1 then 'Leave Without Pay'
            else 'Paid Leave'
        end
        """
    )
