from frappe import _


def get_data():
    return {
        "fieldname": "employee",
        "transactions": [
            {
                "label": _("Employment"),
                "items": ["Employee Company Transfer HRO", "Employee Profile Change Request HRO"],
            },
            {
                "label": _("Attendance HRO"),
                "items": [
                    "Work Schedule Assignment HRO",
                    "Shift Assignment HRO",
                    "Employee Checkin HRO",
                    "Attendance HRO",
                    "Attendance Request HRO",
                    "Attendance Regularization HRO",
                ],
            },
            {
                "label": _("Leave"),
                "items": [
                    "Leave Policy Assignment HRO",
                    "Leave Allocation HRO",
                    "Leave Application HRO",
                    "Leave Balance Adjustment HRO",
                ],
            },
            {
                "label": _("Payroll and Comp Off"),
                "items": [
                    "Salary Structure Assignment HRO",
                    "Employee Payroll Profile HRO",
                    "Salary Slip HRO",
                    "Comp Off Request HRO",
                    "Comp Off Ledger Entry HRO",
                ],
            },
        ],
    }
