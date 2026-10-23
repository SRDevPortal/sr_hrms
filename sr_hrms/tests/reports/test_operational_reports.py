import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_years, add_days, today

from sr_hrms.sr_hrms.report.employee_leave_balance_hro.employee_leave_balance_hro import (
    execute as leave_balance_report,
)
from sr_hrms.sr_hrms.report.payroll_readiness_hro.payroll_readiness_hro import (
    execute as payroll_readiness_report,
)
from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestOperationalReports(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company_a = create_company("Report A")
        self.company_b = create_company("Report B")
        self.employee_a = create_employee(self.company_a, create_company_masters(self.company_a))
        self.employee_b = create_employee(self.company_b, create_company_masters(self.company_b))
        self.hr_user = create_user("HR User HRO")
        assign_company(self.hr_user, self.company_a)
        frappe.clear_cache(user=self.hr_user.name)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_payroll_readiness_is_company_scoped(self):
        frappe.set_user(self.hr_user.name)

        _, data = payroll_readiness_report(
            {"as_on_date": today(), "show": "All Employees", "company": self.company_a.name}
        )

        employees = {row.employee for row in data}
        self.assertIn(self.employee_a.name, employees)
        self.assertNotIn(self.employee_b.name, employees)
        employee_row = next(row for row in data if row.employee == self.employee_a.name)
        self.assertEqual(employee_row.status, "Not Ready")
        self.assertIn("Salary Structure Assignment", employee_row.missing_setup)
        self.assertIn("Payroll Profile", employee_row.missing_setup)

    def test_leave_balance_is_company_scoped(self):
        allocation_a = self._create_leave_allocation(self.company_a, self.employee_a, "A")
        self._create_leave_allocation(self.company_b, self.employee_b, "B")
        frappe.set_user(self.hr_user.name)

        _, data = leave_balance_report({"as_on_date": today(), "company": self.company_a.name})

        self.assertEqual([row.employee for row in data], [self.employee_a.name])
        self.assertEqual(data[0].balance_leaves, allocation_a.balance_leaves)
        self.assertEqual(data[0].leave_type_name,
                         frappe.db.get_value('Leave Type', allocation_a.leave_type, 'leave_type_name'))

    def test_register_uses_end_date_ledger_including_cancelled_audit_entries(self):
        from sr_hrms.api.hr_overview import register
        from sr_hrms.services.leave import create_leave_ledger_entry
        from unittest.mock import patch
        allocation = self._create_leave_allocation(self.company_a, self.employee_a, 'Historical')
        debit = create_leave_ledger_entry(employee=self.employee_a.name, company=self.company_a.name,
            leave_type=allocation.leave_type, posting_date=add_days(today(), -10),
            transaction_type='Adjustment', leaves=-2, reference_doctype='Leave Allocation',
            reference_name=allocation.name, allocation=allocation.name)
        reversal = create_leave_ledger_entry(employee=self.employee_a.name, company=self.company_a.name,
            leave_type=allocation.leave_type, posting_date=today(),
            transaction_type='Adjustment', leaves=2, reference_doctype='Leave Allocation',
            reference_name=allocation.name, allocation=allocation.name)
        # Native cancellation flags both entries, but historical audit reports
        # must retain the original debit until the reversal's posting date.
        for name in (debit.name, reversal.name): frappe.db.set_value('Leave Ledger Entry',name,'docstatus',2)
        with patch('sr_hrms.api.hr_overview.allowed_company', return_value=self.company_a.name):
            past = register(add_days(today(),-20), add_days(today(),-5), self.employee_a.name)
            current = register(add_days(today(),-20), today(), self.employee_a.name)
        self.assertEqual(past['summary'][0]['balances'][0]['days'], 6)
        self.assertEqual(current['summary'][0]['balances'][0]['days'], 8)

    def _create_leave_allocation(self, company, employee, label):
        leave_type = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": f"Report Leave {label} {frappe.generate_hash(length=5)}",
                "company": company.name,
            }
        ).insert(ignore_permissions=True)
        leave_period = frappe.get_doc(
            {
                "doctype": "Leave Period",
                "period_name": f"Report Period {label} {frappe.generate_hash(length=5)}",
                "company": company.name,
                "from_date": add_years(today(), -1),
                "to_date": add_years(today(), 1),
            }
        ).insert(ignore_permissions=True)
        return frappe.get_doc(
            {
                "doctype": "Leave Allocation",
                "employee": employee.name,
                "leave_type": leave_type.name,
                "leave_period": leave_period.name,
                "from_date": leave_period.from_date,
                "to_date": leave_period.to_date,
                "allocated_leaves": 8,
            }
        ).insert(ignore_permissions=True)
