"""Hand compatible native monthly policies to the application's credit ledger.

Previously posted balances remain unchanged. The monthly service reconciles
already granted entitlement before adding another installment.
"""
import frappe
from frappe.utils import getdate


def execute():
    plans = {}
    for leave_type in frappe.get_all('Leave Type', filters={'is_earned_leave': 1},
            fields=['name', 'earned_leave_frequency', 'allocate_on_day']):
        allocations = frappe.get_all('Leave Allocation', filters={'leave_type': leave_type.name, 'docstatus': 1},
            fields=['name', 'custom_sr_managed', 'leave_policy', 'leave_policy_assignment', 'from_date'])
        managed = [row for row in allocations if row.custom_sr_managed]
        if not managed:
            continue
        if len(managed) != len(allocations):
            frappe.throw('Separate managed and native earned-leave allocations before credit handoff: ' + leave_type.name)
        if leave_type.earned_leave_frequency != 'Monthly' or leave_type.allocate_on_day != 'First Day':
            frappe.throw('This earned-leave frequency needs an explicit credit-date adapter: ' + leave_type.name)
        for allocation in managed:
            policy = allocation.leave_policy or frappe.db.get_value('Leave Policy Assignment',
                allocation.leave_policy_assignment, 'leave_policy')
            if not policy or not frappe.db.exists('Leave Policy Detail', {'parent': policy, 'leave_type': leave_type.name}):
                frappe.throw('Resolve the earned-leave entitlement policy for ' + allocation.name)
            plan = plans.setdefault(policy, dict(first_day=leave_type.allocate_on_day == 'First Day',
                start=getdate(allocation.from_date), types=set()))
            if plan['first_day'] != (leave_type.allocate_on_day == 'First Day'):
                frappe.throw('Separate policies with different monthly credit dates: ' + policy)
            plan['start'] = min(plan['start'], getdate(allocation.from_date))
            plan['types'].add(leave_type.name)
    for name, plan in plans.items():
        policy = frappe.get_doc('Leave Policy', name)
        for row in policy.leave_policy_details:
            if row.leave_type in plan['types']:
                if not row.annual_allocation or row.annual_allocation < 0:
                    frappe.throw('Set the existing yearly entitlement before monthly handoff: ' + name)
                row.monthly_credit_from_annual = 1
        policy.enable_monthly_accrual = 1
        policy.credit_at_month_start = int(plan['first_day'])
        policy.accrual_start_date = policy.accrual_start_date or plan['start']
        # Disable only types whose submitted allocations all belong to this
        # application. Unmanaged native leave policies keep their own scheduler.
        for leave_type in plan['types']:
            frappe.db.set_value('Leave Type', leave_type, 'is_earned_leave', 0, update_modified=False)
        policy.save(ignore_permissions=True)
    return sorted(plans)
