import json

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, get_first_day, today

from sr_hrms.services.payroll_rules import (
    calculate_effective_rule,
    evaluate_expression,
    validate_expression,
)
from sr_hrms.setup.india_payroll import create_india_payroll_template
from sr_hrms.tests.shared.factories import create_company, create_user, assign_company


class TestConfigurablePayroll(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Configurable Payroll")
        self.effective_from = get_first_day(today())

    def _component(self, label, abbreviation, component_type="Earning"):
        return employee_gateway.get_doc(
            {
                "doctype": "Salary Component",
                "company": self.company.name,
                "component_name": f"{label} {frappe.generate_hash(length=5)}",
                "component_type": component_type,
                "abbr": abbreviation,
            }
        ).insert(ignore_permissions=True)

    def _rule(self, component, formula, effective_from=None, effective_to=None, parameters=None):
        category = "Employee Deduction" if component.type == "Deduction" else "Earning"
        rule = employee_gateway.get_doc(
            {
                "doctype": "Payroll Rule",
                "rule_name": f"Rule {frappe.generate_hash(length=5)}",
                "company": self.company.name,
                "salary_component": component.name,
                "category": category,
                "effective_from": effective_from or self.effective_from,
                "effective_to": effective_to,
                "calculation_method": "Formula",
                "formula": formula,
                "proration_method": "Attendance",
                "change_reason": "Automated test rule",
            }
        )
        for name, value in (parameters or {}).items():
            rule.append("parameters", {"parameter_name": name, "value": value})
        return rule.insert(ignore_permissions=True)

    def _approve(self, rule):
        rule.activate()
        return rule.reload()

    def test_esi_activation_requires_eligibility_before_changing_history(self):
        component = self._component('ESI guard', 'ESIGUARD', 'Deduction')
        prior = self._rule(component, 'monthly_gross * .0075')
        prior.template_code = 'ESI_EMPLOYEE'
        prior.condition_expression = 'esi_eligibility_wages <= 21000'
        prior.save(); prior.activate()
        replacement = self._rule(component, 'monthly_gross * .0075',
                                 effective_from=add_days(self.effective_from, 1))
        replacement.template_code = 'ESI_EMPLOYEE'
        replacement.save()
        with self.assertRaisesRegex(frappe.ValidationError, 'eligibility condition'):
            replacement.activate()
        self.assertEqual(replacement.reload().status, 'Draft')
        self.assertFalse(prior.reload().effective_to)
        replacement.condition_expression = 'esi_eligibility_wages <= 21000'
        replacement.save(); replacement.activate()
        self.assertEqual(replacement.reload().status, 'Approved')
        self.assertEqual(str(prior.reload().effective_to), str(self.effective_from))

    def test_esi_inline_eligibility_remains_activatable(self):
        component = self._component('ESI inline', 'ESIINLINE', 'Deduction')
        rule = self._rule(component, 'monthly_gross * .0075 if esi_eligibility_wages <= 21000 else 0')
        rule.template_code = 'ESI_EMPLOYEE'
        rule.save(); rule.activate()
        self.assertEqual(rule.reload().status, 'Approved')

    def test_hr_creator_activates_without_second_approver(self):
        component = self._component('Direct allowance', 'DIRECT')
        hr = create_user('HR HRO')
        assign_company(hr, self.company)
        frappe.set_user(hr.name)
        rule = self._rule(component, '1000')
        rule.submit_for_approval()
        self.assertEqual(rule.reload().status, 'Approved')
        self.assertEqual(rule.approved_by, hr.name)
        with self.assertRaises(frappe.ValidationError): rule.activate()
        rule = frappe.get_doc('Payroll Rule', rule.name)
        rule.formula = '2000'
        with self.assertRaises(frappe.ValidationError): rule.save(ignore_permissions=True)
        duplicate = self._rule(component, '1500')
        with self.assertRaises(frappe.ValidationError): duplicate.activate()

    def test_legacy_pending_rule_activates_but_employee_cannot(self):
        component = self._component('Pending allowance', 'PENDING')
        hr = create_user('HR HRO')
        assign_company(hr, self.company)
        employee = create_user('Employee HRO')
        frappe.set_user(hr.name)
        rule = self._rule(component, '1000')
        frappe.db.set_value('Payroll Rule', rule.name, 'status', 'Pending Approval')
        rule.reload()
        frappe.set_user(employee.name)
        with self.assertRaises(frappe.PermissionError): rule.activate()
        frappe.set_user(hr.name)
        rule.approve()
        self.assertEqual(rule.reload().status, 'Approved')

    def test_safe_formula_supports_only_declared_variables_and_functions(self):
        self.assertEqual(
            evaluate_expression("if(basic > 15000, min(basic, 20000), round(basic * 0.1))", {"basic": 25000}),
            20000,
        )
        with self.assertRaises(frappe.ValidationError):
            validate_expression("unknown_value * 2", {"basic"})
        with self.assertRaises(frappe.ValidationError):
            validate_expression("__import__(1)", {"basic"})

    def test_india_factory_creates_editable_drafts_without_activating_rates(self):
        result = create_india_payroll_template(self.company.name, self.effective_from)
        self.assertEqual(len(result["components"]), 22)
        self.assertGreaterEqual(len(result["rules"]), 22)
        statuses = employee_gateway.get_all("Payroll Rule", filters={"name": ["in", result["rules"]]}, pluck="status")
        self.assertEqual(set(statuses), {"Draft"})
        pf_rule = employee_gateway.get_doc(
            "Payroll Rule",
            employee_gateway.get_value(
                "Payroll Rule", {"company": self.company.name, "template_code": "EPF_EMPLOYEE"}
            ),
        )
        self.assertEqual(
            {row.parameter_name: row.value for row in pf_rule.parameters}["pf_employee_rate"], 12
        )
        self.assertIn("epfindia.gov.in", pf_rule.statutory_reference)
        for rule_name in result["rules"]:
            rule = employee_gateway.get_doc("Payroll Rule", rule_name)
            rule.activate()
        self.assertEqual(
            set(employee_gateway.get_all("Payroll Rule", filters={"name": ["in", result["rules"]]}, pluck="status")),
            {"Approved"},
        )

    def test_arbitrary_rule_rate_and_effective_date_split_need_no_code_change(self):
        component = self._component("Custom Skill Pay", "SKILL")
        first = self._rule(
            component,
            "monthly_gross * custom_rate / 100",
            self.effective_from,
            add_days(self.effective_from, 14),
            {"custom_rate": 7.5},
        )
        self._approve(first)
        second = self._rule(
            component,
            "monthly_gross * custom_rate / 100",
            add_days(self.effective_from, 15),
            add_days(self.effective_from, 29),
            {"custom_rate": 11},
        )
        self._approve(second)
        assignment = frappe._dict(rule_overrides=[])
        context = frappe._dict(
            monthly_gross=100000,
            salary_proration_factor=1,
            calendar_proration_factor=1,
            payroll_month_days=30,
        )
        _rule, result = calculate_effective_rule(
            self.company.name,
            component.name,
            context,
            assignment,
            "TEST-EMPLOYEE",
            self.effective_from,
            add_days(self.effective_from, 29),
        )
        self.assertEqual(result.amount, 9250)
        self.assertEqual(len(json.loads(result.snapshot)["effective_segments"]), 2)

    def test_employee_can_override_pf_as_percentage_of_gross(self):
        component = self._component("Employee HRO PF", "EPF", "Deduction")
        rule = self._rule(
            component,
            "min(basic, pf_wage_limit) * pf_employee_rate / 100",
            parameters={"pf_wage_limit": 15000, "pf_employee_rate": 12},
        )
        rule.template_code = "EPF_EMPLOYEE"
        rule.category = "Employee Deduction"
        rule.save(ignore_permissions=True)
        self._approve(rule)
        assignment = frappe._dict(
            name="TEST-SALARY-ASSIGNMENT",
            rule_overrides=[],
            pf_override_method="Percentage of Gross",
            pf_override_rate=12,
            pf_override_wage_limit=0,
        )
        context = frappe._dict(
            basic=15000,
            monthly_gross=30000,
            salary_proration_factor=1,
            calendar_proration_factor=1,
            payroll_month_days=30,
        )

        _rule, result = calculate_effective_rule(
            self.company.name,
            component.name,
            context,
            assignment,
            "TEST-EMPLOYEE",
            self.effective_from,
            self.effective_from,
        )

        self.assertEqual(result.amount, 3600)
        self.assertEqual(json.loads(result.snapshot)["employee_override"]["pf_wages"], 30000)

        assignment.pf_override_method = 'Fixed Employee Contribution'
        assignment.pf_override_amount = 1800
        assignment.pf_override_rate = 0
        context.salary_proration_factor = .5
        _, fixed = calculate_effective_rule(self.company.name, component.name, context,
            assignment, 'TEST-EMPLOYEE', self.effective_from, self.effective_from)
        self.assertEqual(fixed.monthly_amount, 1800)
        self.assertEqual(fixed.amount, 900)
        self.assertEqual(json.loads(fixed.snapshot)['employee_override']['fixed_amount'], 1800)

    def test_circular_component_dependencies_are_rejected_on_approval(self):
        component_a = self._component("Cycle A", "CYCLEA")
        component_b = self._component("Cycle B", "CYCLEB")
        self._approve(self._rule(component_a, "cycleb + 1"))
        rule_b = self._rule(component_b, "cyclea + 1")
        with self.assertRaises(frappe.ValidationError):
            rule_b.activate()
