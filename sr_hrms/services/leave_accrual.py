"""Replay-safe monthly leave credits for fully completed eligible months."""
from decimal import Decimal, ROUND_HALF_UP
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import add_months, flt, getdate, get_first_day, get_last_day, today

from sr_hrms.services.hr_policy import leave_rule
from sr_hrms.services.leave import create_leave_ledger_entry, ensure_leave_period_open


def monthly_entitlement(rule, months):
    """Cumulative entitlement avoids rounding 8/12 into 8.04 days per year."""
    rate = (Decimal(str(rule.annual_allocation)) / 12 if rule.get("monthly_credit_from_annual")
            else Decimal(str(rule.monthly_earned_leave)))
    return float((rate * months).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def accrue_policy(policy_name, as_of=None):
    policy = employee_gateway.get_doc("Leave Policy", policy_name)
    if policy.disabled or not policy.enable_monthly_accrual:
        return {"months_posted": 0, "days_credited": 0}
    if not policy.accrual_start_date:
        frappe.throw(_("Set Start Monthly Credits From on Leave Policy."))
    cutoff = getdate(as_of or today())
    if cutoff > getdate(today()):
        frappe.throw(_("Monthly leave cannot be credited for a future date."))
    assignments = employee_gateway.get_all("Leave Policy Assignment", filters={
        "leave_policy": policy.name, "company": policy.company, "status": "Active"},
        fields=["employee", "from_date", "to_date"])
    result = {"months_posted": 0, "days_credited": 0}
    for assignment in assignments:
        employee = employee_gateway.get_doc("Employee HRO", assignment.employee)
        if employee.company != policy.company:
            continue
        eligible_start = max(getdate(policy.accrual_start_date), getdate(assignment.from_date),
                             getdate(employee.current_company_joining_date))
        first_month = get_first_day(eligible_start)
        if first_month < eligible_start:
            first_month = get_first_day(add_months(first_month, 1))
        if (first_month > cutoff if policy.credit_at_month_start else get_last_day(first_month) >= cutoff):
            continue
        if employee.last_working_date and getdate(employee.last_working_date) < get_last_day(first_month):
            continue
        for rule in policy.leave_policy_details:
            if not rule.monthly_earned_leave:
                continue
            if flt(rule.annual_allocation) <= 0:
                frappe.throw(_("Set a yearly entitlement for {0} before crediting monthly leave.").format(rule.leave_type))
            allocations = employee_gateway.get_all("Leave Allocation", filters={"employee": employee.name,
                "company": policy.company, "leave_type": rule.leave_type, "status": "Active"}, pluck="name")
            if not allocations:
                frappe.log_error(title="Monthly leave setup incomplete", message="Create an active Leave Allocation for {0}, {1}.".format(employee.full_name, rule.leave_type))
                continue
            for name in allocations:
                allocation = employee_gateway.get_doc("Leave Allocation", name, for_update=True)
                start = max(eligible_start, getdate(allocation.from_date))
                end = min(getdate(allocation.to_date), getdate(assignment.to_date or allocation.to_date),
                          getdate(employee.last_working_date or allocation.to_date))
                month = get_first_day(start)
                if month < start:
                    month = get_first_day(add_months(month, 1))
                eligible_month_number = 0
                # Preserve earlier earned installments when an assignment switches
                # to a new dated policy inside the same allocation.
                cumulative_due = sum(flt(r.credited_days) for r in employee_gateway.get_all(
                    'Leave Accrual', filters={'allocation': allocation.name, 'posting_date': ['<', month]},
                    fields=['credited_days']))
                while (month <= end and month <= cutoff if policy.credit_at_month_start else get_last_day(month) <= end and get_last_day(month) < cutoff):
                    eligible_month_number += 1
                    effective_rule = leave_rule(policy.company, month, rule.leave_type, rule, policy.name)
                    installment = monthly_entitlement(effective_rule, eligible_month_number) - monthly_entitlement(effective_rule, eligible_month_number - 1)
                    cumulative_due += installment
                    posting_date = month if policy.credit_at_month_start else get_last_day(month)
                    key = f"{allocation.name}:{month:%Y-%m}"
                    if not employee_gateway.get_value("Leave Accrual", key, "name", for_update=True):
                        ensure_leave_period_open(policy.company, month, posting_date)
                        # Monthly credits distribute the same entitlement, not an extra
                        # allowance. Used/expired days do not reopen yearly headroom.
                        granted = flt(allocation.allocated_leaves) + flt(allocation.earned_leaves)
                        due = min(flt(effective_rule.annual_allocation), cumulative_due)
                        remaining = max(0, due - granted)
                        days = flt(min(installment, remaining), 2)
                        if effective_rule.max_balance:
                            days = max(0, min(days, flt(effective_rule.max_balance) - flt(allocation.balance_leaves)))
                        credit = employee_gateway.get_doc({"doctype": "Leave Accrual", "accrual_key": key,
                            "company": policy.company, "employee": employee.name, "allocation": allocation.name,
                            "leave_policy": policy.name, "posting_date": posting_date, "credited_days": days})
                        credit.flags.accrual_service = True
                        credit.insert(ignore_permissions=True)
                        if days:
                            allocation.earned_leaves = flt(allocation.earned_leaves) + days
                            allocation.calculate_balance()
                            # An annual allocation can end after an employee leaves. Only earned
                            # months are eligible; do not revalidate its future expiry as attendance.
                            allocation.db_set({"earned_leaves": allocation.earned_leaves,
                                "total_allocated_leaves": allocation.total_allocated_leaves,
                                "new_leaves_allocated": flt(allocation.allocated_leaves) + flt(allocation.earned_leaves),
                                "total_leaves_allocated": allocation.total_allocated_leaves,
                                "balance_leaves": allocation.balance_leaves})
                            create_leave_ledger_entry(employee=employee.name, company=policy.company,
                                leave_type=rule.leave_type, posting_date=posting_date, transaction_type="Accrual",
                                leaves=days, reference_doctype="Leave Accrual", reference_name=credit.name,
                                allocation=allocation.name, remarks=f"Monthly earned leave for {month:%B %Y}")
                        result["months_posted"] += 1
                        result["days_credited"] += days
                    month = get_first_day(add_months(month, 1))
    return result


def credit_monthly_leave():
    for name in employee_gateway.get_all("Leave Policy", filters={"enable_monthly_accrual": 1, "disabled": 0}, pluck="name"):
        frappe.db.savepoint("monthly_leave_policy")
        try:
            accrue_policy(name)
        except Exception:
            frappe.db.rollback(save_point="monthly_leave_policy")
            frappe.log_error(title=f"Monthly leave credit failed: {name}", message=frappe.get_traceback())
