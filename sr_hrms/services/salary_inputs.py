"""Shared salary inputs for unsaved previews and persisted assignments."""
from frappe.utils import flt


def normalize_monthly_salary(assignment):
    assignment.salary_basis = assignment.get('salary_basis') or 'Monthly Gross'
    if assignment.salary_basis == 'Annual CTC':
        return
    gross = flt(assignment.get('monthly_gross'))
    if gross <= 0:
        gross = flt(assignment.get('base_salary'))
    assignment.monthly_gross = gross
    assignment.base_salary = gross
    # Existing company earning rules may reference annual_ctc. Preview must use
    # the same input as saving, never a stale hidden value from a previous basis.
    assignment.annual_ctc = gross * 12
