"""Optional exact half-day band; defaults retain legacy classification."""
from frappe.utils import flt


def classify_hours(policy, seconds, expected_hours=None, legacy_hours=None, off_day=False):
    hours = seconds / 3600
    maximum = flt(policy.get('maximum_half_day_hours')) if not off_day else 0
    percentage = flt(policy.get('full_day_work_percentage'))
    if percentage and flt(expected_hours) > 0:
        return ('Present' if seconds * 100 >= flt(expected_hours) * 3600 * percentage else 'Half Day'), False
    # Preserve historical display-hour rounding unless the new band is enabled.
    measured = hours if maximum or policy.get('duration_comparison') == 'Exact duration' or legacy_hours is None else legacy_hours
    if measured >= flt(policy.minimum_hours_present):
        return 'Present', False
    if measured < flt(policy.minimum_hours_half_day):
        return 'Absent', False
    if maximum and measured > maximum:
        treatment = policy.get('half_day_gap_treatment') or 'HR Review'
        return ('Half Day', True) if treatment == 'HR Review' else (treatment, False)
    return 'Half Day', False


REVIEW_REASON = 'Worked hours exceed the half-day maximum but are below full-day minimum. HR must review and explicitly resolve the attendance before payroll.'
