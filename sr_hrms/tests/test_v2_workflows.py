"""Run only on an isolated Frappe test site. The integrations use native HR records."""

import unittest
from copy import deepcopy
from datetime import date
from unittest.mock import patch

import frappe
from frappe.utils import add_days, today

from sr_hrms.api import range_attendance as ra
from sr_hrms.services import appointment_offer as offers
from sr_hrms.services import appointments as a
from sr_hrms.tests.attendance import test_manual_attendance as manual


class InputTests(unittest.TestCase):
    def test_monthly_and_annual(self):
        self.assertEqual(offers.annual_amount("22,450", "Monthly"), offers.annual_amount("269400", "Annual"))

    def test_precision_and_non_finite(self):
        for amount in ("-1", 0, None, "NaN", "Infinity", 1.001, 10000000000):
            with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
                offers.annual_amount(amount, "Monthly")
        with self.assertRaises(frappe.ValidationError):
            offers.annual_amount(100, "Annual")

    def test_absent_ignores_punch_fields(self):
        change = ra._change(
            dict(status="Absent", manual_in="10:00", manual_out="12:00"), date.today(), "E", "verified"
        )
        self.assertEqual(set(change), {"employee", "reason", "status"})

    def test_overnight_time(self):
        row = dict(status="Present", manual_in="22:00", manual_out="06:00", overnight=1)
        result = ra._change(row, date(2026, 12, 31), "E", "verified")
        self.assertEqual(result["manual_out"], "2027-01-01 06:00:00")
        for invalid in [dict(manual_in="22"), dict(break_minutes=-1), dict(manual_out="24:00")]:
            with self.assertRaises(frappe.ValidationError):
                ra._change(dict(row, **invalid), date.today(), "E", "verified")

    def test_cap_checked_on_each_share(self):
        for label in ("Employee PF", "Employer PF"):
            offers.validate_pf_share(dict(label=label, pf_cap=3000, amount=3000), "INR")
            for cap, amount in [(None, 100), (6000, 3000), (3000, 3000.01)]:
                with (
                    self.subTest(label=label, cap=cap, amount=amount),
                    self.assertRaises(frappe.ValidationError),
                ):
                    offers.validate_pf_share(dict(label=label, pf_cap=cap, amount=amount), "INR")

    def test_site_cannot_raise_the_share_ceiling(self):
        with patch.dict(frappe.conf, {"hro_offer_pf_limit_per_share": 6000}):
            with self.assertRaises(frappe.ValidationError):
                offers.validate_pf_share(dict(label="Employee PF", pf_cap=6000, amount=4000), "INR")

    def test_unauthorized_calls(self):
        previous = frappe.session.user
        self.addCleanup(frappe.set_user, previous)
        frappe.set_user("Guest")
        for fn, args in [
            (a.offer_options, ()),
            (a.calculate_offer, ("E", today(), {})),
            (ra.roster, (today(),)),
            (ra.monthly_register, (today()[:7],)),
        ]:
            with self.assertRaises(frappe.PermissionError):
                fn(*args)


def create_structure(test):
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.tests.payroll.test_payroll import TestPayroll

    f = TestPayroll()
    f.company = frappe._dict(name=test.employee.company)
    earnings = []
    deductions = []
    for label, abbr, pct in [("Basic", "BAS", 0.5), ("HRA", "HRA", 0.25), ("Other", "ETO", 0.25)]:
        c = f._component(label, "Earning", is_basic=int(label == "Basic"), abbr=abbr)
        earnings.append(
            dict(
                salary_component=c.name,
                component_type="Earning",
                formula="monthly_gross - basic - hra" if label == "Other" else f"base_salary * {pct}",
            )
        )
    for pf in (True, False):
        for employer in (False, True):
            code = ("EPF" if pf else "ESI") + ("_EMPLOYER" if employer else "_EMPLOYEE")
            kind = "Earning" if employer else "Deduction"
            c = f._component(code, kind, abbr=code[:3] + code[-1])
            data = dict(
                doctype="Payroll Rule",
                company=f.company.name,
                rule_name=code,
                salary_component=c.name,
                template_code=code,
                category="Employer Contribution" if employer else "Employee Deduction",
                effective_from="2025-01-01",
                calculation_method="Percentage",
                calculation_base="basic + eto" if pf else "gross",
                percentage=12 if pf else (3.25 if employer else 0.75),
                proration_method="Attendance" if pf else "None",
                result_period="Monthly",
                affects_gross=0,
                affects_net_pay=int(not employer),
                affects_ctc=int(employer),
                affects_taxable_income=0,
                change_reason="Isolated offer test",
            )
            if pf:
                data.update(
                    pf_configurable_policy=1,
                    pf_wage_base="basic + eto",
                    pf_cap_mode="Maximum monthly contribution",
                    maximum_amount=3000,
                )
            else:
                data.update(condition_expression="esi_eligibility_wages <= 21000 and annual_ctc < 336000")
            rule = g.get_doc(data).insert()
            rule.activate()
            (earnings if employer else deductions).append(
                dict(salary_component=c.name, component_type=kind, rule_mode="Approved Payroll Rule")
            )
    structure = g.get_doc(
        dict(
            doctype="Salary Structure",
            company=f.company.name,
            structure_name="Offer " + frappe.generate_hash(length=6),
            payroll_frequency="Monthly",
            currency="INR",
            earnings=earnings,
            deductions=deductions,
        )
    ).insert(ignore_permissions=True)
    opt = dict(amount=22450, basis="Monthly", pf="Company rule", esi="Yes", structure=structure.name)

    return opt


class V2Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous = frappe.conf.get("hro_company")
        cls.addClassCleanup(setattr, frappe.conf, "hro_company", cls.previous)
        frappe.conf.hro_company = None
        cls.fixture = manual.TestManualAttendance()
        cls.addClassCleanup(frappe.db.rollback)
        cls.fixture.setUp()
        cls.addClassCleanup(cls.fixture.tearDown)
        frappe.conf.hro_company = cls.fixture.company.name
        cls.employee = cls.fixture.employee.name
        cls.day = cls.fixture.day
        cls.options = create_structure(cls.fixture)

    def setUp(self):
        frappe.db.savepoint("v2_case")
        self.addCleanup(frappe.db.rollback, save_point="v2_case")
        self.values = dict(
            from_date=add_days(self.day, -2),
            to_date=self.day,
            employees=[self.employee],
            status="Present",
            manual_in="09:00",
            manual_out="18:00",
            reason="verified",
        )

    def test_preview_recheck_and_duplicate_submit(self):
        review = ra.preview(self.values)
        concurrent = ra.preview(dict(self.values, from_date=self.day, status="Absent"))
        self.assertTrue(all(row["state"] == "Ready" for row in review["rows"]))
        self.assertEqual(ra.apply(concurrent["ticket"])["saved"], 1)
        result = ra.apply(review["ticket"])
        self.assertEqual((result["saved"], len(result["skipped"])), (2, 1))
        with self.assertRaises(frappe.ValidationError):
            ra.apply(review["ticket"])
        self.assertEqual([r["state"] for r in ra.preview(self.values)["rows"]], ["Skipped"] * 3)

    def test_invalid_range_and_company(self):
        for invalid in [
            dict(from_date=add_days(self.day, -31)),
            dict(reason=" "),
            dict(from_date=today()),
            dict(to_date=add_days(today(), 1)),
            dict(employees=[self.employee] * 2),
        ]:
            with self.assertRaises(frappe.ValidationError):
                ra.preview(dict(self.values, **invalid))
        with self.assertRaises(frappe.PermissionError):
            ra.preview(dict(self.values, employees=["unknown employee"]))

    def test_skip_and_block(self):
        key = self.employee + "|" + str(self.day)
        rows = ra.preview(dict(self.values, overrides={key: dict(exclude=1)}, manual_out="08:00"))["rows"]
        self.assertEqual([r["state"] for r in rows], ["Blocked", "Blocked", "Skipped"])
        with patch.object(ra.manual, "_is_holiday", return_value=True):
            self.assertEqual(ra.preview(self.values)["rows"][0]["state"], "Skipped")
        with patch.object(ra, "financial_lock", side_effect=frappe.ValidationError("Locked payroll")):
            self.assertEqual(ra.preview(self.values)["rows"][0]["state"], "Blocked")

    def test_overnight_overlap_and_breaks(self):
        key = self.employee + "|" + str(self.values["from_date"])
        rows = ra.preview(
            dict(
                self.values,
                overrides={key: dict(manual_in="20:00", manual_out="10:00", overnight=1)},
                break_minutes=30,
            )
        )["rows"]
        self.assertEqual(rows[1]["state"], "Blocked")
        self.assertEqual(float(rows[2]["proposed"]["working_hours"]), 8.5)

    def quote(self, **changes):
        return a.calculate_offer(self.employee, self.day, dict(self.options, **changes))

    def test_exact_salary_import(self):
        from sr_hrms.services import employee_gateway as gateway
        from sr_hrms.services.company_workflows import SETTINGS
        from sr_hrms.services.appointment_salary import markup

        config = frappe.get_doc(dict(doctype=SETTINGS, company=frappe.conf.hro_company,
                                     enabled=1, assignment_import=1)).insert()
        with self.assertRaises(frappe.ValidationError):
            self.quote(source="assignment")
        for mode, net, cost in [("Both shares from salary", "25420.00", "31000.00"),
                                ("Employer share paid extra", "28210.00", "33790.00")]:
            frappe.db.savepoint("assignment_mode")
            assignment = gateway.get_doc(dict(doctype="Salary Structure Assignment", employee=self.employee,
                salary_structure=self.options["structure"], from_date=self.day, salary_basis="Monthly Gross",
                monthly_gross=31000, manage_payroll_profile=1, pf_override_method="Company Rule",
                pf_cost_mode=mode, pf_share_method="Approved company rules", payroll_esi_applicable=0,
                payroll_tds_applicable=0, payroll_professional_tax_applicable=0)).insert()
            self.assertTrue(a.offer_assignment(self.employee, self.day).allow_import)
            quote = self.quote(source="assignment", amount=1)
            salary = quote["salary"]
            self.assertEqual(salary["totals"]["net"]["monthly"], net)
            self.assertEqual(salary["totals"]["ctc"]["monthly"], cost)
            self.assertIn("salary-table", markup(salary, "Example"))
            offers.checked(self.employee, self.day, quote["record"], salary)
            frappe.db.set_value("Salary Structure Assignment", assignment.name, "monthly_gross", 32000)
            with self.assertRaises(frappe.ValidationError):
                offers.checked(self.employee, self.day, quote["record"], salary)
            frappe.db.rollback(save_point="assignment_mode")
        config.enabled = 0
        config.save()
        from sr_hrms.services.company_workflows import settings_for
        self.assertIsNone(settings_for(config.company))

    def test_ctc_split_and_cap(self):
        salary = self.quote(amount=27000, ctc_split=1)["salary"]
        self.assertEqual(salary, self.quote(amount=324000, basis="Annual", ctc_split=1)["salary"])
        self.assertEqual(
            [row["monthly"] for row in salary["rows"]],
            ["13500.00", "6750.00", "6750.00", "2430.00", "0.00", "2430.00", "0.00"],
        )
        for key, expected in dict(gross="24570.00", net="22140.00", ctc="27000.00",
                                  employer="2430.00", deductions="2430.00").items():
            self.assertEqual(salary["totals"][key]["monthly"], expected)
        for amount, net in [(21000, "16380.00"), (28000, "22960.00"), (60000, "54000.00")]:
            totals = self.quote(amount=amount, ctc_split=1)["salary"]["totals"]
            self.assertEqual(totals["net"]["monthly"], net)
        self.assertNotEqual(salary, self.quote(amount=27000)["salary"])

    def test_fixed_ctc_and_cap(self):
        self.assertIsNone(a.offer_assignment(self.employee, self.day))
        salary = self.quote()["salary"]
        self.assertEqual(salary, self.quote(amount=269400, basis="Annual")["salary"])
        self.assertEqual(
            [r["monthly"] for r in salary["rows"]],
            ["10000.00", "5000.00", "5000.00", "1800.00", "650.00", "1800.00", "150.00"],
        )
        self.assertEqual(salary["totals"]["net"]["monthly"], "18050.00")
        self.assertEqual(self.quote(amount=60000)["salary"]["totals"]["employer"]["monthly"], "3000.00")
        self.assertEqual(
            self.quote(amount=20000, pf="Not applicable", esi="No")["salary"]["totals"]["net"]["monthly"],
            "20000.00",
        )
        self.assertIsNone(a.offer_assignment(self.employee, self.day))

    def test_pf_below_at_and_above_limit(self):
        from decimal import Decimal

        for ctc, wages, share in [
            ("36331.88", "24999.00", "2999.88"),
            ("36333.33", "25000.00", "3000.00"),
            ("36336", "25002.00", "3000.00"),
            ("60000", "42750.00", "3000.00"),
        ]:
            with self.subTest(ctc=ctc):
                salary = self.quote(amount=ctc, esi="No")["salary"]
                rows = salary["rows"]
                self.assertEqual(Decimal(rows[0]["monthly"]) + Decimal(rows[2]["monthly"]), Decimal(wages))
                self.assertEqual((rows[3]["monthly"], rows[5]["monthly"]), (share, share))
                self.assertEqual(
                    Decimal(salary["totals"]["net"]["monthly"]), Decimal(ctc) - 2 * Decimal(share)
                )

    def test_ctc_thresholds_high_wages(self):
        for amount in (27999, 28000, 28001):
            with self.subTest(amount=amount):
                salary = self.quote(amount=amount)["salary"]
                self.assertEqual(salary["totals"]["ctc"]["monthly"], str(amount) + ".00")
                self.assertEqual(salary["rows"][-1]["monthly"], "0.00")

    def test_invalid_and_tampered_quotes(self):
        for invalid in [dict(structure="unknown"), dict(pf=""), dict(esi="")]:
            with self.assertRaises(frappe.ValidationError):
                self.quote(**invalid)
        out = self.quote()
        changed = deepcopy(out["salary"])
        changed["rows"][0]["monthly"] = "10001"
        with self.assertRaises(frappe.ValidationError):
            offers.checked(self.employee, self.day, out["record"], changed)
        with self.assertRaises(frappe.ValidationError):
            offers.checked(self.employee, add_days(self.day, 1), out["record"], out["salary"])
        with patch.object(
            offers, "assignment", return_value=frappe._dict(pf_cost_mode="Both shares from salary")
        ):
            with self.assertRaises(frappe.ValidationError):
                self.quote()

    def test_manual_override_reason(self):
        details = dict(history=[])
        with self.assertRaises(frappe.ValidationError):
            offers.attach(None, details, {}, dict(offer={"quote": "old"}))
        offers.attach(None, details, dict(override_reason="Negotiated"), dict(offer={"quote": "old"}))
        self.assertEqual(details["history"][0]["actor"], frappe.session.user)

    def test_monthly_selected_dates_and_existing_status(self):
        first, last = str(self.values["from_date"]), str(self.day)
        values = dict(
            self.values, selected_dates=[last, first],
            overrides={f"{self.employee}|{last}": dict(status="Absent")},
        )
        result = ra.preview(values)
        self.assertEqual([row["date"] for row in result["rows"]], [first, last])
        self.assertEqual(ra.apply(result["ticket"])["saved"], 2)
        for day, status in [(first, "Present"), (last, "Absent")]:
            register = ra.monthly_register(day[:7])
            person = next(p for p in register["employees"] if p["name"] == self.employee)
            self.assertEqual(person["records"][day]["status"], status)
            self.assertNotIn(str(add_days(self.day, -1)), person["records"])
        repeat = ra.preview(dict(values, selected_dates=[first]))
        self.assertEqual([r["state"] for r in repeat["rows"]], ["Skipped"])
        single = ra.preview(dict(values, selected_dates=[str(add_days(self.day, -1))]))
        self.assertEqual(ra.apply(single["ticket"])["saved"], 1)

    def test_monthly_invalid_selection(self):
        for dates in [[], None, "all", [str(self.day), str(self.day)], [str(add_days(self.day, -3))], [{}]]:
            with self.assertRaises(frappe.ValidationError):
                ra.preview(dict(self.values, selected_dates=dates))
        for month in ["2025-13", "2025-02-02", None, "2099-01"]:
            with self.assertRaises(frappe.ValidationError):
                ra.monthly_register(month)
        leap = ra.monthly_register("2024-02")
        self.assertEqual(leap["last"], "2024-02-29")

    def test_five_days_and_history(self):
        from sr_hrms.services import attendance_audit

        start = add_days(self.day, -4)
        review = ra.preview(dict(self.values, from_date=start))
        self.assertEqual(ra.apply(review["ticket"])["saved"], 5)
        rows = attendance_audit.history(start, self.day, batch=review["batch"])["rows"]
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r.actor == "Administrator" and "verified" in r.reason for r in rows))

    def test_mixed_week(self):
        from collections import Counter

        from frappe.utils import getdate

        from sr_hrms.tests.shared.factories import create_company_masters, create_employee

        company = self.fixture.company
        second = create_employee(
            company, create_company_masters(company), login_email=f"v2-{frappe.generate_hash(length=10)}@example.com"
        )
        frappe.get_doc(
            dict(
                doctype="Work Schedule Assignment",
                employee=second.name,
                work_schedule=self.fixture.schedule.name,
                from_date=second.current_company_joining_date,
                status="Active",
            )
        ).insert()
        one = ra.preview(dict(self.values, from_date=self.day))
        self.assertEqual(ra.apply(one["ticket"])["saved"], 1)
        holiday = getdate(add_days(self.day, -1))
        leave = getdate(add_days(self.day, -2))
        values = dict(self.values, from_date=add_days(self.day, -6), employees=[self.employee, second.name])
        with (
            patch.object(ra.manual, "_is_holiday", side_effect=lambda calendar, d: getdate(d) == holiday),
            patch.object(
                ra.manual,
                "_approved_leave",
                side_effect=lambda emp, d: emp == second.name and getdate(d) == leave,
            ),
        ):
            review = ra.preview(values)
            self.assertEqual(
                Counter(r["state"] for r in review["rows"]), dict(Ready=10, Skipped=3, Blocked=1)
            )
            self.assertEqual(ra.apply(review["ticket"])["saved"], 10)

    def test_overnight_and_absence(self):
        review = ra.preview(
            dict(self.values, from_date=self.day, manual_in="20:00", manual_out="05:00", overnight=1)
        )
        self.assertEqual(float(review["rows"][0]["proposed"]["working_hours"]), 9)
        self.assertEqual(ra.apply(review["ticket"])["saved"], 1)
        absent = ra.preview(dict(self.values, status="Absent"))
        self.assertFalse(absent["rows"][0]["proposed"]["manual_in"])

    def test_esic_independent_boundaries(self):
        for wages in (20999, 21000, 21001):
            with patch("sr_hrms.services.payroll_statutory.preview_esi_wages", return_value=wages):
                for ctc in (27999, 28000, 28001):
                    with self.subTest(wages=wages, ctc=ctc):
                        amount = self.quote(amount=ctc)["salary"]["rows"][-1]["monthly"]
                        self.assertEqual(float(amount) > 0, wages <= 21000 and ctc < 28000)

    def test_custom_fields_and_signature_snapshot(self):
        from bs4 import BeautifulSoup
        from sr_hrms.tests.test_appointment_signatory_unit import SignatoryTests

        fields = [
            dict(key="cf_title", label="Job", type="Text", source="designation"),
            dict(key="cf_time", label="Grace minutes", type="Number", required=1),
            dict(key="cf_start", label="Start", type="Date", source="joining_date"),
            dict(key="cf_day", label="Day off", type="Dropdown", choices=["Fixed", "Rotating"]),
            dict(key="cf_meal", label="Meal", type="Currency", default="125"),
            dict(key="cf_bus", label="Transport", type="Yes/No", default="No"),
            dict(key="cf_skip", label="Hidden", type="Text", hidden=True, default="PRIVATE FIELD"),
        ]
        config = dict(
            title="Custom terms", company_address="Demo", signatory="Administrator", signatory_title="HR",
            expiry_days=7, approved_wording=1, body="Dear {{employee_name}}, grace {{cf_time}}. {{cf_day}}",
            policies="Transport policy\nShuttle {{cf_bus}}", letter_fields=fields,
            signature_section="Last section", signature_position="Right", signatory_image=SignatoryTests().image(),
        )
        template = a.save_template(config)
        name = template["name"]
        draft = a.save_draft(self.employee, name, {})
        self.assertEqual(draft["missing"], ["cf_time"])
        self.assertNotIn("cf_skip", draft["values"])
        with self.assertRaises(frappe.ValidationError):
            a.act(draft["name"], draft["revision"], "submit")
        values = dict(cf_time="0", cf_skip="PRIVATE FIELD", cf_title="<b>Demo</b>")
        saved = a.save_draft(self.employee, name, values, draft["name"], draft["revision"])
        self.assertEqual(saved["missing"], [])
        self.assertEqual(saved["values"]["cf_start"], a.employee_defaults(self.employee)["joining_date"])
        self.assertEqual(a.get(saved["name"])["values"]["cf_meal"], "125.00")
        markup = a.preview_draft(self.employee, name, values)["html"]
        soup = BeautifulSoup(markup, "html.parser")
        self.assertIn("Shuttle No", soup.get_text())
        self.assertIn("INR 125.00", soup.get_text())
        self.assertNotIn("PRIVATE FIELD", markup)
        self.assertNotIn("<b>Demo</b>", markup)
        self.assertTrue(soup.select_one(".policies .signatures td:last-child img"))
        self.assertEqual(len(soup.select(".signatures")), 1)
        changed = a.save_template(dict(config, signature_position="Center", signature_section="Letter"),
                                  name, template["revision"])
        with self.assertRaises(frappe.ValidationError):
            a.act(saved["name"], saved["revision"], "submit")
        self.assertEqual(a.get(saved["name"])["template_snapshot"]["signature_position"], "Right")
        self.assertEqual(changed["signature_position"], "Center")
        centered = BeautifulSoup(a.preview_draft(self.employee, name, values)["html"], "html.parser")
        self.assertEqual(len(centered.select(".signatures tr")), 2)
        self.assertIn("text-align:center", centered.select_one(".company-signatory")["style"])
        for invalid in [dict(cf_day="Other"), dict(cf_meal="12.999"), dict(cf_time="NaN"),
                        dict(cf_start="2026-02-30"), dict(cf_bus="Maybe")]:
            with self.assertRaises(frappe.ValidationError):
                a.save_draft(self.employee, name, invalid)

    def test_invalid_template_field_definitions(self):
        from sr_hrms.services.appointment_fields import configuration

        item = dict(key="cf_days", type="Text", label="Days")
        for fields in [[item, item], [dict(item, key="employee_name")], [dict(item, source="bank_account_no")],
                       [dict(item, type="Script")], [dict(item, type="Dropdown", choices=["A", "a"])]]:
            with self.assertRaises(frappe.ValidationError):
                configuration(dict(letter_fields=fields), {})
        with self.assertRaises(frappe.ValidationError):
            configuration(dict(signature_position="Anywhere"), {})
        self.assertEqual(configuration(dict(signature_position="Left", signature_section="Default"), {}), {})

    def test_template_and_draft_revalidation(self):
        template = a.save_template(
            dict(
                title="Automatic appointment",
                body="Dear {{employee_name}}, compensation {{salary}}.",
                company_address="Synthetic office",
                signatory="Administrator",
                signatory_title="Authorized Signatory",
                accent_color="#166b65",
                expiry_days=30,
                approved_wording=1,
                offer_structure=self.options["structure"],
            )
        )
        self.assertEqual(template["offer_structure"], self.options["structure"])
        preview = a.preview_draft(
            "", template["name"], dict(employee_name="Prior employee", salary="Prior salary"), template_only=1
        )
        self.assertIn("[EMPLOYEE NAME]", preview["html"])
        self.assertNotIn("Prior employee", preview["html"])
        self.assertNotIn("Prior salary", preview["html"])
        out = self.quote()
        values = dict(
            joining_date=str(self.day),
            monthly_ctc="INR 22450.00",
            annual_ctc="INR 269400.00",
            salary="INR 22450.00 per month (CTC)",
            offer=out["record"],
            salary_breakup=out["salary"],
        )
        draft = a.save_draft(self.employee, template["name"], values)
        pending = a.act(draft["name"], draft["revision"], "submit")
        rule = next(iter(out["record"]["rules"]))
        frappe.db.set_value("Payroll Rule", rule, "modified", "2020-01-01 00:00:00", update_modified=False)
        with self.assertRaisesRegex(frappe.ValidationError, "Recalculate"):
            a.act(pending["name"], pending["revision"], "approve", signature="Test Signatory", consent=1)
        self.assertIsNone(a.offer_assignment(self.employee, self.day))
