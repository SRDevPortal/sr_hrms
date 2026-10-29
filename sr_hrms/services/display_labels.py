"""Human-readable labels for legacy navigation IDs; never change access roles/routes."""

DISPLAY_LABELS = {
    "HR Home HRO": "HR Home",
    "HR Setup HRO": "HR Setup",
    "HR Reports HRO": "HR Reports",
    "People Operations HRO": "People Operations",
    "Attendance Operations HRO": "Attendance Operations",
    "Leave Operations HRO": "Leave Operations",
    "Payroll Operations HRO": "Payroll Operations",
    "Payroll Readiness HRO": "Payroll Readiness",
    "Employee Leave Balance HRO": "Employee Leave Balance",
    "Employee Joining and Exits HRO": "Employee Joining and Exits",
    "Holiday HRO Calendar": "Holiday Calendar",
    "Employee HRO attendance & leave": "Employee attendance & leave",
    "Comp-off & Holiday HRO Work": "Comp-off & Holiday Work",
    "My HR HRO": "My HR",
    "Admin HRO": "Admin",
    "HR HRO": "HR",
    "Employee HRO": "Employee",
    "HR Manager HRO": "HR Manager",
    "HR User HRO": "HR User",
    "Accounts Manager HRO": "Accounts Manager",
    "Accounts User HRO": "Accounts User",
    "HRMS Payslip HRO": "HRMS Payslip",
}


def add_boot_labels(bootinfo):
    # Copy: get_messages_for_boot may return a cached shared translation dictionary.
    messages = dict(bootinfo.get("__messages") or {})
    for identifier, label in DISPLAY_LABELS.items():
        messages[identifier] = messages.get(label) or label
    bootinfo["__messages"] = messages
