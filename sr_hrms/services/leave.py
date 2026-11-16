from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
import json
from frappe import _
from frappe.utils import add_days, date_diff, getdate, cint

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_company_link,
)


def leave_days(from_date, to_date, half_day=False, half_day_date=None):
    if not from_date or not to_date:
        return 0
    days = date_diff(to_date, from_date) + 1
    if days <= 0:
        return 0
    if half_day:
        if not half_day_date:
            frappe.throw(_("Half Day Date is required."))
        if not getdate(from_date) <= getdate(half_day_date) <= getdate(to_date):
            frappe.throw(_("Half Day Date must fall within the leave period."))
        days -= 0.5
    return days


def calculate_chargeable_dates(employee, company, from_date, to_date, half_day=False, half_day_date=None):
    """Snapshot dated schedules so later policy edits cannot alter approved leave."""
    leave_days(from_date, to_date, half_day, half_day_date)
    if not from_date or not to_date:
        return {}
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day

    from sr_hrms.services.hr_policy import policy_for
    working_only = employee_gateway.get_value("Company", company, "leave_counting_basis") == "Working Days"
    result, schedules = {}, {}
    for day in iter_dates(from_date, to_date):
        policy = policy_for(company, day, employee)
        count_working_days = policy.leave_counting_basis == "Working Days" if policy else working_only
        if policy and policy.get('rotation_enabled'):
            from sr_hrms.services.rotational_off import context
            if context(employee, company, day):count_working_days = True
        if count_working_days:
            assignment = _effective_assignment("Work Schedule Assignment", employee, company, day)
            if not assignment:
                frappe.throw(_("Assign a Work Schedule covering {0} before requesting working-day leave.").format(day))
            schedule = schedules.setdefault(assignment.work_schedule, None)
            if schedule is None:
                schedule = schedules[assignment.work_schedule] = employee_gateway.get_doc("Work Schedule", assignment.work_schedule)
            row = _schedule_day(schedule, assignment.from_date, day)
            from sr_hrms.services.schedule_exceptions import effective_day
            row = effective_day(employee, day, row)
            if not row:
                frappe.throw(_("The Work Schedule does not define {0}.").format(day))
            holiday = schedule.holiday_list and employee_gateway.exists("Holiday", {
                "parent": schedule.holiday_list, "holiday_date": day, "holiday_type": ["!=", "Optional"]})
            if not row.is_working_day or holiday:
                continue
        result[str(day)] = 0.5 if half_day and getdate(half_day_date) == day else 1
    if half_day and str(getdate(half_day_date)) not in result:
        frappe.throw(_("Half Day Date must be a chargeable working day."))
    if not result:
        frappe.throw(_("This request contains no chargeable leave days."))
    return result


def leave_applies_on(row, day):
    snapshot = row.get("chargeable_dates")
    return not snapshot or str(getdate(day)) in json.loads(snapshot)


@frappe.whitelist()
def preview_leave_days(employee, from_date, to_date, half_day=0, half_day_date=None):
    doc = employee_gateway.get_doc("Employee HRO", employee)
    doc.check_permission("read")
    dates = calculate_chargeable_dates(employee, doc.company, from_date, to_date, cint(half_day), half_day_date)
    return {"total_leave_days": sum(dates.values())}


def ensure_leave_period_open(company, from_date, to_date):
    if not company or not from_date or not to_date:
        return
    closed = employee_gateway.exists(
        "Leave Period",
        {
            "company": company,
            "from_date": ["<=", to_date],
            "to_date": [">=", from_date],
            "status": "Closed",
        },
    )
    if closed:
        frappe.throw(
            _("Leave Period {0} is closed.").format(frappe.utils.get_link_to_form("Leave Period", closed))
        )


def get_leave_type(leave_type, company):
    if not leave_type:
        return None
    row = employee_gateway.get_value(
        "Leave Type",
        leave_type,
        [
            "company",
            "leave_type_name",
            "is_leave_without_pay",
            "allow_half_day",
            "requires_attachment",
            "max_continuous_days",
            "disabled",
        ],
        as_dict=True,
    )
    if not row:
        frappe.throw(_("Leave Type {0} does not exist.").format(leave_type))
    if row.company != company:
        frappe.throw(_("Leave Type must belong to company {0}.").format(company))
    if row.disabled:
        frappe.throw(_("Leave Type {0} is disabled.").format(row.leave_type_name))
    return row


def get_active_allocation(employee, leave_type, from_date, to_date):
    rows = employee_gateway.get_all(
        "Leave Allocation",
        filters={
            "employee": employee,
            "leave_type": leave_type,
            "status": "Active",
            "from_date": ["<=", from_date],
            "to_date": [">=", to_date],
        },
        fields=["name", "balance_leaves", "used_leaves"],
        order_by="from_date desc",
        limit_page_length=1,
    )
    return rows[0] if rows else None


def update_allocation_balance(albranch, delta_used):
    allocation = employee_gateway.get_doc("Leave Allocation", albranch, for_update=True)
    allocation.used_leaves = (allocation.used_leaves or 0) + delta_used
    allocation.calculate_balance()
    if allocation.used_leaves < 0:
        frappe.throw(_("Used leaves cannot become negative."))
    if allocation.balance_leaves < 0:
        frappe.throw(_("Leave balance cannot become negative."))
    allocation.save(ignore_permissions=True)
    return allocation


def create_leave_ledger_entry(
    *,
    employee,
    company,
    leave_type,
    posting_date,
    transaction_type,
    leaves,
    reference_doctype,
    reference_name,
    allocation=None,
    remarks=None,
):
    balance_after = None
    if allocation:
        balance_after = employee_gateway.get_value("Leave Allocation", allocation, "balance_leaves")
    entry = employee_gateway.get_doc(
        {
            "doctype": "Leave Ledger Entry",
            "employee": employee,
            "company": company,
            "leave_type": leave_type,
            "posting_date": posting_date,
            "transaction_category": transaction_type,
            "leaves": leaves,
            "allocation": allocation,
            "balance_after_transaction": balance_after,
            "reference_doctype": reference_doctype,
            "reference_name": reference_name,
            "remarks": remarks,
        }
    ).insert(ignore_permissions=True)
    if transaction_type == 'Cancellation' and reference_doctype == 'Leave Application':
        from sr_hrms.services.native_leave_ledger import cancel_consumption
        cancel_consumption(reference_name, entry.name)
        entry.reload()
    return entry


def iter_dates(from_date, to_date):
    current = getdate(from_date)
    end = getdate(to_date)
    while current <= end:
        yield current
        current = add_days(current, 1)


def set_leave_employee_details(doc):
    return set_employee_details(doc)


def validate_leave_links(doc):
    validate_company_link(doc, "leave_type", "Leave Type")
    if doc.meta.has_field("leave_period"):
        validate_company_link(doc, "leave_period", "Leave Period")
