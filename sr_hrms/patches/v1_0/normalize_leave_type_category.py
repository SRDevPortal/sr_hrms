import frappe


def execute():
    if not frappe.db.exists("DocType", "Leave Type HRO"):
        return
    if not frappe.db.has_column("Leave Type HRO", "leave_category"):
        frappe.db.add_column("Leave Type HRO", "leave_category", "Data")
    frappe.db.sql(
        """
        update `tabLeave Type HRO`
        set leave_category = case
            when is_leave_without_pay = 1 then 'Leave Without Pay'
            else 'Paid Leave'
        end
        """
    )
