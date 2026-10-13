from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from openpyxl import load_workbook

from sr_hrms.services import salary_export as export


class TestSalaryExport(TestCase):
    def setUp(self):
        rounding = patch.object(frappe, "get_system_settings", return_value="Banker's Rounding")
        rounding.start()
        self.addCleanup(rounding.stop)
        flags = patch.object(frappe.local, "flags", frappe._dict(in_test=True), create=True)
        flags.start()
        self.addCleanup(flags.stop)

    def make_slip(self):
        def line(kind, monthly, amount, affects_gross=1):
            return frappe._dict(kind=kind, monthly_amount=monthly, amount=amount, affects_gross=affects_gross)
        return frappe._dict(
            employee="EMP-1", employee_name="Example Employee HRO", salary_basis="Monthly Gross",
            payroll_month_days=30, unpaid_days=3, payable_days=27, monthly_gross=50000,
            gross_pay=47000, total_deduction=2800, pf_employee_contribution=1800, pf_employer_contribution=1800,
            tds_amount=1000, net_pay=44200,
            earnings=[line("basic", 25000, 22500), line("hra", 12500, 11250),
                      line("other", 12500, 11250), line("arrears", 2000, 2000),
                      line("employer_pf", 1800, 1800, 0)], deductions=[],
        )

    def make_employee(self):
        return frappe._dict(employee_code="001", full_name="Example Employee HRO", designation="Developer",
            current_company_joining_date="2025-01-02", bank_account_number="001234567890123456",
            ifsc="TEST0001234", bank_name="Example Bank", uan="001234567890")

    def test_partial_month_arrears_and_employer_pf_reconcile(self):
        slip = self.make_slip()
        with patch.object(export, "component_kind", side_effect=lambda row: row.kind):
            row = export.salary_row(1, slip, self.make_employee())
        self.assertEqual(len(row), len(export.HEADERS))
        values = dict(zip(export.HEADERS, row))
        self.assertEqual(values['Monthly Basic'], 25000)
        self.assertEqual(values['Monthly HRA'], 12500)
        self.assertEqual(values['Earned Basic'], 22500)
        self.assertEqual(values['Earned HRA'], 11250)
        self.assertEqual(values['Arrears'], 2000)
        self.assertEqual(values['Employer PF (Informational)'], 1800)
        self.assertEqual(values['Net Payable'], slip.net_pay)
        self.assertEqual(values['Gross Earnings'] + values['Reimbursements / Other Net Additions']
                         - values['Total Deductions'], values['Net Payable'])

    def test_net_pay_keeps_additional_deductions_and_reimbursements(self):
        slip = self.make_slip()
        slip.net_pay = 44350  # Additional reimbursement 350 less professional tax 200.
        slip.total_deduction = 3000
        slip.salary_basis = "Effective-dated Mixed"
        with patch.object(export, "component_kind", side_effect=lambda row: row.kind):
            row = export.salary_row(1, slip, self.make_employee())
        values = dict(zip(export.HEADERS, row))
        self.assertEqual(values['Net Payable'], 44350)
        self.assertEqual(values['Other Deductions'], 200)
        self.assertEqual(values['Reimbursements / Other Net Additions'], 350)
        self.assertEqual(row[17:20], [None, None, None])

    def test_xlsx_layout_types_and_literal_text(self):
        employee = self.make_employee()
        employee.bank_name = '=HYPERLINK("https://example.invalid")'
        with patch.object(export, "component_kind", side_effect=lambda row: row.kind):
            row = export.salary_row(1, self.make_slip(), employee)
        book = load_workbook(BytesIO(export.build_salary_workbook([row])))
        self.assertEqual(book.sheetnames, ['Salary Register', 'Salary & Attendance HRO', 'Bank Details', 'Component Details'])
        sheet = book.active
        self.assertEqual(sheet.max_column, 16)
        self.assertEqual(sheet['C5'].value, 44200)
        self.assertEqual(sheet['C6'].value, 44200)
        bank = book['Bank Details']
        self.assertEqual(bank['F5'].value, '001234567890123456')
        self.assertEqual(bank['H5'].value, '001234567890')
        self.assertEqual(bank['E5'].data_type, 's')
        self.assertEqual(bank['D5'].value.date(), date(2025, 1, 2))
        for sheet in book:
            self.assertEqual(sheet.freeze_panes, 'C5')
            for merged in sheet.merged_cells.ranges:
                self.assertFalse(merged.min_col < 3 <= merged.max_col,
                                 f'{merged} crosses the frozen column boundary')

    def test_statutory_explanations_use_saved_figures(self):
        slip = self.make_slip()
        slip.pf_wages = 14000
        line = frappe._dict(salary_component='PF', amount=1680, formula='basic * 0.12')
        with patch.object(frappe, 'get_cached_doc', return_value=frappe._dict(is_pf=1)):
            explanation = export.component_explanation(slip, line)
        self.assertIn('14,000.00 x 12% = 1,680.00', explanation)
        self.assertIn('wage cap and attendance proration', explanation)
        line.amount = 1500
        line.formula = '0'
        with patch.object(frappe, 'get_cached_doc', return_value=frappe._dict(is_tds=1)):
            explanation = export.component_explanation(slip, line)
        self.assertIn('Fixed monthly TDS', explanation)
        self.assertIn('1,500.00', explanation)

    def test_extra_pay_is_not_folded_into_monthly_allowances(self):
        slip = self.make_slip()
        slip.earnings.extend([
            frappe._dict(kind='holiday_extra', monthly_amount=1500, amount=1500, affects_gross=1),
            frappe._dict(kind='leave_encashment', monthly_amount=1000, amount=1000, affects_gross=1),
            frappe._dict(kind='extra', monthly_amount=2500, amount=2500, affects_gross=1),
        ])
        slip.gross_pay += 5000
        slip.net_pay += 5000
        with patch.object(export, 'component_kind', side_effect=lambda row: row.kind):
            values = dict(zip(export.HEADERS, export.salary_row(1, slip, self.make_employee())))
        self.assertEqual(values['Monthly Other Allowances'], 12500)
        self.assertEqual(values['Holiday HRO / Weekly-off Extra Pay'], 1500)
        self.assertEqual(values['Leave Encashment'], 1000)
        self.assertEqual(values['Other Earnings'], 2500)

    def test_component_classification_uses_benefit_links_and_hra_names(self):
        self.assertEqual(export.component_kind(frappe._dict(holiday_work_request='REQ-1')), 'holiday_extra')
        self.assertEqual(export.component_kind(frappe._dict(leave_settlement='LEAVE-1')), 'leave_encashment')
        with patch.object(frappe, 'get_cached_doc', return_value=frappe._dict(
                abbr='CUSTOM', component_name='Demo - House Rent Allowance')):
            self.assertEqual(export.component_kind(frappe._dict(salary_component='HRA-1')), 'hra')

    def test_authorization_and_status_gates(self):
        entry = SimpleNamespace(company="Company HRO A", payroll_type="Regular", status="Draft",
                                check_permission=lambda action: None)
        def reject(message, *args):
            raise ValueError(message)
        with patch.object(export.frappe, "get_doc", return_value=entry), \
                patch.object(export.frappe, "session", SimpleNamespace(user="hr@example.invalid")), \
                patch.object(export.frappe, "_", side_effect=lambda text: text), \
                patch.object(export, "_", side_effect=lambda text: text), \
                patch.object(export.frappe, "throw", side_effect=reject), \
                patch.object(export, "require_company_payroll_manager") as manager, \
                patch.object(export, "effective_roles", return_value={"HR Manager HRO"}) as roles:
            for status in ("Draft", "Calculated", "Cancelled", "Reversed"):
                entry.status = status
                with self.assertRaisesRegex(ValueError, "Generate salary slips"):
                    export.download_salary_excel("PAY-1")
            manager.assert_called_with("Company HRO A")
            entry.status = "Generated"
            roles.return_value = {"Accounts Manager HRO"}
            with self.assertRaisesRegex(ValueError, "Only HR HRO and Admin HRO"):
                export.download_salary_excel("PAY-1")
            manager.side_effect = PermissionError("Other company")
            with self.assertRaises(PermissionError):
                export.download_salary_excel("PAY-1")
