"""Monthly settlements are immutable, allocation-locked, and replay safe."""
from contextvars import ContextVar
import json
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, get_first_day, get_last_day, add_days, add_months, today, flt, now_datetime
from sr_hrms.services.hr_policy import policy_for, leave_rule, daily_rate
from sr_hrms.services.leave import create_leave_ledger_entry

service_write = ContextVar("leave_settlement_write", default=False)


def ledger(allocation, day, kind, days, settlement, note):
    if not days: return
    create_leave_ledger_entry(employee=allocation.employee, company=allocation.company,
        leave_type=allocation.leave_type, allocation=allocation.name, posting_date=day,
        transaction_type=kind, leaves=days, reference_doctype="Leave Monthly Settlement",
        reference_name=settlement, remarks=note)


def save_balance(allocation):
    allocation.calculate_balance()
    allocation.total_leaves_allocated = allocation.total_allocated_leaves
    if allocation.balance_leaves < 0: frappe.throw("Settlement would create a negative leave balance.")
    allocation.db_set({key: allocation.get(key) for key in ["encashed_leaves", "transferred_leaves",
        "expired_leaves", "carried_forward_leaves", "total_allocated_leaves", "total_leaves_allocated", "balance_leaves"]})


def assert_month_open(employee, leave_type, start, end):
    if employee_gateway.exists("Leave Monthly Settlement", {"employee": employee, "leave_type": leave_type,
            "status": "Posted", "month": [">=", get_first_day(start)]}):
        frappe.throw("This leave month is settled. Cancel the unpaid settlement before making backdated leave changes; paid payroll requires a reviewed future adjustment.")


def next_allocation(source):
    start = getdate(add_days(source.to_date, 1))
    if employee_gateway.get_value("Employee HRO", source.employee, "last_working_date"):
        return None
    periods = employee_gateway.get_all("Leave Period", filters={"company": source.company, "from_date": start, "status": "Open"}, pluck="name")
    if not periods:
        if start.month != 1 or start.day != 1:
            frappe.throw("Create the next open Leave Period before carrying forward this allocation.")
        period = employee_gateway.get_doc(dict(doctype="Leave Period", company=source.company,
            period_name=f"Leave Year {start.year}", from_date=start, to_date=f"{start.year}-12-31")).insert(ignore_permissions=True)
    else: period = employee_gateway.get_doc("Leave Period", periods[0])
    existing = employee_gateway.get_value("Leave Allocation", {"employee": source.employee, "leave_type": source.leave_type, "leave_period": period.name})
    if existing: return employee_gateway.get_doc("Leave Allocation", existing, for_update=True)
    return employee_gateway.get_doc(dict(doctype="Leave Allocation", employee=source.employee, company=source.company,
        leave_type=source.leave_type, leave_period=period.name, from_date=period.from_date,
        to_date=period.to_date, status="Active", allocated_leaves=0)).insert(ignore_permissions=True)


def close_month(albranch, month):
    identity = employee_gateway.get_value("Leave Allocation", albranch, ["employee", "company"], as_dict=True)
    employee_gateway.get_doc("Employee HRO", identity.employee, for_update=True)
    allocation = employee_gateway.get_doc("Leave Allocation", albranch, for_update=True)
    start, end = get_first_day(month), get_last_day(month)
    from sr_hrms.services.payroll_demo import is_demo_month
    if end >= getdate(today()):
        prepared = employee_gateway.get_value("Leave Monthly Settlement", {"allocation": allocation.name, "month": start, "status": "Posted"}, "name")
        if prepared and is_demo_month(allocation.company, end):
            return prepared
        frappe.throw("Only completed months can be settled.")
    if end < getdate(allocation.from_date) or start > getdate(allocation.to_date):
        frappe.throw("Month is outside the allocation period.")
    existing = employee_gateway.get_value("Leave Monthly Settlement", {"allocation": allocation.name, "month": start, "status": "Posted"}, "name")
    if existing: return existing
    policy = policy_for(allocation.company, start, allocation.employee)
    if not policy: frappe.throw("No active HR Policy Settings version covers this month.")
    assignments = employee_gateway.get_all("Leave Policy Assignment", filters={"employee": allocation.employee,
        "company": allocation.company, "status": "Active", "from_date": ["<=", end]}, fields=["leave_policy", "to_date"])
    if not any(a.leave_policy == policy.leave_policy and (not a.to_date or getdate(a.to_date) >= start) for a in assignments):
        frappe.throw("Assign the selected Leave Policy to this employee before settlement.")
    previous = get_first_day(add_months(start, -1))
    previous_policy = policy_for(allocation.company, previous, allocation.employee)
    if previous_policy and previous >= get_first_day(allocation.from_date) and not employee_gateway.exists("Leave Monthly Settlement", {"allocation": allocation.name, "month": previous, "status": "Posted"}):
        frappe.throw("Close the previous month first so carry-forward and encashment are calculated in order.")
    from sr_hrms.services.leave_accrual import accrue_policy
    accrue_policy(policy.leave_policy, as_of=add_days(end, 1))
    allocation.reload()
    rule = leave_rule(allocation.company, start, allocation.leave_type, employee=allocation.employee)
    if not rule: frappe.throw("Leave type is not included in this policy version.")
    if employee_gateway.exists("Leave Application", {"employee": allocation.employee, "leave_type": allocation.leave_type,
            "status": "Pending Approval", "from_date": ["<=", end], "to_date": [">=", start]}):
        frappe.throw("Resolve pending leave requests before closing this month.")
    from sr_hrms.services.short_leave import active_rows
    short_rows = active_rows(allocation.employee, allocation.from_date, end, ('Pending Approval', 'Approved'))
    if any(r.leave_type == allocation.leave_type and frappe.db.get_value('Short Leave Request', r.name, 'status') == 'Pending Approval' for r in short_rows):
        frappe.throw('Resolve pending short-leave requests before settling this month.')
    entries = employee_gateway.get_all("Leave Ledger Entry", filters={"allocation": allocation.name, "posting_date": ["<=", end]},
        fields=["posting_date", "leaves", "transaction_category"])
    applications = employee_gateway.get_all("Leave Application", filters={"employee": allocation.employee,
        "leave_type": allocation.leave_type, "status": "Approved", "use_comp_off": 0,
        "from_date": ["<=", end], "to_date": [">=", allocation.from_date]}, fields=["chargeable_dates"])
    consumed = sum(flt(amount) for app in applications for day, amount in json.loads(app.chargeable_dates or "{}").items() if start <= getdate(day) <= end)
    consumed_before = sum(flt(amount) for app in applications for day, amount in json.loads(app.chargeable_dates or "{}").items() if getdate(allocation.from_date) <= getdate(day) < start)
    for row in short_rows:
        if row.leave_type == allocation.leave_type:
            if getdate(row.attendance_date) >= start: consumed += flt(row.paid_days)
            else: consumed_before += flt(row.paid_days)
    # Leave is reported by the actual chargeable day, rather than the approval timestamp.
    entries = [r for r in entries if r.transaction_category not in ("Application", "Cancellation")]
    opening = sum(flt(r.leaves) for r in entries if getdate(r.posting_date) < start) - consumed_before
    earned = sum(flt(r.leaves) for r in entries if getdate(r.posting_date) >= start and r.leaves > 0)
    used = consumed - sum(flt(r.leaves) for r in entries if getdate(r.posting_date) >= start and r.leaves < 0)
    # Accrual through the next day can post next month's opening credit. Only
    # balance earned by this month's end belongs to this settlement. Also cap
    # by today's spendable balance so later approved usage cannot be spent twice.
    settlement_balance = min(max(0, opening + earned - used), max(0, flt(allocation.balance_leaves)))
    credits = sum(flt(r.credited_days) for r in employee_gateway.get_all("Leave Accrual", filters={"allocation": allocation.name,
        "posting_date": ["between", [start, end]]}, fields=["credited_days"]))
    encashed = min(max(credits - consumed, 0), settlement_balance) if policy.unused_leave_policy == "Monthly Encashment" and rule.encashable else 0
    if (policy.unused_leave_policy == "Year-end Encashment"
            and getdate(allocation.to_date) == end and rule.encashable):
        encashed = max(flt(allocation.balance_leaves), 0)
    rate, calculation = 0, "No monthly encashment due"
    if encashed:
        from sr_hrms.services.payroll import get_active_salary_assignment
        assignment = get_active_salary_assignment(allocation.employee, allocation.company, end, end)
        if not assignment: frappe.throw("An approved salary assignment is required for encashment.")
        rate, evidence = daily_rate(assignment, end, policy)
        calculation = f"{policy.unused_leave_policy}: {encashed} days x ({evidence}); monthly credit {credits}, leave used {consumed}."
    carry = expired = 0
    target = None
    balance_after_encashment = flt(allocation.balance_leaves) - encashed
    if policy.unused_leave_policy == 'Monthly Lapse':
        from sr_hrms.services.policy_math import lapse_amount
        expired = float(lapse_amount(max(0, settlement_balance - encashed), credits, consumed,
                                    policy.get('monthly_lapse_scope') or 'All Remaining Balance'))
    if getdate(allocation.to_date) == end:
        if rule.carry_forward and policy.unused_leave_policy not in ('Monthly Lapse', 'Period-end Lapse') and not (policy.unused_leave_policy == "Year-end Encashment" and rule.encashable):
            carry = min(balance_after_encashment, flt(rule.max_carry_forward)) if rule.max_carry_forward else balance_after_encashment
            if carry: target = next_allocation(allocation)
            if not target: carry = 0
        expired = balance_after_encashment - carry
    count = employee_gateway.count("Leave Monthly Settlement", {"allocation": allocation.name, "month": start})
    doc = employee_gateway.get_doc(dict(doctype="Leave Monthly Settlement", settlement_key=f"{allocation.name}:{start}:{count+1}",
        employee=allocation.employee, employee_name=allocation.employee_name, company=allocation.company,
        allocation=allocation.name, leave_type=allocation.leave_type, month=start, policy_version=policy.name,
        status="Posted", opening=opening, earned=earned, used=used, encashed_days=encashed,
        carry_forward_days=carry, expired_days=expired, closing=opening+earned-used-encashed-carry-expired,
        daily_rate=rate, amount=flt(rate*encashed, 2), calculation=calculation,
        target_allocation=target.name if target else None, posted_by=frappe.session.user, posted_on=now_datetime()))
    token = service_write.set(True)
    try: doc.insert(ignore_permissions=True)
    finally: service_write.reset(token)
    allocation.encashed_leaves = flt(allocation.encashed_leaves) + encashed
    allocation.transferred_leaves = flt(allocation.transferred_leaves) + carry
    allocation.expired_leaves = flt(allocation.expired_leaves) + expired
    save_balance(allocation)
    ledger(allocation, end, "Encashment", -encashed, doc.name, calculation)
    ledger(allocation, end, "Adjustment", -carry, doc.name, "Transferred to next leave period")
    ledger(allocation, end, "Expiry", -expired, doc.name, "Unused leave expiry: " + policy.unused_leave_policy)
    if target:
        target.carried_forward_leaves = flt(target.carried_forward_leaves) + carry
        save_balance(target)
        ledger(target, target.from_date, "Allocation", carry, doc.name, "Carry forward from previous leave period")
    return doc.name


def active_slip(settlement):
    return frappe.db.sql("""SELECT s.name FROM `tabSalary Slip` s JOIN `tabSalary Detail` c ON c.parent=s.name
        AND c.parenttype='Salary Slip' WHERE c.leave_settlement=%s AND s.status!='Cancelled' LIMIT 1 FOR UPDATE""", settlement)


def cancel_settlement(name, reason):
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    doc = employee_gateway.get_doc("Leave Monthly Settlement", name)
    require_company_hr_manager(doc.company)
    employee_gateway.get_doc("Employee HRO", doc.employee, for_update=True)
    doc.reload()
    if not (reason or "").strip(): frappe.throw("Cancellation reason is required.")
    if doc.status != "Posted": frappe.throw("Only posted settlements can be cancelled.")
    if active_slip(name): frappe.throw("Withdraw/reverse the linked payroll before cancelling settlement.")
    if employee_gateway.exists(doc.doctype, {"employee": doc.employee, "leave_type": doc.leave_type,
            "status": "Posted", "month": [">", doc.month]}):
        frappe.throw("Cancel later settlements first.")
    allocation = employee_gateway.get_doc("Leave Allocation", doc.allocation, for_update=True)
    if doc.target_allocation:
        target = employee_gateway.get_doc("Leave Allocation", doc.target_allocation, for_update=True)
        if target.balance_leaves < doc.carry_forward_days: frappe.throw("Carried leave has been used; reverse its usage first.")
        target.carried_forward_leaves -= doc.carry_forward_days
        save_balance(target)
        ledger(target, target.from_date, "Adjustment", -doc.carry_forward_days, doc.name, reason)
    allocation.encashed_leaves -= doc.encashed_days
    allocation.transferred_leaves -= doc.carry_forward_days
    allocation.expired_leaves -= doc.expired_days
    save_balance(allocation)
    ledger(allocation, get_last_day(doc.month), "Adjustment", doc.encashed_days+doc.carry_forward_days+doc.expired_days, doc.name, reason)
    doc.status, doc.cancellation_reason = "Cancelled", reason
    token = service_write.set(True)
    try: doc.save(ignore_permissions=True)
    finally: service_write.reset(token)


def add_encashment(doc):
    preview = (getattr(doc, 'flags', None) or {}).get('readiness_preview')
    if not preview:
        employee_gateway.get_doc("Employee HRO", doc.employee, for_update=True)
    # Payroll must not silently omit encashment when the scheduled job was delayed.
    if not preview and getdate(doc.end_date) == getdate(today()):
        from sr_hrms.services.payroll_center import inside
        from sr_hrms.services.payroll_readiness import last_day_enabled
        preview = bool(inside.get() and last_day_enabled(doc.company, doc.end_date))
    if not preview and policy_for(doc.company, get_first_day(doc.end_date), doc.employee):
        for allocation in employee_gateway.get_all("Leave Allocation", filters={"employee": doc.employee,
                "company": doc.company, "status": "Active", "from_date": ["<=", doc.end_date],
                "to_date": [">=", get_first_day(doc.end_date)]}, pluck="name"):
            close_month(allocation, doc.end_date)
    amount = 0
    for row in employee_gateway.get_all("Leave Monthly Settlement", filters={"employee": doc.employee, "company": doc.company,
            "status": "Posted", "amount": [">", 0], "month": ["<=", get_first_day(doc.end_date)]}, fields=["name", "amount", "calculation", "month"]):
        from sr_hrms.services.payroll_demo import is_demo_month
        if is_demo_month(doc.company, doc.end_date) and getdate(row.month) < get_first_day(doc.start_date):
            continue
        linked = active_slip(row.name)
        if linked and linked[0][0] != (doc.flags.get('preview_existing') if preview else doc.name): continue
        component = employee_gateway.get_value("Salary Component", {"company": doc.company, "component_name": "Leave Encashment"})
        if not component and not preview:
            component = employee_gateway.get_doc(dict(doctype="Salary Component", company=doc.company, component_name="Leave Encashment",
                component_type="Earning", payroll_category="Earning", affects_gross=1, affects_net_pay=1, is_taxable=1)).insert(ignore_permissions=True).name
        doc.append("earnings", dict(salary_component=component, component_name="Leave Encashment", component_type="Earning",
            payroll_category="Earning", monthly_amount=row.amount, amount=row.amount, depends_on_payment_days=0,
            affects_gross=1, affects_net_pay=1, is_taxable=1, leave_settlement=row.name, calculation_explanation=row.calculation))
        amount += row.amount
    return flt(amount, 2)


def settle_completed_months():
    for row in employee_gateway.get_all("Leave Allocation", filters={"status": "Active"}, fields=["name", "company", "from_date", "to_date"]):
        policy_names = employee_gateway.get_all("HR Policy Settings", filters={"company": row.company, "status": "Active"}, fields=["effective_from"], order_by="effective_from asc", limit_page_length=1)
        if not policy_names: continue
        month = max(get_first_day(row.from_date), getdate(policy_names[0].effective_from))
        while get_last_day(month) < getdate(today()) and month <= getdate(row.to_date):
            employee = employee_gateway.get_value('Leave Allocation', row.name, 'employee')
            if not policy_for(row.company, month, employee):
                month = get_first_day(add_months(month, 1))
                continue
            frappe.db.savepoint("leave_settlement_job")
            try: close_month(row.name, month)
            except Exception:
                frappe.db.rollback(save_point="leave_settlement_job")
                frappe.log_error(title=f"Leave settlement failed: {row.name} / {month}", message=frappe.get_traceback())
                break
            month = get_first_day(add_months(month, 1))
