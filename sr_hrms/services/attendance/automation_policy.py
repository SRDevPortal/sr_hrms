"""Explicit opt-ins; dormant defaults never change a site's policy identity."""
import math
import frappe
from frappe.utils import flt

FIELDS = ('attendance_mode auto_short_leave auto_shortage_basis auto_grace_treatment '
          'auto_include_midday auto_min_work_hours auto_missing_punch auto_no_punch '
          'auto_wait_minutes auto_finalize_at auto_late_sync attendance_hr_controls attendance_hr_actions '
          'attendance_hr_short_approval attendance_time_based_marking attendance_allow_status_override').split()
ACTIONS = {'Present', 'Half Day', 'Absent', 'Calculate from times', 'Short Leave',
           'Approve suggestion', 'Return to automatic'}


def enabled(policy):
    return bool(policy and policy.get('attendance_mode') in ('Automatic with approval', 'Fully automatic'))


def options(policy):
    if not policy:
        return {}
    return {k: policy.get(k) for k in FIELDS} if enabled(policy) or policy.get('attendance_hr_controls') else {}


def validate(policy):
    if policy.get('attendance_time_based_marking') and (not enabled(policy) or not policy.get('attendance_hr_controls')):
        frappe.throw('Time-based marking requires automatic attendance and HR controls.')
    if policy.get('attendance_mode') not in (None, '', 'Existing flow', 'Automatic with approval', 'Fully automatic'):
        frappe.throw('Choose a valid Attendance Mode.')
    if enabled(policy):
        for key, choices in [('auto_shortage_basis', ('Working hours', 'Shift gaps')),
                             ('auto_finalize_at', ('Shift end', 'Punch window end')),
                             ('auto_grace_treatment', ('Whole gap', 'Excess beyond grace')),
                             ('auto_missing_punch', ('Needs Review', 'Absent')),
                             ('auto_no_punch', ('Needs Review', 'Absent')),
                             ('auto_late_sync', ('Recalculate open days', 'HR review'))]:
            if policy.get(key) not in choices: frappe.throw('Choose ' + key.replace('_', ' ') + '.')
        for key, maximum in [('auto_min_work_hours', 24), ('auto_wait_minutes', 1440)]:
            if not math.isfinite(flt(policy.get(key))) or not 0 <= flt(policy.get(key)) <= maximum:
                frappe.throw(key + ' is outside its allowed range.')
        if policy.get('auto_short_leave') and not policy.get('short_leave_enabled'):
            frappe.throw('Enable and configure Short Leave before automatic short-leave classification.')
        if policy.get('auto_include_midday') and not policy.get('sl_allow_midday'):
            frappe.throw('Enable paired midday short leave before including midday gaps.')
    if policy.get('attendance_hr_controls'):
        actions = (policy.get('attendance_hr_actions') or '').splitlines()
        if not actions or any(a.strip() not in ACTIONS for a in actions):
            frappe.throw('Choose valid HR attendance actions, one per line.')
        if 'Short Leave' in actions and not policy.get('short_leave_enabled'):
            frappe.throw('Enable Short Leave before offering the HR Short Leave action.')
        if policy.get('attendance_hr_short_approval') not in ('Configured approver', 'HR direct approval'):
            frappe.throw('Choose the HR short-leave approval workflow.')
