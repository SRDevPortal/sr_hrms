"""One-company synthetic payroll acceptance; run only with transactional audit runner."""
import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company_masters
from sr_hrms.tests.payroll import test_payroll as payroll_fixtures


class TestFifteenEmployees(FrappeTestCase):
    def test_fifteen_employees_one_company_monthly_payroll(self):
        fixture = payroll_fixtures.TestPayroll(methodName='runTest')
        fixture.setUp()
        cohorts = [fixture.masters] + [create_company_masters(fixture.company) for _ in range(2)]
        for cohort, department, employment in zip(cohorts, ('Engineering', 'Finance', 'Operations'),
                                                  ('Full Time', 'Part Time', 'Contract')):
            suffix = frappe.generate_hash(length=6)
            cohort.department.department_name = department + ' Audit ' + suffix
            cohort.department.save()
            cohort.employment_type.employee_type_name = employment + ' Audit ' + suffix
            cohort.employment_type.save()
        names = [('Aarav', 'Sharma'), ('Diya', 'Patel'), ('Ishaan', 'Singh'),
                 ('Ananya', 'Rao'), ('Kabir', 'Mehta'), ('Meera', 'Nair'),
                 ('Arjun', 'Gupta'), ('Riya', 'Das'), ('Vihaan', 'Shah'),
                 ('Kavya', 'Menon'), ('Rohan', 'Joshi'), ('Sara', 'Khan'),
                 ('Aditya', 'Iyer'), ('Nisha', 'Verma'), ('Dev', 'Kapoor')]
        expected = {}
        manager = None
        for index, (first, last) in enumerate(names):
            fixture.masters = cohorts[index % 3]
            deduction = (index % 3) * 500  # Explicit synthetic policy, not statutory TDS certification.
            employee = fixture._employee_with_payroll(first_name=first, last_name=last,
                reports_to=manager, tds_applicable=int(deduction > 0), tds_monthly_amount=deduction)
            # This cohort explicitly tests a synthetic fixed employee PF amount.
            # Do not inherit the unrelated Company Rule (12% of Basic + HRA).
            assignment = employee_gateway.get_doc('Salary Structure Assignment', {'employee': employee.name})
            assignment.update(dict(pf_override_method='Fixed Employee Contribution', pf_override_amount=1800))
            assignment.save()
            manager = manager or employee.name
            expected[employee.name] = 100000 - 1800 - deduction
        self.assertEqual(len(expected), 15)
        self.assertEqual(employee_gateway.count('Employee HRO', {'company': fixture.company.name}), 15)
        entry = fixture._payroll_entry()
        slips = entry.generate_salary_slips()
        self.assertEqual(len(slips), 15)
        for name in slips:
            slip = employee_gateway.get_doc('Salary Slip', name)
            self.assertEqual(slip.company, fixture.company.name)
            self.assertAlmostEqual(slip.gross_pay, 100000, places=2)
            self.assertAlmostEqual(slip.net_pay, expected.pop(slip.employee), places=2)
        self.assertFalse(expected)
