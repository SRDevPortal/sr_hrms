"""Read-only preview diagnostics; never change payroll inputs or company policy."""
from decimal import Decimal


def preview_warnings(assignment, lines, totals, template_active=True):
    warnings = []
    if template_active in (False, 0, '0', 'No'):
        warnings.append(dict(code='inactive_template', message=(
            'This salary template is inactive. This preview does not activate it; '
            'HR must review the template before using it for a new salary assignment.')))
    earnings = [line for line in lines if line.get('category') == 'Earning']
    if (assignment.get('salary_basis') != 'Monthly Gross' or not earnings
            or any(line.get('amount') is None for line in earnings)):
        return warnings
    agreed = Decimal(str(assignment.get('monthly_gross') or 0))
    actual = Decimal(str(totals.get('gross') or 0))
    # Allow the accumulated rounding of individual earning components.
    tolerance = max(Decimal('0.02'), Decimal('0.01') * len(earnings))
    if agreed > 0 and abs(agreed - actual) > tolerance:
        warnings.append(dict(code='gross_mismatch', message=(
            f'Monthly Gross entered is {agreed:,.2f}, but this template produces '
            f'{actual:,.2f} in earnings. Review the template earning amounts and '
            'formulas before assigning this salary.')))
    return warnings
