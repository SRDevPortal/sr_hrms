"""Validated compensation snapshots for employment letters (not payroll entries)."""
from decimal import Decimal, InvalidOperation
from html import escape
import re

import frappe

GROUPS = ('Earnings', 'Employee deductions', 'Employer contributions')


def normalize(value, strict=False):
    if not value:
        return None
    value = frappe.parse_json(value)
    if value is None:
        return None
    if not isinstance(value, dict):
        frappe.throw('Salary breakup must contain currency and component rows.')
    currency = str(value.get('currency') or 'INR').strip().upper()
    if not re.fullmatch('[A-Z]{3}', currency):
        frappe.throw('Use a three-letter currency code for the salary breakup.')
    source = value.get('rows', [])
    if not isinstance(source, list) or len(source) > 30:
        frappe.throw('Use up to 30 salary components.')
    rows, seen = [], set()
    totals = {group: Decimal('0') for group in GROUPS}
    recovered = Decimal('0')
    for row in source:
        if not isinstance(row, dict):
            frappe.throw('Invalid salary component.')
        label = str(row.get('label') or '').strip()
        group = row.get('group')
        if not label or len(label) > 100 or group not in GROUPS:
            frappe.throw('Each salary component needs a name and a valid category.')
        key = (group, label.casefold())
        if key in seen:
            frappe.throw('Duplicate salary component: ' + label)
        seen.add(key)
        try:
            amount = Decimal(str(row.get('monthly', '0')))
            if not amount.is_finite() or amount < 0 or amount > 100000000 or amount != amount.quantize(Decimal('.01')):
                raise ValueError()
        except (InvalidOperation, ValueError, TypeError):
            frappe.throw('Enter non-negative monthly amounts with at most two decimal places.')
        totals[group] += amount
        rows.append(dict(label=label, group=group, monthly=format(amount, '.2f'), annual=format(amount * 12, '.2f')))
        if row.get('is_recovery') == 1:
            if group != 'Employee deductions':
                frappe.throw('Cost recovery must be listed under deductions.')
            rows[-1]['is_recovery'] = 1
            recovered += amount
    gross, deductions, employer = (totals[group] for group in GROUPS)
    split = value.get('ctc_split') in (1, '1')
    if recovered > employer or (recovered and split):
        frappe.throw('Check the employer cost recovery amount.')
    if split:
        # In a CTC split the components already include the employer's contribution.
        gross -= employer
    if deductions > gross:
        frappe.throw('Employee deductions cannot exceed gross earnings.')
    if strict and gross <= 0:
        frappe.throw('Enter salary earnings before submitting this letter.')
    notes = str(value.get('notes') or '').strip()
    if len(notes) > 1500:
        frappe.throw('Keep salary notes within 1,500 characters.')
    amounts = dict(gross=gross, deductions=deductions, employer=employer, net=gross-deductions, ctc=gross+employer-recovered)
    return dict(currency=currency, rows=rows, notes=notes, **({"ctc_split": 1} if split else {}),
                totals={key: dict(monthly=format(amount, '.2f'), annual=format(amount*12, '.2f')) for key, amount in amounts.items()})


def resolve(values, template):
    # Explicit null disables the annexure; omitted values inherit template defaults.
    return normalize(values.get('salary_breakup') if 'salary_breakup' in values else template.get('salary_breakup'))


def validate_letter(salary, values):
    salary = normalize(salary, strict=True)
    if not salary:
        return
    for field, period in (('monthly_ctc', 'monthly'), ('annual_ctc', 'annual')):
        raw = str(values.get(field) or '').strip()
        if not raw:
            continue
        raw = re.sub(r'^(?:' + re.escape(salary['currency']) + r'|Rs\.?|₹)\s*', '', raw, flags=re.I).replace(',', '')
        try:
            amount = Decimal(raw)
            if not amount.is_finite() or amount != Decimal(salary['totals']['ctc'][period]):
                raise ValueError()
        except (InvalidOperation, ValueError):
            frappe.throw('Letter CTC must match the salary breakup. Correct ' + field.replace('_', ' ') + '.')


def markup(salary, employee_name):
    salary = normalize(salary)
    def amount(value):
        return format(Decimal(value), ',.2f')
    parts = ['<div class="eyebrow">SALARY ANNEXURE</div><h1>Salary breakup</h1>',
             '<div class="meta"><b>' + escape(employee_name) + '</b><span>Currency: ' + escape(salary['currency']) + ' | Annual amounts = monthly amounts × 12</span></div>',
             '<table class="salary-table"><thead><tr><th>Component</th><th>Monthly</th><th>Annual</th></tr></thead><tbody>']
    for group in GROUPS:
        rows = [row for row in salary['rows'] if row['group'] == group]
        if not rows:
            continue
        title = 'CTC allocation' if salary.get('ctc_split') and group == 'Earnings' else group
        parts.append('<tr class="salary-group"><th colspan="3">' + escape(title) + '</th></tr>')
        for row in rows:
            parts.append('<tr><td>' + escape(row['label']) + '</td><td>' + amount(row['monthly']) + '</td><td>' + amount(row['annual']) + '</td></tr>')
    parts.append('</tbody></table><table class="salary-table salary-totals"><tbody>')
    for key, label in [('gross', 'Gross earnings'), ('deductions', 'Employee deductions'), ('net', 'Indicative net pay'), ('employer', 'Employer contributions'), ('ctc', 'Cost to company (CTC)')]:
        if key == 'gross' and salary.get('ctc_split'):
            label = 'Gross after employer contributions'
        total = salary['totals'][key]
        parts.append('<tr><th>' + label + '</th><td>' + amount(total['monthly']) + '</td><td>' + amount(total['annual']) + '</td></tr>')
    if any(row.get('is_recovery') for row in salary['rows']):
        parts.append('</tbody></table><p class="salary-note">Employer cost recovery is included in deductions. CTC equals gross plus employer contributions less the recovered amount.</p>')
    else:
        parts.append('</tbody></table><p class="salary-note">Indicative net pay reflects only the deductions listed above. Actual payroll may vary with attendance, tax and applicable adjustments. Employer contributions are included in CTC, not deducted again from gross earnings.</p>')
    if salary['notes']:
        parts.append('<p class="salary-note">' + escape(salary['notes']).replace('\n', '<br>') + '</p>')
    parts.append('<div class="acceptance">This salary annexure forms part of the same employment letter and electronic acknowledgement.</div>')
    return ''.join(parts)
