from __future__ import annotations

import ast
import json
import math
from datetime import date

import frappe
from sr_hrms.services import employee_gateway, payroll_preview_reads
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate, get_first_day, get_last_day, today

from sr_hrms.services.attendance.rules import set_employee_details, validate_date_range
from sr_hrms.services.leave import iter_dates
from sr_hrms.services.payroll_rules import (
    calculate_effective_rule,
    company_payroll_settings,
    employee_tax_context,
    ordered_rule_rows,
    round_amount,
)

PAYROLL_MANAGER_ROLES = {"HR Manager HRO", "Accounts Manager HRO"}
PAYROLL_USER_ROLES = PAYROLL_MANAGER_ROLES | {"HR User HRO", "Accounts User HRO"}
PAYABLE_ATTENDANCE_STATUSES = {"Present", "Work From Home", "On Duty", "Field Work", "Training"}


@frappe.whitelist()
def get_payroll_employee_identity(employee):
    """Only the identity fields needed by payroll forms, never the personnel record."""
    from sr_hrms.access.policies import get_payroll_user_company

    user = frappe.session.user
    if user != "Administrator" and not (set(effective_roles(user)) & PAYROLL_USER_ROLES):
        frappe.throw(_("Payroll access is required."), frappe.PermissionError)
    row = employee_gateway.get_value("Employee HRO", employee, ["full_name", "company"], as_dict=True)
    if not row or (user != "Administrator" and row.company != get_payroll_user_company(user)):
        frappe.throw(_("Employee HRO is not available in your assigned company."), frappe.PermissionError)
    return {"employee_name": row.full_name, "company": row.company,
            "currency": employee_gateway.get_value("Company", row.company, "default_currency")}


def require_company_payroll_manager(company):
    user = frappe.session.user
    if user == "Administrator":
        return
    if not (set(effective_roles(user)) & PAYROLL_MANAGER_ROLES):
        frappe.throw(_("Only a payroll manager can perform this action."), frappe.PermissionError)
    from sr_hrms.access.policies import get_payroll_user_company

    if get_payroll_user_company(user) != company:
        frappe.throw(_("You can only manage payroll for your assigned company."), frappe.PermissionError)


def set_payroll_employee_details(doc):
    return set_employee_details(doc)


def set_payroll_display_currency(doc):
    """Currency is a server-owned snapshot, not a conversion of payroll values."""
    stored = employee_gateway.get_value(doc.doctype, doc.name, "currency") if not doc.is_new() else None
    doc.currency = stored or employee_gateway.get_value("Company", doc.company, "default_currency")


def validate_monthly_payroll_dates(doc):
    validate_date_range(doc.start_date, doc.end_date, "Start Date", "End Date")
    if doc.start_date and doc.end_date and (doc.get("payroll_type") or "Regular") == "Regular":
        start, end = getdate(doc.start_date), getdate(doc.end_date)
        if start != get_first_day(start) or end != get_last_day(start):
            frappe.throw(_("Regular payroll must cover one complete calendar month."))
    from sr_hrms.services.payroll_demo import is_demo_month
    if doc.end_date and getdate(doc.end_date) >= getdate(today()) and not is_demo_month(doc.company, doc.end_date):
        from sr_hrms.services.payroll_center import inside
        from sr_hrms.services.payroll_readiness import last_day_enabled
        if not inside.get() or not last_day_enabled(doc.company, doc.end_date):
            frappe.throw(_("Payroll can be calculated only after the month is completed."))
    if doc.payment_date and getdate(doc.payment_date) < getdate(doc.end_date):
        frappe.throw(_("Payment Date cannot be before End Date."))


@payroll_preview_reads.cached
def get_active_salary_assignment(employee, company, start_date, end_date):
    rows = employee_gateway.get_all(
        "Salary Structure Assignment",
        filters={
            "employee": employee,
            "company": company,
            "status": ["in", ["Active", "Approved"]],
            "from_date": ["<=", end_date],
        },
        fields=[
            "name",
            "salary_structure",
            "from_date",
            "to_date",
            "base_salary",
            "monthly_basic_pay",
            "salary_basis",
            "annual_ctc",
            "monthly_gross",
        ],
        order_by="from_date desc",
        limit_page_length=0,
    )
    period_start = getdate(start_date)
    for row in rows:
        if not row.to_date or getdate(row.to_date) >= period_start:
            return row
    return None


@payroll_preview_reads.cached
def get_salary_assignment_segments(employee, company, start_date, end_date):
    period_start, period_end = getdate(start_date), getdate(end_date)
    rows = employee_gateway.get_all(
        "Salary Structure Assignment",
        filters={
            "employee": employee,
            "company": company,
            "status": ["in", ["Active", "Approved"]],
            "from_date": ["<=", period_end],
        },
        fields=["name", "salary_structure", "from_date", "to_date"],
        order_by="from_date asc",
        limit_page_length=0,
    )
    segments = []
    cursor = period_start
    for row in rows:
        row_end = getdate(row.to_date) if row.to_date else period_end
        if row_end < period_start:
            continue
        segment_start = max(period_start, getdate(row.from_date))
        segment_end = min(period_end, row_end)
        if segment_start > cursor:
            frappe.throw(
                _("No Salary Structure Assignment covers {0} to {1} for this employee.").format(
                    cursor, add_days(segment_start, -1)
                )
            )
        assignment = employee_gateway.get_doc("Salary Structure Assignment", row.name)
        segments.append(frappe._dict(assignment=assignment, start=segment_start, end=segment_end))
        cursor = add_days(segment_end, 1)
        if cursor > period_end:
            break
    if cursor <= period_end:
        frappe.throw(_("No Salary Structure Assignment covers {0} to {1}.").format(cursor, period_end))
    return segments


@payroll_preview_reads.cached
def get_active_payroll_profile(employee, company, start_date, end_date):
    rows = employee_gateway.get_all(
        "Employee Payroll Profile",
        filters={
            "employee": employee,
            "company": company,
            "status": "Active",
            "effective_from": ["<=", end_date],
        },
        fields=[
            "name",
            "effective_from",
            "effective_to",
            "pf_applicable",
            "pf_percent",
            "pf_calculation_method",
            "pf_fixed_amount",
            "pf_wage_limit_applicable",
            "pf_wage_limit",
            "tds_applicable",
            "tds_monthly_amount",
            "tax_regime",
            "professional_tax_applicable",
            "esi_applicable",
        ],
        order_by="effective_from desc",
        limit_page_length=0,
    )
    period_start, period_end = getdate(start_date), getdate(end_date)
    overlapping = [row for row in rows if not row.effective_to or getdate(row.effective_to) >= period_start]
    if len(overlapping) == 1:
        row = overlapping[0]
        if getdate(row.effective_from) <= period_start and (
            not row.effective_to or getdate(row.effective_to) >= period_end
        ):
            return row
    frappe.throw(
        _("Employee HRO {0} requires one active Payroll Profile covering {1} to {2}. "
          "Missing coverage and mid-period profile changes must be resolved before payroll.").format(
            employee, period_start, period_end
        )
    )


@payroll_preview_reads.cached
def get_active_work_schedule(employee, company, start_date, end_date):
    rows = employee_gateway.get_all(
        "Work Schedule Assignment",
        filters={
            "employee": employee,
            "company": company,
            "status": "Active",
            "from_date": ["<=", end_date],
        },
        fields=["name", "work_schedule", "from_date", "to_date"],
        order_by="from_date desc",
        limit_page_length=0,
    )
    period_start = getdate(start_date)
    for row in rows:
        if not row.to_date or getdate(row.to_date) >= period_start:
            return row
    return None


def calculate_employee_payroll_detail(employee_name, payroll_entry, *, through=None, project=False):
    if frappe.db.exists('Attendance Permission Request', dict(employee=employee_name,
            company=payroll_entry.company, status='Pending Approval',
            attendance_date=['between', [payroll_entry.start_date, payroll_entry.end_date]])):
        frappe.throw('Review pending Attendance Permission requests before calculating payroll.')
    employee = employee_gateway.get_value(
        "Employee HRO",
        employee_name,
        [
            "name",
            "full_name",
            "company",
            "department",
            "current_company_joining_date",
            "original_joining_date",
            "last_working_date",
            "status",
        ],
        as_dict=True,
    )
    if not employee:
        frappe.throw(_("Employee HRO {0} does not exist.").format(employee_name))
    if employee.status == 'Pending Onboarding':
        frappe.throw(_('Complete employee onboarding before generating payroll.'))
    period_start = getdate(payroll_entry.start_date)
    period_end = getdate(payroll_entry.end_date)
    employment = _company_employment(employee.name, payroll_entry.company, period_start, period_end)
    if not employment:
        return None
    joining_date = employment.from_date
    employee_start = max(period_start, getdate(employment.from_date))
    employee_end = min(period_end, getdate(employment.to_date))

    if employee_start > employee_end:
        return None

    if frappe.db.exists('Attendance', {'employee': employee.name, 'company': payroll_entry.company,
            'attendance_date': ['between', [employee_start, employee_end]], 'processing_status': 'Exception'}):
        frappe.throw(_('Resolve attendance exceptions for {0} before calculating payroll.').format(employee.name))

    salary_assignment = get_active_salary_assignment(
        employee.name, payroll_entry.company, employee_start, employee_end
    )
    if not salary_assignment:
        frappe.throw(_("No active Salary Structure Assignment found for employee {0} in {1} to {2}.").format(
            employee.name, employee_start, employee_end
        ))
    get_salary_assignment_segments(employee.name, payroll_entry.company, employee_start, employee_end)
    work_assignment = get_active_work_schedule(
        employee.name, payroll_entry.company, employee_start, employee_end
    )
    if not work_assignment:
        frappe.throw(_("No active Work Schedule Assignment found for {0}.").format(employee.full_name))

    schedule = employee_gateway.get_doc("Work Schedule", work_assignment.work_schedule)
    holiday_dates = _holiday_dates(schedule.holiday_list, employee_start, employee_end)
    schedule_map = _schedule_map(schedule)
    leave_map = _leave_map(employee.name, employee_start, employee_end)
    attendance_map = _attendance_map(employee.name, employee_start, employee_end)
    from sr_hrms.services.schedule_exceptions import effective_day, validate_monthly_quota
    validate_monthly_quota(employee.name, payroll_entry.company, employee_start, employee_end)

    counts = frappe._dict(
        calendar_days=date_diff(employee_end, employee_start) + 1,
        scheduled_working_days=0,
        weekly_off_days=0,
        holiday_days=0,
        present_days=0,
        paid_leave_days=0,
        leave_without_pay_days=0,
        absent_days=0,
        half_day_count=0,
        approved_off_work_days=0,
    )

    pending = 0
    for day in iter_dates(employee_start, employee_end):
        unelapsed = through is not None and day > through
        if unelapsed:
            pending += 1
            if not project:
                continue
        leave = leave_map.get(str(day), frappe._dict(paid=0, lwp=0, comp_off=0))
        attendance_status = attendance_map.get(str(day))
        present = 1 if unelapsed else _present_fraction(attendance_status)
        if present == 0.5:
            counts.half_day_count += 1

        if day in holiday_dates:
            counts.holiday_days += 1
            if present:
                counts.approved_off_work_days += present
            continue

        working = _is_working_day(
            day,
            schedule_map,
            work_assignment.from_date,
            schedule.cycle_length_weeks,
        )
        if not effective_day(employee.name, day, frappe._dict(is_working_day=working)).is_working_day:
            counts.weekly_off_days += 1
            if present:
                counts.approved_off_work_days += present
            continue

        counts.scheduled_working_days += 1
        rotation_off = flt(leave.get('weekly_off'))
        counts.weekly_off_days += rotation_off
        # An approved leave consumes its fraction of the day even when an
        # earlier manual Present record is retained for attendance history.
        # Never count the same day as both worked and paid/unpaid leave.
        present = min(present, max(0, 1 - leave.paid - leave.lwp - rotation_off))
        counts.present_days += present
        counts.paid_leave_days += leave.paid
        counts.leave_without_pay_days += leave.lwp
        counts.absent_days += max(0, 1 - present - leave.paid - leave.lwp - rotation_off)

    comp_off = get_comp_off_summary(employee.name, payroll_entry.company, period_end)
    payable_days = counts.present_days + counts.paid_leave_days + counts.weekly_off_days + counts.holiday_days
    payroll_calendar_days = date_diff(period_end, period_start) + 1
    settings = company_payroll_settings(payroll_entry.company)
    if settings.proration_basis == "Fixed Days":
        denominator = flt(settings.fixed_month_days)
        salary_proration_factor = payable_days / denominator if denominator else 0
    elif settings.proration_basis == "Working Days":
        full_working_days = _scheduled_working_days(
            period_start,
            period_end,
            schedule_map,
            work_assignment.from_date,
            schedule.cycle_length_weeks,
            _holiday_dates(schedule.holiday_list, period_start, period_end),
            employee=employee.name,
        )
        paid_working_days = counts.present_days + counts.paid_leave_days + sum(
            flt(v.get('weekly_off')) for day, v in leave_map.items()
            if through is None or project or getdate(day) <= through)
        salary_proration_factor = paid_working_days / full_working_days if full_working_days else 0
    else:
        salary_proration_factor = payable_days / payroll_calendar_days if payroll_calendar_days else 0
    salary_proration_factor = min(max(salary_proration_factor, 0), 1)
    profile = get_active_payroll_profile(employee.name, payroll_entry.company, employee_start, employee_end)

    return {
        "employee": employee.name,
        "employee_name": employee.full_name,
        "company": payroll_entry.company,
        "department": employment.department or employee.department,
        "work_schedule": schedule.name,
        "work_schedule_assignment": work_assignment.name,
        "salary_structure_assignment": salary_assignment.name,
        "joining_date": joining_date,
        "last_working_date": employment.to_date if employment.is_historical else employee.last_working_date,
        "payroll_start_date": period_start,
        "payroll_end_date": period_end,
        "employee_period_start_date": employee_start,
        "employee_period_end_date": employee_end,
        "calendar_days": flt(counts.calendar_days, 2),
        "payroll_month_days": flt(payroll_calendar_days, 2),
        "scheduled_working_days": flt(counts.scheduled_working_days, 2),
        "weekly_off_days": flt(counts.weekly_off_days, 2),
        "holiday_days": flt(counts.holiday_days, 2),
        "present_days": flt(counts.present_days, 2),
        "paid_leave_days": flt(counts.paid_leave_days, 2),
        "leave_without_pay_days": flt(counts.leave_without_pay_days, 2),
        "absent_days": flt(counts.absent_days, 2),
        "half_day_count": flt(counts.half_day_count, 2),
        "comp_off_earned": flt(comp_off.earned, 2),
        "comp_off_used": flt(comp_off.used, 2),
        "comp_off_expired": flt(comp_off.expired, 2),
        "comp_off_balance": flt(comp_off.balance, 2),
        "approved_weekly_off_holiday_work_days": flt(counts.approved_off_work_days, 2),
        "payable_days": flt(payable_days, 2),
        "unpaid_days": flt(max((counts.calendar_days - pending if through is not None and not project else payroll_calendar_days) - payable_days, 0), 2),
        "salary_proration_factor": salary_proration_factor,
        "pf_applicable": profile.pf_applicable,
        "tds_applicable": profile.tds_applicable,
        "tds_amount": flt(profile.tds_monthly_amount if profile.tds_applicable else 0, 2),
        "remarks": _("Generated using {0} proration from attendance, leave, holidays, and schedule.").format(
            settings.proration_basis
        ),
    }


def calculate_salary_slip(doc):
    if employee_gateway.get_value('Employee HRO', doc.employee, 'status') == 'Pending Onboarding':
        frappe.throw(_('Complete employee onboarding before generating a salary slip.'))
    set_payroll_employee_details(doc)
    validate_date_range(doc.start_date, doc.end_date, "Start Date", "End Date")

    detail = None
    segment_detail = doc.flags.get("salary_segment_detail")
    if segment_detail:
        for key, value in segment_detail.items():
            doc.set(key, value)
    elif doc.payroll_employee_detail:
        detail = employee_gateway.get_doc("Payroll Employee Detail", doc.payroll_employee_detail)
    elif doc.payroll_entry:
        detail = _detail_for_employee(doc.payroll_entry, doc.employee)

    if detail:
        if detail.employee != doc.employee or detail.company != doc.company or detail.parent != doc.payroll_entry:
            frappe.throw(_("Payroll employee detail must match this employee, company and payroll entry."))
        _copy_detail_to_slip(doc, detail)
        # The stored display factor can lose precision. Recalculate from the
        # locked period rather than multiplying salary by a rounded fraction.
        exact_detail = calculate_employee_payroll_detail(doc.employee, employee_gateway.get_doc("Payroll Entry", doc.payroll_entry))
        doc.salary_proration_factor = exact_detail["salary_proration_factor"]

    assignment_segments = get_salary_assignment_segments(
        doc.employee,
        doc.company,
        doc.employee_period_start_date or doc.start_date,
        doc.employee_period_end_date or doc.end_date,
    )
    assignment = assignment_segments[-1].assignment
    structures = {segment.assignment.salary_structure for segment in assignment_segments}
    def pf_choice(revision):
        from sr_hrms.services.pf_cost_sharing import enabled, FIELDS
        if enabled(revision):
            return tuple(revision.get(key) for key in FIELDS)
        mode = revision.get('pf_override_method') or 'Company Rule'
        if mode == 'Fixed Employee Contribution':
            return mode, flt(revision.get('pf_override_amount'))
        if mode in ('Percentage of Basic', 'Percentage of Gross'):
            return mode, flt(revision.get('pf_override_rate')), flt(revision.get('pf_override_wage_limit'))
        return (mode,)
    pf_choices = {pf_choice(segment.assignment) for segment in assignment_segments}
    from sr_hrms.services.pf_cost_sharing import enabled as explicit_pf_shares, BOTH
    all_explicit_pf_shares = all(explicit_pf_shares(s.assignment) for s in assignment_segments)
    esi_choices = {(s.assignment.get('esi_cost_mode') or 'Use existing setup', s.assignment.get('esi_cost_component')) for s in assignment_segments}
    if len(esi_choices) != 1:
        frappe.throw(_('ESIC cost sharing changed within this payroll period. Start the change at the next payroll period.'))
    if len(structures) != 1 or (len(pf_choices) != 1 and not all_explicit_pf_shares):
        return calculate_structure_segments(doc, assignment_segments)
    structure = employee_gateway.get_doc("Salary Structure", assignment.salary_structure)
    profile = get_active_payroll_profile(
        doc.employee, doc.company,
        doc.employee_period_start_date or doc.start_date,
        doc.employee_period_end_date or doc.end_date,
    )
    from sr_hrms.services.payroll_ctc import resolve_monthly_gross
    for segment in assignment_segments:
        if segment.assignment.salary_basis == 'Annual CTC':
            segment.assignment.monthly_gross = resolve_monthly_gross(segment.assignment, segment.start, profile, segment.end)
            segment.assignment.base_salary = segment.assignment.monthly_gross
    # Salary-revision choices also apply to legacy salary components.
    pf_mode = assignment.get('pf_override_method') or 'Company Rule'
    if pf_mode == 'Fixed Employee Contribution':
        profile = frappe._dict(profile)
        profile.update(pf_applicable=1, pf_calculation_method='Fixed Amount',
                       pf_fixed_amount=assignment.pf_override_amount,
                       pf_wage_limit_applicable=0)
    elif pf_mode == 'Not Applicable':
        profile = frappe._dict(profile)
        profile.pf_applicable = 0
    if segment_detail:
        profile = frappe._dict(profile)
        profile.tds_monthly_amount = flt(profile.tds_monthly_amount) * doc.flags.segment_share
    settings = company_payroll_settings(doc.company)
    doc.salary_structure = structure.name
    bases = {segment.assignment.salary_basis or "Monthly Gross" for segment in assignment_segments}
    doc.salary_basis = next(iter(bases)) if len(bases) == 1 else "Effective-dated Mixed"
    employment_days = sum(date_diff(segment.end, segment.start) + 1 for segment in assignment_segments)
    doc.monthly_gross = flt(
        sum(
            flt(segment.assignment.monthly_gross or segment.assignment.base_salary)
            * (date_diff(segment.end, segment.start) + 1)
            / employment_days
            for segment in assignment_segments
        ),
        2,
    )
    doc.annual_ctc = flt(
        sum(
            flt(
                segment.assignment.annual_ctc
                or flt(segment.assignment.monthly_gross or segment.assignment.base_salary) * 12
            )
            * (date_diff(segment.end, segment.start) + 1)
            / employment_days
            for segment in assignment_segments
        ),
        2,
    )
    doc.earnings = []
    doc.deductions = []
    doc.pf_employee_contribution = doc.pf_employer_contribution = doc.tds_amount = 0
    from sr_hrms.services.payroll_statutory import deduction_sources, esi_wages, annual_projection
    sources = deduction_sources(structure, doc.company, doc.end_date, settings)

    from sr_hrms.services.policy_overtime import overtime_hours
    context = frappe._dict(
        base_salary=doc.monthly_gross,
        monthly_gross=doc.monthly_gross,
        annual_ctc=doc.annual_ctc,
        payable_days=flt(doc.payable_days, 2),
        month_days=flt(doc.payroll_month_days, 2),
        payroll_month_days=flt(doc.payroll_month_days, 2),
        working_days=flt(doc.scheduled_working_days, 2),
        scheduled_working_days=flt(doc.scheduled_working_days, 2),
        calendar_days=flt(doc.calendar_days, 2),
        salary_proration_factor=flt(doc.salary_proration_factor),
        calendar_proration_factor=(
            flt(doc.calendar_days, 6) / flt(doc.payroll_month_days, 6) if doc.payroll_month_days else 0
        ),
        overtime_hours=overtime_hours(doc.employee, doc.company,
            doc.employee_period_start_date or doc.start_date, doc.employee_period_end_date or doc.end_date, structure),
        leave_without_pay_days=flt(doc.leave_without_pay_days, 2),
        absent_days=flt(doc.absent_days, 2),
        basic=0,
        hra=0,
        gross=0,
        taxable_income=0,
        esi_applicable=int(bool(profile.esi_applicable)),
        esi_eligibility_wages=doc.monthly_gross,
        tds_applicable=int(bool(profile.tds_applicable)),
    )
    if profile.esi_applicable:
        context.esi_eligibility_wages = esi_wages(doc.employee, doc.company,
            doc.employee_period_end_date or doc.end_date, doc.monthly_gross, settings)
    context.update(employee_tax_context(doc.employee, doc.company, doc.end_date, profile=profile, settings=settings))

    snapshots = []
    employer_contribution_total = reimbursement_total = net_additions = 0
    configured_employer_pf = None
    explicit_pf_recovery = 0
    employer_recovery_lines = []
    recurring_taxable = 0
    extras_added = False
    doc.flags.preview_ot_hours = context.overtime_hours

    def add_period_extras():
        nonlocal extras_added
        if extras_added:
            return
        extras_added = True
        from sr_hrms.services.holiday_benefits import add_double_pay
        from sr_hrms.services.leave_settlement import add_encashment
        extra = 0 if segment_detail else add_double_pay(doc) + add_encashment(doc)
        context.gross += extra
        context.taxable_income += extra
    for row in ordered_rule_rows(structure.earnings, doc.company, doc.end_date):
        component = employee_gateway.get_doc("Salary Component", row.salary_component)
        from sr_hrms.services.overtime_pay import uses_overtime, calculate as calculate_dated_overtime
        ot_start,ot_end=doc.employee_period_start_date or doc.start_date,doc.employee_period_end_date or doc.end_date
        dated_ot = calculate_dated_overtime(row,structure,assignment_segments,context,doc.employee,
            doc.company,ot_start,ot_end,settings) if uses_overtime(row,doc.company,ot_start,ot_end) else None
        if row.rule_mode == "Approved Payroll Rule":
            from sr_hrms.services.payroll_rules import approved_rule
            if approved_rule(doc.company, component.name, doc.end_date).category == 'Employer Contribution':
                add_period_extras()
            from sr_hrms.services.company_pf import calculate_dated as calculate_dated_pf
            rule, result = dated_ot or calculate_dated_pf(row, structure, assignment_segments, context, doc, settings) or calculate_effective_rule(
                doc.company,
                component.name,
                context,
                assignment,
                doc.employee,
                doc.employee_period_start_date or doc.start_date,
                doc.employee_period_end_date or doc.end_date,
                settings,
            )
            monthly_amount, amount = result.monthly_amount, result.amount
            line = salary_slip_rule_component(component, rule, result)
            snapshots.append(json.loads(result.snapshot))
            if result.affects_gross:
                context.gross += amount
            if result.affects_taxable_income:
                context.taxable_income += amount
            if result.category == "Employer Contribution":
                employer_contribution_total += amount
                from sr_hrms.services.employer_cost_recovery import line as recovery_line
                if rule.get('recover_from_salary') and rule.template_code == 'EPF_EMPLOYER':
                    for segment in assignment_segments:
                        recovery_line(rule, 0, segment.assignment)
                recovered = recovery_line(rule, amount, assignment)
                if recovered:
                    employer_recovery_lines.append(recovered)
                if rule.template_code in {'EPF_EMPLOYER', 'EPS_EMPLOYER'}:
                    configured_employer_pf = (configured_employer_pf or 0) + amount
                    if all_explicit_pf_shares:
                        evidence = json.loads(result.snapshot).get('pf_segments')
                        if evidence:
                            by_name = {s.assignment.name: s.assignment for s in assignment_segments}
                            explicit_pf_recovery += sum(flt(p['amount']) for p in evidence
                                if by_name[p['assignment']].get('pf_cost_mode') == BOTH)
                        elif assignment.get('pf_cost_mode') == BOTH:
                            explicit_pf_recovery += amount
            if result.category == "Reimbursement":
                reimbursement_total += amount
                if result.affects_net_pay:
                    net_additions += amount
        else:
            monthly_amount = dated_ot[1].amount if dated_ot else component_monthly_amount(row, context, settings)
            amount = prorate_amount(monthly_amount, row.depends_on_payment_days, doc.salary_proration_factor)
            if segment_detail and not row.depends_on_payment_days and not dated_ot:
                amount = flt(amount * doc.flags.segment_share, 2)
            line = salary_slip_component(row, component, monthly_amount, amount)
            if dated_ot:
                line.update(calculation_explanation=dated_ot[1].explanation,rule_snapshot=dated_ot[1].snapshot)
                snapshots.append(json.loads(dated_ot[1].snapshot))
            context.gross += amount
            if row.is_taxable:
                context.taxable_income += amount
        from sr_hrms.services.company_pf import is_hra
        if not dated_ot:
            if row.rule_mode == 'Approved Payroll Rule':
                if result.affects_taxable_income and rule.calculation_method not in ('Manual Input','Quantity x Rate'):
                    recurring_taxable += monthly_amount
            elif row.is_taxable:
                recurring_taxable += monthly_amount
        if is_hra(component):
            context.hra += monthly_amount
        if component.is_basic:
            context.basic = monthly_amount
            if row.rule_mode != "Approved Payroll Rule" and pf_mode != 'Company Rule':
                doc.pf_wages = prorate_pf_wages(context.basic, profile, doc.salary_proration_factor)
        if component.abbr and component.abbr.lower() != 'hra':
            context[component.abbr.lower()] = monthly_amount
        doc.append("earnings", line)

    add_period_extras()
    gross_pay = flt(context.gross, 2)
    context.annual_projected_taxable_income = annual_projection(context, recurring_taxable,
        doc.employee, doc.end_date, settings)
    total_deduction = 0
    charged_tds = False
    for row in ordered_rule_rows(structure.deductions, doc.company, doc.end_date):
        component = employee_gateway.get_doc("Salary Component", row.salary_component)
        if row.rule_mode != 'Approved Payroll Rule' and (
                (component.is_pf and 'PF' in sources) or (component.is_tds and 'TDS' in sources)):
            if component.is_pf:
                # Retain the legacy employer cost while the approved employee
                # deduction replaces the legacy employee line.
                saved_employee_pf = (doc.pf_employee_contribution, doc.pf_wages)
                calculate_deduction_amount(component, context.basic, row, doc, profile, assignment, context)
                doc.pf_employee_contribution, doc.pf_wages = saved_employee_pf
            continue
        if row.rule_mode == "Approved Payroll Rule":
            from sr_hrms.services.payroll_rules import approved_rule
            if (charged_tds and assignment.get('tds_override_method') == 'Fixed Monthly Amount'
                    and approved_rule(doc.company,component.name,doc.end_date).template_code in {'TDS','TDS_NEW','TDS_OLD'}):
                continue
            from sr_hrms.services.company_pf import calculate_dated as calculate_dated_pf
            rule, result = calculate_dated_pf(row, structure, assignment_segments, context, doc, settings) or calculate_effective_rule(
                doc.company,
                component.name,
                context,
                assignment,
                doc.employee,
                doc.employee_period_start_date or doc.start_date,
                doc.employee_period_end_date or doc.end_date,
                settings,
            )
            monthly_amount, amount = result.monthly_amount, result.amount
            if result.affects_net_pay or result.category == "Employee Deduction":
                total_deduction += amount
            if result.affects_ctc:
                employer_contribution_total += amount
            line = salary_slip_rule_component(component, rule, result)
            snapshots.append(json.loads(result.snapshot))
            if rule.template_code == "EPF_EMPLOYEE":
                doc.pf_applicable = int(amount > 0)
                doc.pf_employee_contribution = amount
                result_snapshot = json.loads(result.snapshot)
                employee_override = result_snapshot.get("employee_override") or {}
                if result.pf_wages is not None:
                    doc.pf_wages = flt(result.pf_wages, 2)
                elif employee_override.get("type") == "PF":
                    doc.pf_wages = flt(employee_override.get("pf_wages"), 2)
                else:
                    parameters = {item.parameter_name: item.value for item in rule.parameters}
                    configured_limit = flt(parameters.get("pf_wage_limit"))
                    doc.pf_wages = flt(
                        min(context.basic, configured_limit) if configured_limit else context.basic,
                        2,
                    ) * flt(doc.salary_proration_factor)
            elif rule.template_code in {"TDS", "TDS_NEW", "TDS_OLD"}:
                if amount and charged_tds:
                    frappe.throw('Multiple approved TDS rules produce a deduction. Review the effective conditions.')
                charged_tds = charged_tds or bool(amount)
                doc.tds_amount += amount
                doc.tds_applicable = int(doc.tds_amount > 0)
        else:
            monthly_amount = component_monthly_amount(row, context, settings)
            amount = calculate_deduction_amount(component, monthly_amount, row, doc, profile, assignment, context)
            if component.is_pf and profile.get('pf_calculation_method') == 'Fixed Amount':
                monthly_amount = flt(profile.pf_fixed_amount)
            if component.is_pf and pf_mode == 'Company Rule':
                from sr_hrms.services.company_pf import monthly_pf
                monthly_amount = monthly_pf(context)
            if segment_detail and not row.depends_on_payment_days and not component.is_pf and not component.is_tds:
                amount = flt(amount * doc.flags.segment_share, 2)
            total_deduction += amount
            line = salary_slip_component(row, component, monthly_amount, amount)
            if component.is_pf and pf_mode == 'Company Rule':
                line.update(formula='(basic + hra) * 0.12', depends_on_payment_days=1,
                            calculation_explanation=f'Company Rule: 12% of Basic + HRA; monthly PF {monthly_amount}; proration {doc.salary_proration_factor}; deduction {amount}.')
            if component.is_pf and pf_mode != 'Company Rule' and profile.get('pf_calculation_method') == 'Fixed Amount':
                line['formula'] = ''
                line['depends_on_payment_days'] = 1
                line['calculation_explanation'] = (
                    f'Fixed monthly employee PF {monthly_amount}; attendance proration '
                    f'{doc.salary_proration_factor}; result {amount}. Employer PF is configured separately.'
                )
        if component.abbr:
            context[component.abbr.lower()] = monthly_amount
        doc.append("deductions", line)

    if not any(row.rule_mode == "Approved Payroll Rule" for row in structure.deductions):
        doc.pf_applicable = 1 if pf_mode == 'Company Rule' else profile.pf_applicable
        tds_mode = assignment.get('tds_override_method') or 'Automatic'
        doc.tds_applicable = (0 if tds_mode == 'Not Applicable' else
                              1 if tds_mode == 'Fixed Monthly Amount' else profile.tds_applicable)
    doc.gross_pay = gross_pay
    doc.total_deduction = flt(total_deduction, 2)
    doc.reimbursement_total = flt(reimbursement_total, 2)
    doc.employer_contribution_total = flt(employer_contribution_total, 2)
    if configured_employer_pf is not None:
        doc.pf_employer_contribution = flt(configured_employer_pf, 2)
    else:
        if settings.get('legacy_employer_pf_policy') == 'Explicit Rules Only':
            doc.pf_employer_contribution = 0
        employer_contribution_total += flt(doc.pf_employer_contribution)
        doc.employer_contribution_total = flt(employer_contribution_total, 2)
    from sr_hrms.services.pf_cost_sharing import add_recovery_line
    recovery_assignment = next((s.assignment for s in assignment_segments if s.assignment.get('pf_cost_mode') == BOTH), assignment)
    pf_cost_recovery = add_recovery_line(doc, recovery_assignment,
        explicit_pf_recovery if all_explicit_pf_shares else doc.pf_employer_contribution)
    total_deduction += pf_cost_recovery
    rule_cost_recovery = sum(row['amount'] for row in employer_recovery_lines)
    existing_deductions = {row.salary_component for row in doc.deductions}
    if any(row['salary_component'] in existing_deductions for row in employer_recovery_lines):
        frappe.throw('Employer cost allocation is already present in deductions. Remove the duplicate before payroll.')
    for row in employer_recovery_lines:
        doc.append('deductions', row)
    total_deduction += rule_cost_recovery
    doc.total_deduction = flt(total_deduction, 2)
    doc.taxable_income = flt(context.taxable_income, 2)
    doc.total_ctc = flt(gross_pay + employer_contribution_total - pf_cost_recovery - rule_cost_recovery, 2)
    doc.net_pay = flt(gross_pay + net_additions - total_deduction, 2)
    if doc.net_pay < 0 and not settings.allow_negative_net_pay:
        frappe.throw(_("Net Pay cannot be negative under the company payroll settings."))
    doc.calculation_snapshot = json.dumps(
        {
            "settings": {
                "salary_basis": settings.salary_basis,
                "proration_basis": settings.proration_basis,
                "rounding_method": settings.rounding_method,
                "decimal_precision": settings.decimal_precision,
                "statutory_source_policy": settings.get('statutory_source_policy') or 'Approved Rule First',
                "esi_coverage_mode": settings.get('esi_coverage_mode') or 'Contribution Period',
                "tax_projection_mode": settings.get('tax_projection_mode') or 'Remaining Employment',
                "legacy_employer_pf_policy": settings.get('legacy_employer_pf_policy') or 'Employee Profile',
                "esi_period_start_month": settings.get('esi_period_start_month') or 4,
                "esi_period_months": settings.get('esi_period_months') or 6,
                "financial_year_start_month": settings.get('financial_year_start_month') or 4,
            },
            "salary_assignment": assignment.name,
            "salary_assignment_segments": [
                {
                    "assignment": segment.assignment.name,
                    "from_date": str(segment.start),
                    "to_date": str(segment.end),
                    "monthly_gross": segment.assignment.monthly_gross,
                    "annual_ctc": segment.assignment.annual_ctc,
                }
                for segment in assignment_segments
            ],
            "annual_ctc": doc.annual_ctc,
            "esi_eligibility_wages": context.esi_eligibility_wages,
            "taxable_income_ytd": context.taxable_income_ytd,
            "annual_projected_taxable_income": context.annual_projected_taxable_income,
            "employer_contribution_total": doc.employer_contribution_total,
            "employer_pf": doc.pf_employer_contribution,
            "employer_pf_cost_recovery": pf_cost_recovery,
            "pf_cost_mode": assignment.get('pf_cost_mode') or 'Use existing setup',
            "monthly_gross": doc.monthly_gross,
            "rules": snapshots,
            "gross_pay": doc.gross_pay,
            "total_deduction": doc.total_deduction,
            "net_pay": doc.net_pay,
            "total_ctc": doc.total_ctc,
        },
        sort_keys=True,
        default=str,
    )


def calculate_structure_segments(doc, segments):
    """Calculate each effective-dated structure using its own payable days.

    The month denominator stays fixed and benefits are attached once to the
    final slip. Keep segment snapshots so every component remains auditable.
    """
    settings = company_payroll_settings(doc.company)
    structures = [employee_gateway.get_doc("Salary Structure", s.assignment.salary_structure) for s in segments]
    if any(r.rule_mode == "Approved Payroll Rule" for s in structures for r in list(s.earnings)+list(s.deductions)):
        frappe.throw(_("Mixed salary structures using Approved Payroll Rules require a single compatible structure. Use effective-dated rule revisions instead."))
    totals = {k: 0 for k in ("gross_pay", "total_deduction", "net_pay", "pf_wages", "pf_employee_contribution",
        "pf_employer_contribution", "tds_amount", "taxable_income", "total_ctc", "reimbursement_total", "employer_contribution_total")}
    parts = []
    flags = dict(pf_applicable=0, tds_applicable=0)
    doc.earnings, doc.deductions = [], []
    for segment in segments:
        detail = calculate_employee_payroll_detail(doc.employee, frappe._dict(company=doc.company,
            start_date=segment.start, end_date=segment.end),
            through=doc.flags.get('preview_through'), project=doc.flags.get('preview_project', False))
        if settings.proration_basis == "Working Days":
            denominator = flt(doc.scheduled_working_days)
            numerator = detail['present_days'] + detail['paid_leave_days']
        else:
            denominator = flt(settings.fixed_month_days) if settings.proration_basis == "Fixed Days" else flt(doc.payroll_month_days)
            numerator = detail['payable_days']
        detail['salary_proration_factor'] = numerator / denominator if denominator else 0
        detail['payroll_month_days'] = doc.payroll_month_days
        part = employee_gateway.get_doc(doc.as_dict())
        part.flags.readiness_preview = doc.flags.get('readiness_preview')
        part.flags.preview_existing = doc.flags.get('preview_existing')
        part.flags.salary_segment_detail = detail
        part.flags.segment_share = (date_diff(segment.end, segment.start)+1) / flt(doc.payroll_month_days)
        calculate_salary_slip(part)
        for field in flags:flags[field] = max(flags[field], part.get(field) or 0)
        for field in totals:totals[field] += flt(part.get(field))
        for field in ('earnings','deductions'):
            for row in part.get(field):
                values = row.as_dict()
                for key in ('name','parent','parenttype','parentfield','idx'):values.pop(key,None)
                values['calculation_explanation'] = f"{segment.start} to {segment.end}: {segment.assignment.salary_structure}. " + (row.calculation_explanation or '')
                doc.append(field, values)
        parts.append(json.loads(part.calculation_snapshot))
    from sr_hrms.services.holiday_benefits import add_double_pay
    from sr_hrms.services.leave_settlement import add_encashment
    extra = add_double_pay(doc) + add_encashment(doc)
    for field in ('gross_pay','net_pay','taxable_income','total_ctc'):totals[field] += extra
    for field,value in totals.items():doc.set(field,flt(value,2))
    for field,value in flags.items():doc.set(field,value)
    doc.salary_structure = segments[-1].assignment.salary_structure
    doc.salary_basis = "Effective-dated Mixed"
    doc.monthly_gross = flt(sum(flt(s.assignment.monthly_gross or s.assignment.base_salary)*(date_diff(s.end,s.start)+1) for s in segments) / sum(date_diff(s.end,s.start)+1 for s in segments),2)
    doc.annual_ctc = flt(sum(flt(s.assignment.annual_ctc or flt(s.assignment.monthly_gross or s.assignment.base_salary)*12)*(date_diff(s.end,s.start)+1) for s in segments) / sum(date_diff(s.end,s.start)+1 for s in segments),2)
    doc.calculation_snapshot = json.dumps(dict(structure_segments=parts,gross_pay=doc.gross_pay,net_pay=doc.net_pay),default=str)


def component_monthly_amount(row, context, settings=None):
    if row.formula:
        return evaluate_formula(row.formula, context, settings)
    return flt(row.amount, 2)


def prorate_amount(monthly_amount, depends_on_payment_days, salary_proration_factor):
    if depends_on_payment_days:
        return flt(monthly_amount * flt(salary_proration_factor), 2)
    return flt(monthly_amount, 2)


def calculate_deduction_amount(component, monthly_amount, row, doc, profile, assignment=None, context=None):
    if component.is_pf:
        mode = assignment.get('pf_override_method') if assignment else None
        if mode == 'Company Rule':
            from sr_hrms.services.company_pf import monthly_pf
            doc.pf_wages = flt((flt(context.get('basic')) + flt(context.get('hra'))) * flt(doc.salary_proration_factor), 2)
            amount = prorate_amount(monthly_pf(context), True, doc.salary_proration_factor)
            doc.pf_applicable = 1
            doc.pf_employee_contribution = amount
            doc.pf_employer_contribution = 0
            return amount
        if mode in ('Percentage of Basic', 'Percentage of Gross'):
            base = flt(context.get('basic' if mode == 'Percentage of Basic' else 'monthly_gross'))
            limit = flt(assignment.pf_override_wage_limit)
            wages = (min(base, limit) if limit > 0 else base) * flt(doc.salary_proration_factor)
            amount = flt(wages * flt(assignment.pf_override_rate) / 100, 2)
            doc.pf_wages = flt(wages, 2)
            doc.pf_employee_contribution = amount
            # Preserve the legacy employer calculation separately from employee overrides.
            doc.pf_employer_contribution = flt(prorate_pf_wages(flt(context.basic), profile,
                doc.salary_proration_factor) * flt(profile.pf_percent) / 100, 2) if profile.pf_applicable else 0
            return amount
        if not profile.pf_applicable:
            doc.pf_employee_contribution = 0
            doc.pf_employer_contribution = 0
            return 0
        if profile.get('pf_calculation_method') == 'Fixed Amount':
            amount = flt(flt(profile.pf_fixed_amount) * flt(doc.salary_proration_factor), 2)
            doc.pf_employee_contribution = amount
            # An employee-specific amount must not invent an employer contribution.
            doc.pf_employer_contribution = 0
            return amount
        wages = doc.pf_wages or prorate_pf_wages(monthly_amount, profile, doc.salary_proration_factor)
        if flt(profile.pf_percent) <= 0:
            frappe.throw(_("An explicit positive PF Percent is required for this employee."))
        amount = flt(wages * flt(profile.pf_percent) / 100, 2)
        doc.pf_employee_contribution = amount
        doc.pf_employer_contribution = amount
        return amount
    if component.is_tds:
        from sr_hrms.services.payroll_statutory import tds_amount
        doc.tds_amount = flt(tds_amount(assignment or {}, profile, doc.flags.get('segment_share') or 1), 2)
        return doc.tds_amount
    return prorate_amount(monthly_amount, row.depends_on_payment_days, doc.salary_proration_factor)


def prorate_pf_wages(monthly_basic, profile, salary_proration_factor):
    wage = flt(monthly_basic, 2)
    if profile.pf_wage_limit_applicable:
        if flt(profile.pf_wage_limit) <= 0:
            frappe.throw(_("An explicit positive PF Wage Limit is required for this employee."))
        wage = min(wage, flt(profile.pf_wage_limit, 2))
    return flt(wage * flt(salary_proration_factor), 2)


def salary_slip_component(row, component, monthly_amount, amount):
    return {
        "salary_component": component.name,
        "component_name": component.component_name,
        "component_type": component.type,
        "monthly_amount": flt(monthly_amount, 2),
        "amount": flt(amount, 2),
        "formula": row.formula,
        "depends_on_payment_days": row.depends_on_payment_days,
        "is_taxable": row.is_taxable,
        "payroll_category": component.payroll_category or component.type,
        "affects_gross": int(component.type == "Earning"),
        "affects_net_pay": int(component.type == "Deduction"),
        "affects_ctc": int(component.type == "Earning"),
    }


def salary_slip_rule_component(component, rule, result):
    return {
        "salary_component": component.name,
        "component_name": component.component_name,
        "component_type": component.type,
        "payroll_category": result.category,
        "payroll_rule": rule.name,
        "monthly_amount": result.monthly_amount,
        "amount": result.amount,
        "formula": rule.formula or rule.calculation_base,
        "depends_on_payment_days": int(rule.proration_method == "Attendance"),
        "is_taxable": result.affects_taxable_income,
        "affects_gross": result.affects_gross,
        "affects_net_pay": result.affects_net_pay,
        "affects_ctc": result.affects_ctc,
        "calculation_explanation": result.explanation,
        "rule_snapshot": result.snapshot,
    }


def evaluate_formula(formula, context, settings=None):
    try:
        tree = ast.parse(formula, mode="eval")
        value = _eval_node(tree.body, context)
        return round_amount(value, 'Company Default', settings) if settings else flt(value, 2)
    except Exception:
        frappe.throw(_("Invalid salary formula: {0}").format(formula))


def expire_comp_off_entries(posting_date=None):
    posting_date = getdate(posting_date or today())
    rows = employee_gateway.get_all(
        "Comp Off Ledger Entry",
        filters={
            "transaction_type": "Earned",
            "expiry_date": ["<", posting_date],
            "expired": 0,
        },
        fields=[
            "name",
            "employee",
            "company",
            "comp_off_days",
            "expiry_date",
            "reference_doctype",
            "reference_name",
        ],
        limit_page_length=0,
    )
    expired = []
    for row in rows:
        # Frappe date filters may coalesce NULL to an old date. A blank expiry
        # explicitly means a non-expiring credit, never an overdue credit.
        if not row.expiry_date:
            continue
        employee_gateway.get_doc("Employee HRO", row.employee, for_update=True)
        if employee_gateway.get_value("Comp Off Ledger Entry", row.name, "expired"):
            continue
        summary = get_comp_off_summary(row.employee, row.company, row.expiry_date)
        balance = next((c.balance for c in summary.credits if c.name == row.name), 0)
        if balance <= 0:
            frappe.db.set_value("Comp Off Ledger Entry", row.name, "expired", 1, update_modified=False)
            continue
        employee_gateway.get_doc(
            {
                "doctype": "Comp Off Ledger Entry",
                "employee": row.employee,
                "company": row.company,
                "posting_date": posting_date,
                "work_date": row.expiry_date,
                "transaction_type": "Expired",
                "comp_off_days": balance,
                "against_entry": row.name,
                "reference_doctype": row.reference_doctype,
                "reference_name": row.reference_name,
                "remarks": f"Unused comp-off expired after its validity date {getdate(row.expiry_date)}.",
            }
        ).insert(ignore_permissions=True)
        frappe.db.set_value("Comp Off Ledger Entry", row.name, "expired", 1, update_modified=False)
        expired.append(row.name)
    return expired


def _comp_off_ledger_order(rows):
    """Keep date order while applying each referenced entry before its reversal.

    Equal timestamps, imported records or clock corrections must not make a
    restoration disappear just because SQL returns it before its usage.
    """
    by_name = {row.name: row for row in rows}
    ordered, visited, visiting = [], set(), set()

    def visit(row):
        if row.name in visited:
            return
        if row.name in visiting:
            frappe.throw(_("Comp-off ledger contains circular references. Review its entries before proceeding."))
        visiting.add(row.name)
        previous = by_name.get(row.against_entry)
        if previous:
            visit(previous)
        visiting.remove(row.name)
        visited.add(row.name)
        ordered.append(row)

    for row in rows:
        visit(row)
    return ordered


def get_comp_off_summary(employee, company, as_of_date=None, for_update=False):
    as_of_date = getdate(as_of_date or today())
    rows = frappe.db.get_values(
        "Comp Off Ledger Entry",
        filters={"employee": employee, "company": company},
        fieldname=["name", "transaction_type", "comp_off_days", "expiry_date", "work_date", "against_entry", "reference_doctype", "reference_name"],
        order_by="work_date asc, creation asc",
        as_dict=True,
        for_update=for_update,
    )
    rows = _comp_off_ledger_order(rows)
    credits = {r.name: frappe._dict(name=r.name, balance=flt(r.comp_off_days),
                                   expiry_date=r.expiry_date, work_date=r.work_date)
               for r in rows if getdate(r.work_date) <= as_of_date and (r.transaction_type == "Earned"
               or (r.transaction_type == "Manual Adjustment" and not r.against_entry))}
    consumed = {}
    pending = set(employee_gateway.get_all("Leave Application", filters={"employee": employee,
        "company": company, "use_comp_off": 1, "status": "Pending Approval"}, pluck="name"))
    reservations = {r.name for r in rows if r.transaction_type == "Used" and
        (getdate(r.work_date) > as_of_date or
         (r.reference_doctype == "Leave Application" and r.reference_name in pending))}
    earned = sum(r.balance for r in credits.values())
    used = expired = cancelled = reserved = 0
    for row in rows:
        days = flt(row.comp_off_days, 2)
        if row.transaction_type in {"Used", "Cancelled", "Expired"}:
            if row.against_entry and row.against_entry not in credits:
                continue
            if row.transaction_type == "Used":
                if row.name in reservations:
                    reserved += days
                else:
                    used += days
            elif row.transaction_type == "Cancelled":
                cancelled += days
            else:
                if getdate(row.work_date) >= as_of_date:
                    continue
                expired += days
            candidates = ([credits[row.against_entry]] if row.against_entry in credits else
                          sorted(credits.values(), key=comp_off_credit_order))
            consumed[row.name] = []
            for credit in candidates:
                if getdate(credit.work_date) > getdate(row.work_date):
                    continue
                if row.transaction_type == "Used" and credit.expiry_date and getdate(credit.expiry_date) < getdate(row.work_date):
                    continue
                portion = min(max(credit.balance, 0), days)
                credit.balance -= portion
                days -= portion
                consumed[row.name].append((credit.name, portion))
                if days <= 0:
                    break
        elif row.transaction_type == "Manual Adjustment" and row.against_entry:
            for credit_name, portion in consumed.get(row.against_entry, []):
                restored = min(portion, days)
                credits[credit_name].balance += restored
                days -= restored
                original = next((r for r in rows if r.name == row.against_entry), None)
                if original and original.name in reservations:
                    reserved -= restored
                else:
                    used -= restored
    for credit in credits.values():
        if credit.expiry_date and getdate(credit.expiry_date) < as_of_date:
            expired += max(credit.balance, 0)
            credit.balance = 0
    return frappe._dict(
        earned=earned,
        used=used,
        expired=expired,
        cancelled=cancelled,
        reserved=reserved,
        balance=flt(sum(max(c.balance, 0) for c in credits.values()), 2),
        credits=list(credits.values()),
    )


def create_comp_off_ledger_entry(
    *,
    employee,
    company,
    posting_date,
    work_date,
    transaction_type,
    comp_off_days,
    reference_doctype,
    reference_name,
    expiry_date=None,
    against_entry=None,
    remarks=None,
):
    return employee_gateway.get_doc(
        {
            "doctype": "Comp Off Ledger Entry",
            "employee": employee,
            "company": company,
            "posting_date": posting_date,
            "work_date": work_date,
            "transaction_type": transaction_type,
            "comp_off_days": comp_off_days,
            "expiry_date": expiry_date,
            "against_entry": against_entry,
            "reference_doctype": reference_doctype,
            "reference_name": reference_name,
            "remarks": remarks,
        }
    ).insert(ignore_permissions=True)


def comp_off_credit_order(credit):
    return (str(credit.expiry_date or "9999-12-31"), str(credit.work_date), credit.name)


def consume_comp_off(employee, company, work_date, comp_off_days, reference_doctype, reference_name):
    if not math.isfinite(flt(comp_off_days)) or flt(comp_off_days, 2) <= 0:
        frappe.throw(_("Comp-off usage must be greater than zero."))
    employee_gateway.get_doc("Employee HRO", employee, for_update=True)
    summary = get_comp_off_summary(employee, company, work_date, for_update=True)
    if flt(summary.balance, 2) < flt(comp_off_days, 2):
        frappe.throw(_("Insufficient comp-off balance. Available: {0}.").format(summary.balance))
    remaining = flt(comp_off_days, 2)
    entries = []
    for credit in sorted(summary.credits, key=comp_off_credit_order):
        portion = min(remaining, credit.balance)
        if portion <= 0:
            continue
        entries.append(create_comp_off_ledger_entry(
            employee=employee, company=company, posting_date=today(), work_date=work_date,
            transaction_type="Used", comp_off_days=portion, against_entry=credit.name,
            reference_doctype=reference_doctype, reference_name=reference_name,
            remarks="Comp-off used through approved leave application.",
        ))
        remaining -= portion
        if remaining <= 0:
            break
    return entries


def restore_comp_off_usage(employee, company, work_date, reference_doctype, reference_name):
    employee_gateway.get_doc("Employee HRO", employee, for_update=True)
    used = employee_gateway.get_all(
        "Comp Off Ledger Entry",
        filters={
            "employee": employee,
            "company": company,
            "transaction_type": "Used",
            "reference_doctype": reference_doctype,
            "reference_name": reference_name,
        },
        fields=["name", "comp_off_days", "work_date"],
        limit_page_length=0,
    )
    restored = []
    for row in used:
        if employee_gateway.exists("Comp Off Ledger Entry", {"transaction_type": "Manual Adjustment", "against_entry": row.name}):
            continue
        restored.append(
            create_comp_off_ledger_entry(
                employee=employee,
                company=company,
                posting_date=today(),
                work_date=max(getdate(work_date), getdate(row.work_date)),
                transaction_type="Manual Adjustment",
                comp_off_days=row.comp_off_days,
                against_entry=row.name,
                reference_doctype=reference_doctype,
                reference_name=reference_name,
                remarks="Comp-off restored because leave application was cancelled.",
            )
        )
    return restored


def _detail_for_employee(payroll_entry, employee):
    rows = employee_gateway.get_all(
        "Payroll Employee Detail",
        filters={"parent": payroll_entry, "employee": employee},
        fields=["name"],
        limit_page_length=1,
    )
    if not rows:
        frappe.throw(_("Calculate Salary Days before generating Salary Slip."))
    return employee_gateway.get_doc("Payroll Employee Detail", rows[0].name)


def _copy_detail_to_slip(doc, detail):
    for fieldname in (
        "employee",
        "employee_name",
        "company",
        "department",
        "work_schedule",
        "work_schedule_assignment",
        "salary_structure_assignment",
        "payroll_start_date",
        "payroll_end_date",
        "employee_period_start_date",
        "employee_period_end_date",
        "calendar_days",
        "payroll_month_days",
        "scheduled_working_days",
        "weekly_off_days",
        "holiday_days",
        "present_days",
        "paid_leave_days",
        "leave_without_pay_days",
        "absent_days",
        "half_day_count",
        "comp_off_earned",
        "comp_off_used",
        "comp_off_expired",
        "comp_off_balance",
        "approved_weekly_off_holiday_work_days",
        "payable_days",
        "unpaid_days",
        "salary_proration_factor",
    ):
        doc.set(fieldname, detail.get(fieldname))
    doc.start_date = detail.payroll_start_date
    doc.end_date = detail.payroll_end_date
    doc.payroll_employee_detail = detail.name


def _eval_node(node, context):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in context:
        return context[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _eval_node(node.operand, context)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = _eval_node(node.left, context)
        right = _eval_node(node.right, context)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == 0:
            frappe.throw(_("Salary formula cannot divide by zero."))
        return left / right
    frappe.throw(_("Only numbers, known salary variables, and + - * / are allowed in salary formulas."))


@payroll_preview_reads.cached
def _holiday_dates(holiday_list, start_date, end_date):
    if not holiday_list:
        return set()
    rows = employee_gateway.get_all(
        "Holiday",
        filters={
            "parent": holiday_list,
            "holiday_date": ["between", [start_date, end_date]],
            "holiday_type": ["!=", "Optional"],
        },
        pluck="holiday_date",
        limit_page_length=0,
    )
    return {getdate(row) for row in rows}


def _schedule_map(schedule):
    rows = {}
    for row in schedule.schedule_days:
        rows[(row.cycle_week_number, row.day_of_week)] = bool(row.is_working_day)
    return rows


def _is_working_day(day: date, schedule_map, assignment_start, cycle_length_weeks):
    cycle_length = max(cycle_length_weeks or 1, 1)
    elapsed_weeks = max((day - getdate(assignment_start)).days, 0) // 7
    cycle_week = elapsed_weeks % cycle_length + 1
    return bool(schedule_map.get((cycle_week, day.strftime("%A")), False))


def _scheduled_working_days(
    start_date, end_date, schedule_map, assignment_start, cycle_length_weeks, holidays, employee=None
):
    from sr_hrms.services.schedule_exceptions import effective_day
    return sum(
        1
        for day in iter_dates(start_date, end_date)
        if day not in holidays and (effective_day(employee, day, frappe._dict(is_working_day=
            _is_working_day(day, schedule_map, assignment_start, cycle_length_weeks))).is_working_day
            if employee else _is_working_day(day, schedule_map, assignment_start, cycle_length_weeks))
    )


def _company_employment(employee, company, period_start, period_end):
    current = employee_gateway.get_value(
        "Employee HRO",
        employee,
        [
            "company",
            "department",
            "current_company_joining_date",
            "original_joining_date",
            "last_working_date",
        ],
        as_dict=True,
    )
    if current and current.company == company:
        company_start = current.current_company_joining_date or current.original_joining_date
        company_end = current.last_working_date or period_end
        if (not company_start or getdate(company_start) <= period_end) and getdate(
            company_end
        ) >= period_start:
            return frappe._dict(
                from_date=company_start or period_start,
                to_date=company_end,
                department=current.department,
                is_historical=0,
            )
    history = employee_gateway.get_all(
        "Employee Company History HRO",
        filters={
            "parent": employee,
            "company": company,
            "from_date": ["<=", period_end],
            "to_date": [">=", period_start],
        },
        fields=["from_date", "to_date", "department"],
        order_by="from_date desc",
        limit_page_length=1,
    )
    if not history:
        return None
    return frappe._dict(
        from_date=history[0].from_date,
        to_date=history[0].to_date,
        department=history[0].department,
        is_historical=1,
    )


def _present_fraction(attendance_status):
    if attendance_status in PAYABLE_ATTENDANCE_STATUSES:
        return 1
    if attendance_status == "Half Day":
        return 0.5
    return 0


@payroll_preview_reads.cached
def _attendance_map(employee, start_date, end_date):
    rows = employee_gateway.get_all(
        "Attendance",
        filters={"employee": employee, "attendance_date": ["between", [start_date, end_date]]},
        fields=["attendance_date", "attendance_status"],
        limit_page_length=0,
    )
    return {str(row.attendance_date): row.attendance_status for row in rows}


@payroll_preview_reads.cached
def _leave_map(employee, start_date, end_date):
    if frappe.db.exists('Short Leave Request', {'employee': employee, 'status': 'Pending Approval',
            'attendance_date': ['between', [start_date, end_date]]}):
        frappe.throw('Review pending short leave before generating payroll.')
    rows = employee_gateway.get_all(
        "Leave Application",
        filters={
            "employee": employee,
            "status": "Approved",
            "from_date": ["<=", end_date],
            "to_date": [">=", start_date],
        },
        fields=["name", "leave_type", "from_date", "to_date", "half_day", "half_day_date", "use_comp_off", "chargeable_dates", "paid_unpaid_split"],
        limit_page_length=0,
    )
    leave_map = {}
    for row in rows:
        is_lwp = employee_gateway.get_value("Leave Type", row.leave_type, "is_leave_without_pay")
        overlap_start = max(getdate(row.from_date), getdate(start_date))
        overlap_end = min(getdate(row.to_date), getdate(end_date))
        for day in iter_dates(overlap_start, overlap_end):
            from sr_hrms.services.leave import leave_applies_on
            if not leave_applies_on(row, day):
                continue
            key = str(day)
            leave_map.setdefault(key, frappe._dict(paid=0, lwp=0, comp_off=0))
            fraction = 0.5 if row.half_day and row.half_day_date and getdate(row.half_day_date) == day else 1
            split = json.loads(row.paid_unpaid_split or '{}').get(key)
            if split is not None:
                leave_map[key].weekly_off = flt(leave_map[key].get('weekly_off')) + flt(split.get('weekly_off'))
                leave_map[key].paid += flt(split['paid'])
                leave_map[key].lwp += flt(split['unpaid'])
            elif is_lwp:
                leave_map[key].lwp += fraction
            else:
                leave_map[key].paid += fraction
            if row.use_comp_off:
                leave_map[key].comp_off += fraction
    from sr_hrms.services.short_leave import active_rows
    for row in active_rows(employee, start_date, end_date):
        key = str(row.attendance_date)
        if key in leave_map:
            frappe.throw('Overlapping approved leave and short leave require review.')
        leave_map[key] = frappe._dict(paid=flt(row.paid_days), lwp=flt(row.unpaid_days), comp_off=0)
    return leave_map
