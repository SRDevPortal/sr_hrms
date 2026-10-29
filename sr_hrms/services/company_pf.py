"""The application's Company Rule: one 12% deduction on monthly Basic + HRA."""
import re

from frappe.utils import flt


def is_hra(component):
    # Match whole labels, not unrelated abbreviations such as PHRASE.
    return bool(re.search(r'\bhra\b|\bhouse rent allowance\b',
                          f"{component.get('abbr') or ''} {component.get('component_name') or ''}", re.I))


def monthly_pf(context):
    return flt((flt(context.get('basic')) + flt(context.get('hra'))) * 0.12, 2)
