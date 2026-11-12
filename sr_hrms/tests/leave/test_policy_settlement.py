import json
from unittest.mock import patch
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import today, getdate, get_first_day, get_last_day, add_months, add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user
from sr_hrms.services.leave_settlement import close_month, cancel_settlement, add_encashment, assert_month_open
from sr_hrms.services.hr_policy import policy_for, daily_rate, comp_expiry
from sr_hrms.services.leave_accrual import accrue_policy


class TestPolicySettlement(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Settlement")
        self.company.db_set("leave_counting_basis", "Calendar Days")
        self.employee = create_employee(self.company, create_company_masters(self.company))
        self.start = get_first_day(add_months(today(), -1))
        self.end = get_last_day(self.start)
        self.leave = employee_gateway.get_doc(dict(doctype="Leave Type", company=self.company.name,
            leave_type_name="Casual " + frappe.generate_hash(length=10), allow_half_day=1)).insert()
        self.period = employee_gateway.get_doc(dict(doctype="Leave Period", company=self.company.name, period_name="Year",
            from_date=self.start, to_date=get_last_day(add_months(self.start, 3)))).insert()
        self.allocation = employee_gateway.get_doc(dict(doctype="Leave Allocation", employee=self.employee.name, leave_type=self.leave.name,
            leave_period=self.period.name, from_date=self.period.from_date, to_date=self.period.to_date, allocated_leaves=0)).insert()
        self.leave_policy = employee_gateway.get_doc(dict(doctype="Leave Policy", company=self.company.name, policy_name="Monthly",
            enable_monthly_accrual=1, accrual_start_date=self.start, leave_policy_details=[dict(leave_type=self.leave.name,
            annual_allocation=18, monthly_earned_leave=1.5, encashable=1, carry_forward=1, max_carry_forward=5)])).insert()
        employee_gateway.get_doc(dict(doctype="Leave Policy Assignment", employee=self.employee.name, leave_policy=self.leave_policy.name,
            from_date=self.start, status="Active")).insert()
        self.rate_patch = patch("sr_hrms.services.payroll.get_active_salary_assignment",
            return_value=frappe._dict(monthly_gross=30000, base_salary=30000, monthly_basic_pay=15000))
        self.rate_patch.start()

    def tearDown(self):
        self.rate_patch.stop()
        frappe.set_user("Administrator")

    def version(self, mode="Monthly Encashment", **kwargs):
        # These historical fixtures explicitly exercise the pre-upgrade workflow.
        from sr_hrms.patches.v1_0.comp_off_credit_mode import MODES
        kwargs.setdefault('comp_off_credit_mode', MODES.get(kwargs.get('attendance_benefit_workflow'), 'Application + HR Approval'))
        values=dict(doctype="HR Policy Settings", company=self.company.name, policy_title="Rules", effective_from=self.start,
            leave_policy=self.leave_policy.name, leave_counting_basis="Calendar Days", unused_leave_policy=mode, daily_divisor="Fixed Days", fixed_days=30)
        values.update(kwargs)
        doc=employee_gateway.get_doc(values).insert()
        with patch("sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today", return_value=self.start):
            doc.activate_policy()
        return doc

    def test_encashment_idempotency_balance_and_cancellation(self):
        self.version()
        name=close_month(self.allocation.name,self.start)
        row=employee_gateway.get_doc("Leave Monthly Settlement",name)
        self.assertEqual(row.encashed_days,1.5)
        self.assertEqual(row.amount,1500)
        self.assertEqual(close_month(self.allocation.name,self.start),name)
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves,0)
        self.assertEqual(self.allocation.encashed_leaves,1.5)
        with self.assertRaises(frappe.ValidationError): assert_month_open(self.employee.name,self.leave.name,self.start,self.end)
        with self.assertRaises(frappe.ValidationError): assert_month_open(self.employee.name,self.leave.name,add_days(self.start,-2),add_days(self.start,-1))
        cancel_settlement(name,"Recheck")
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves,1.5)
        replacement=close_month(self.allocation.name,self.start)
        self.assertNotEqual(replacement,name)
        self.assertEqual(employee_gateway.count("Leave Monthly Settlement",{"allocation":self.allocation.name,"status":"Posted"}),1)

    def test_leave_usage_examples(self):
        self.version()
        accrue_policy(self.leave_policy.name)
        for days,expected in [(0,1.5),(.5,1),(1,.5),(1.5,0)]:
            with self.subTest(days=days):
                frappe.db.savepoint("usage_example")
                if days:
                    doc=employee_gateway.get_doc(dict(doctype="Leave Application",employee=self.employee.name,leave_type=self.leave.name,
                        from_date=self.start,to_date=add_days(self.start,1) if days==1.5 else self.start,
                        half_day=int(days in (.5,1.5)),half_day_date=self.start if days in (.5,1.5) else None,reason="Test" )).insert()
                    doc.submit_for_approval();doc.approve()
                row=employee_gateway.get_doc("Leave Monthly Settlement",close_month(self.allocation.name,self.start))
                self.assertEqual(row.encashed_days,expected)
                self.assertEqual(row.amount,expected*1000)
                frappe.db.rollback(save_point="usage_example")

    def test_pending_request_blocks_close(self):
        self.version()
        accrue_policy(self.leave_policy.name)
        doc=employee_gateway.get_doc(dict(doctype="Leave Application",employee=self.employee.name,leave_type=self.leave.name,
            from_date=self.start,to_date=self.start,reason="Pending")).insert()
        doc.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):close_month(self.allocation.name,self.start)

    def test_carry_forward_and_policy_immutability(self):
        version=self.version("Carry Forward")
        row=employee_gateway.get_doc("Leave Monthly Settlement",close_month(self.allocation.name,self.start))
        self.allocation.reload()
        self.assertEqual(row.encashed_days,0)
        self.assertEqual(self.allocation.balance_leaves,1.5)
        version.fixed_days=26
        with self.assertRaises(frappe.ValidationError):version.save()
        self.assertIsNone(policy_for(self.company.name,add_days(self.start,-1)))
        self.assertEqual(policy_for(self.company.name,self.start).name,version.name)

    def test_year_end_transfer_and_reverse(self):
        self.version("Carry Forward")
        self.allocation.db_set("to_date",self.end)
        next_start=add_days(self.end,1)
        self.period.db_set("to_date",self.end)
        next_period=employee_gateway.get_doc(dict(doctype="Leave Period",company=self.company.name,period_name="Next",
            from_date=next_start,to_date=get_last_day(add_months(next_start,11)))).insert()
        row=employee_gateway.get_doc("Leave Monthly Settlement",close_month(self.allocation.name,self.start))
        self.assertEqual(row.carry_forward_days,1.5)
        self.assertEqual(employee_gateway.get_value("Leave Allocation",row.target_allocation,"balance_leaves"),1.5)
        self.allocation.reload();self.assertEqual(self.allocation.balance_leaves,0)
        cancel_settlement(row.name,"Undo")
        self.allocation.reload();self.assertEqual(self.allocation.balance_leaves,1.5)
        self.assertEqual(employee_gateway.get_value("Leave Allocation",row.target_allocation,"balance_leaves"),0)

    def test_basic_fixed_rate_and_expiry(self):
        version=self.version(daily_salary_basis="Basic",comp_off_months=2,expiry_inclusive=0)
        rate,evidence=daily_rate(frappe._dict(monthly_basic_pay=15000),self.start,version)
        self.assertEqual(rate,500)
        self.assertEqual(getdate(comp_expiry(self.company.name,self.start)),getdate(add_days(add_months(self.start,2),-1)))
        self.assertEqual(employee_gateway.get_doc("Leave Monthly Settlement",close_month(self.allocation.name,self.start)).amount,750)

    def test_payroll_line_and_existing_payment_guard(self):
        self.version()
        name=close_month(self.allocation.name,self.start)
        slip=frappe.new_doc("Salary Slip");slip.employee=self.employee.name;slip.company=self.company.name;slip.end_date=self.end
        self.assertEqual(add_encashment(slip),1500)
        self.assertEqual(slip.earnings[0].leave_settlement,name)
        self.assertEqual(slip.earnings[0].depends_on_payment_days,0)
        with patch("sr_hrms.services.leave_settlement.active_slip",return_value=[("other",)]):
            self.assertEqual(add_encashment(slip),0)
            with self.assertRaises(frappe.ValidationError):cancel_settlement(name,"Already paid")

    def test_permissions_and_preview_rollback(self):
        self.version()
        from sr_hrms.api.leave_settlement import review_month
        with patch("sr_hrms.api.leave_settlement.allowed_company",return_value=self.company.name):
            result=review_month(self.start)
            self.assertFalse(result["errors"])
            self.assertEqual(result["rows"][0]["amount"],1500)
            self.assertFalse(employee_gateway.exists("Leave Monthly Settlement",{"allocation":self.allocation.name}))
            self.assertFalse(employee_gateway.exists("Leave Accrual",{"allocation":self.allocation.name}))
            user=create_user("Employee HRO");frappe.set_user(user.name)
            with self.assertRaises(frappe.PermissionError):review_month(self.start,1)
            with self.assertRaises(frappe.PermissionError):self.version()

    def test_reject_future_closing_and_backdated_activation(self):
        with self.assertRaises(frappe.ValidationError):close_month(self.allocation.name,today())
        doc=employee_gateway.get_doc(dict(doctype="HR Policy Settings",company=self.company.name,policy_title="Old",
            effective_from=self.start,leave_policy=self.leave_policy.name)).insert()
        with self.assertRaises(frappe.ValidationError):doc.activate_policy()

    def test_real_payroll_generation_includes_settlement_once(self):
        from sr_hrms.tests.payroll import test_payroll as fixtures
        payroll=fixtures.TestPayroll(methodName="runTest");payroll.setUp()
        employee=payroll._employee_with_payroll()
        self.rate_patch.stop()
        try:
            leave=employee_gateway.get_doc(dict(doctype="Leave Type",company=payroll.company.name,leave_type_name="Paid",allow_half_day=1)).insert()
            period=employee_gateway.get_doc(dict(doctype="Leave Period",company=payroll.company.name,period_name="Year",
                from_date=payroll.period_start,to_date=get_last_day(add_months(payroll.period_start,3)))).insert()
            allocation=employee_gateway.get_doc(dict(doctype="Leave Allocation",employee=employee.name,leave_type=leave.name,leave_period=period.name,
                from_date=period.from_date,to_date=period.to_date)).insert()
            policy=employee_gateway.get_doc(dict(doctype="Leave Policy",company=payroll.company.name,policy_name="Paid",
                enable_monthly_accrual=1,accrual_start_date=payroll.period_start,leave_policy_details=[dict(leave_type=leave.name,
                annual_allocation=18,monthly_earned_leave=1.5,encashable=1)])).insert()
            employee_gateway.get_doc(dict(doctype="Leave Policy Assignment",employee=employee.name,leave_policy=policy.name,
                from_date=payroll.period_start,status="Active")).insert()
            version=employee_gateway.get_doc(dict(doctype="HR Policy Settings",company=payroll.company.name,policy_title="Payroll",
                effective_from=payroll.period_start,leave_policy=policy.name,unused_leave_policy="Monthly Encashment",daily_divisor="Fixed Days",fixed_days=30)).insert()
            with patch("sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today",return_value=payroll.period_start):version.activate_policy()
            self.assertFalse(employee_gateway.exists("Leave Monthly Settlement",{"allocation":allocation.name}))
            entry=payroll._payroll_entry()
            slip=employee_gateway.get_doc("Salary Slip",entry.generate_salary_slips()[0])
            name=employee_gateway.get_value("Leave Monthly Settlement",{"allocation":allocation.name,"status":"Posted"},"name")
            self.assertTrue(name)
            lines=[r for r in slip.earnings if r.leave_settlement==name]
            self.assertEqual(len(lines),1)
            self.assertEqual(lines[0].amount,5000)
            self.assertEqual(slip.gross_pay,105000)
            with self.assertRaises(frappe.ValidationError):cancel_settlement(name,"Linked draft payroll")
        finally:self.rate_patch.start()

    def test_comp_policy_disables_hr_override_and_preserves_legacy(self):
        from sr_hrms.api.comp_off_manager import take_action
        self.version(allow_hr_direct=0)
        with patch("sr_hrms.api.comp_off_manager.allowed_company",return_value=self.company.name):
            frappe.db.savepoint("disabled_credit")
            with self.assertRaises(frappe.ValidationError):take_action("mark",employee=self.employee.name,date=self.start,days=1,reason="Verified")
            frappe.db.rollback(save_point="disabled_credit")
            self.assertFalse(employee_gateway.exists("Comp Off Ledger Entry",{"employee":self.employee.name}))

    def test_father_name_is_optional_and_persisted(self):
        self.employee.father_name="Test Parent"
        self.employee.save()
        self.employee.reload()
        self.assertEqual(self.employee.father_name,"Test Parent")
        self.assertFalse(employee_gateway.get_meta("Employee HRO").get_field("custom_sr_father_name").reqd)

    def test_scheduler_replay_does_not_duplicate_credit_or_settlement(self):
        from sr_hrms.services.leave_settlement import settle_completed_months
        self.version()
        # Limit discovery to this test's allocation; the real worker uses the same close path.
        original=frappe.get_all
        def scoped(doctype,*args,**kwargs):
            if doctype=="Leave Allocation" and kwargs.get("fields")==["name","company","from_date","to_date"]:
                kwargs["filters"]={**kwargs.get("filters",{}),"name":self.allocation.name}
            return original(doctype,*args,**kwargs)
        with patch("sr_hrms.services.leave_settlement.frappe.get_all",side_effect=scoped):
            settle_completed_months();settle_completed_months()
        self.assertEqual(employee_gateway.count("Leave Monthly Settlement",{"allocation":self.allocation.name,"status":"Posted"}),1)
        self.assertEqual(employee_gateway.count("Leave Accrual",{"allocation":self.allocation.name}),1)

    def test_special_date_eligibility_and_thresholds(self):
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        version=self.version(eligible_holidays=0,eligible_weekly_offs=0,special_dates=today(),full_day_hours=7,half_day_hours=3)
        attendance=create_comp_off_attendance(self.employee,hours=3)
        attendance.db_set("attendance_status","Present")
        doc=employee_gateway.get_doc(dict(doctype="Holiday Work Request",employee=self.employee.name,work_date=today(),comp_off_days=.5,reason="Special eligible day")).insert()
        doc.submit_for_approval();doc.approve()
        self.assertEqual(doc.status,"Approved")
        self.assertEqual(doc.policy_version,version.name)
        self.assertTrue(doc.comp_off_ledger_entry)
