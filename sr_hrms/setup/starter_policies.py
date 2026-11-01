"""Company-scoped starter templates. Never activate or assign them implicitly."""
import json

import frappe
from frappe.utils import today, getdate, get_first_day, add_months
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.single_company import require_hr_settings, resolve_company

KEY = 'sr_hrms_starter_templates_v1'


def ensure_starter_templates(company):
    if not company:
        frappe.throw('Create your Company before preparing HR policy templates.')
    # Serialize bootstrap/retry so two requests cannot create duplicate templates.
    frappe.get_doc('Company', company, for_update=True)
    registry = json.loads(frappe.defaults.get_defaults_for(company).get(KEY) or '{}')
    current = getdate(today())
    starts = current if current.day == 1 else get_first_day(add_months(current, 1))

    def ensure(key, doctype, label_field, label, **values):
        saved = registry.get(key)
        if saved and frappe.db.exists(doctype, saved):
            if frappe.db.get_value(doctype, saved, 'company') != company:
                frappe.throw('Starter template company mismatch.')
            return saved
        # Labels are company-scoped; native Leave Type names must also be globally unique.
        label = f'{label} [{company}]'
        name = frappe.db.get_value(doctype, {'company': company, label_field: label}, 'name')
        if not name:
            doc = gateway.get_doc(dict(doctype=doctype, company=company, **{label_field: label}, **values))
            # Native HRMS masters can use prompt naming on a fresh site.
            # Supplying the display field does not satisfy Frappe's prompt
            # naming contract; leave all other naming strategies untouched.
            insert_options = {}
            if doc.meta.autoname == 'prompt':
                insert_options['set_name'] = label
            doc.insert(ignore_permissions=True, **insert_options)
            name = doc.name
        registry[key] = name
        return name

    attendance = ensure('attendance', 'Attendance Policy', 'policy_name', 'Starter - 8-hour attendance',
        minimum_hours_present=8, minimum_hours_half_day=4, full_day_work_percentage=100,
        missing_punch_action='Exception', checkin_pairing_method='First IN / Last OUT',
        late_entry_grace_minutes=15, early_exit_grace_minutes=15)
    shift = ensure('shift', 'Shift Type', 'shift_name', 'Starter - 09:00 to 17:00',
        start_time='09:00:00', end_time='17:00:00', attendance_policy=attendance)
    for length in (5, 6):
        ensure(f'schedule_{length}', 'Work Schedule', 'schedule_name', f'Starter - {length}-day week',
            schedule_type='Weekly', cycle_length_weeks=1, default_shift_type=shift,
            schedule_days=[dict(cycle_week_number=1, day_of_week=day,
                is_working_day=int(index < length), expected_working_hours=8 if index < length else 0,
                shift_type=shift if index < length else None)
                for index, day in enumerate(('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'))])
    leave_type = ensure('leave_type', 'Leave Type', 'leave_type_name', 'Starter - Earned Leave',
        allow_half_day=1, leave_category='Paid Leave')
    leave_policy = ensure('leave_policy', 'Leave Policy', 'policy_name', 'Starter - 18 days yearly',
        enable_monthly_accrual=1, accrual_start_date=starts,
        leave_policy_details=[dict(leave_type=leave_type, annual_allocation=18,
            monthly_credit_from_annual=1, carry_forward=1, encashable=0)])
    ensure('hr_policy', 'HR Policy Settings', 'policy_title', 'Starter - automatic weekly-off comp-off',
        effective_from=starts, leave_policy=leave_policy, unused_leave_policy='Carry Forward',
        attendance_benefit_workflow='Automatic Approval', comp_off_benefit='Comp-off leave',
        weekly_off_benefit='Comp-off leave', holiday_benefit='No benefit', eligible_weekly_offs=1,
        eligible_holidays=0, full_day_hours=8, half_day_hours=4,
        comp_off_expiry_mode='Calendar Months', comp_off_months=3)
    frappe.defaults.set_default(KEY, json.dumps(registry), parent=company)
    return registry


@frappe.whitelist(methods=['POST'])
def prepare():
    require_hr_settings()
    company = resolve_company(None)
    ensure_starter_templates(company)
    return overview()


@frappe.whitelist()
def overview():
    require_hr_settings()
    company = resolve_company(None)
    if not company:
        return dict(company=None, templates=[], complete=False)
    registry = json.loads(frappe.defaults.get_defaults_for(company).get(KEY) or '{}')
    definitions = [
        ('attendance','Attendance Policy','Attendance thresholds: 8 hours full day, 4 hours half day'),
        ('shift','Shift Type','Shift timing: 09:00 to 17:00'),
        ('schedule_5','Work Schedule','5-day schedule: Saturday and Sunday off'),
        ('schedule_6','Work Schedule','6-day schedule: Sunday off'),
        ('leave_type','Leave Type','Editable earned leave type'),
        ('leave_policy','Leave Policy','18 days per year, released monthly (1.5 days/month)'),
        ('hr_policy','HR Policy Settings','Review and activate company rules'),
    ]
    rows = []
    for key, doctype, description in definitions:
        name = registry.get(key)
        if name and frappe.db.get_value(doctype, name, 'company') == company:
            rows.append(dict(doctype=doctype, name=name, description=description,
                status=frappe.db.get_value(doctype, name, 'status') if doctype == 'HR Policy Settings' else None))
    return dict(company=company, templates=rows, complete=len(rows)==len(definitions))
