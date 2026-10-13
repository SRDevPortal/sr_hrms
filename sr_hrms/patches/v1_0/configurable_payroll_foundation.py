import frappe


def execute():
    """Backfill new payroll fields without changing historical Salary Slips."""
    if frappe.db.table_exists("Salary Component HRO"):
        frappe.db.sql(
            """
            update `tabSalary Component HRO`
            set payroll_category = case
                when component_type = 'Deduction' then 'Employee Deduction'
                else 'Earning'
            end
            where coalesce(payroll_category, '') = ''
            """
        )
        frappe.db.sql(
            """
            update `tabSalary Component HRO`
            set affects_gross = 0, affects_net_pay = 1, affects_ctc = 0
            where payroll_category = 'Employee Deduction'
            """
        )

    if frappe.db.table_exists("Salary Structure Component HRO"):
        frappe.db.sql(
            """
            update `tabSalary Structure Component HRO`
            set rule_mode = 'Legacy Amount / Formula'
            where coalesce(rule_mode, '') = ''
            """
        )

    if frappe.db.table_exists("Salary Structure Assignment HRO"):
        frappe.db.sql(
            """
            update `tabSalary Structure Assignment HRO`
            set salary_basis = 'Monthly Gross',
                monthly_gross = base_salary,
                annual_ctc = base_salary * 12
            where coalesce(monthly_gross, 0) = 0 and coalesce(base_salary, 0) > 0
            """
        )
