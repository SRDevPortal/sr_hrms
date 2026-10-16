import frappe


def execute():
    """Backfill new payroll fields without changing historical Salary Slips."""
    if frappe.db.exists("DocType", "Salary Component HRO"):
        _columns("Salary Component HRO", {"payroll_category":("Data",None),
            "affects_gross":("Int",1), "affects_net_pay":("Int",1), "affects_ctc":("Int",1)})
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

    if frappe.db.exists("DocType", "Salary Structure Component HRO"):
        _columns("Salary Structure Component HRO", {"rule_mode":("Data",None)})
        frappe.db.sql(
            """
            update `tabSalary Structure Component HRO`
            set rule_mode = 'Legacy Amount / Formula'
            where coalesce(rule_mode, '') = ''
            """
        )

    if frappe.db.exists("DocType", "Salary Structure Assignment HRO"):
        _columns("Salary Structure Assignment HRO", {"salary_basis":("Data",None),
            "monthly_gross":("Currency",0), "annual_ctc":("Currency",0)})
        frappe.db.sql(
            """
            update `tabSalary Structure Assignment HRO`
            set salary_basis = 'Monthly Gross',
                monthly_gross = base_salary,
                annual_ctc = base_salary * 12
            where coalesce(monthly_gross, 0) = 0 and coalesce(base_salary, 0) > 0
            """
        )


def _columns(doctype, fields):
    # Retired source JSON files cannot be reloaded during pre_model_sync.
    for field, (kind, default) in fields.items():
        if not frappe.db.has_column(doctype,field):
            frappe.db.add_column(doctype,field,kind,default=default)
