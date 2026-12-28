"""Short-lived reads for a single authorized Payroll Center preview page.

No cache is shared with another request, another site, or a payroll action.
"""
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps

import frappe
from frappe.utils import getdate

_current = ContextVar("payroll_preview_reads", default=None)


def current():
    scope = _current.get()
    if scope is not None and scope.identity == (frappe.local.site, frappe.session.user):
        return scope


@contextmanager
def page(company, employees, start, end):
    scope = frappe._dict(identity=(frappe.local.site, frappe.session.user), company=company,
                         employees=set(employees), start=start, end=end, cache={},
                         exceptions=defaultdict(list), assignments=defaultdict(list),
                         schedules=defaultdict(list))
    if employees:
        for row in frappe.get_all("Work Schedule Exception", filters={
                "employee": ["in", employees], "attendance_date": ["between", [start, end]],
                "status": "Active"}, fields=["employee", "attendance_date", "day_type",
                                            "shift_type", "expected_working_hours"]):
            scope.exceptions[row.employee, getdate(row.attendance_date)].append(row)
        filters = dict(company=company, employee=["in", employees], from_date=["<=", end])
        for dt, field, status, target in (
            ("Salary Structure Assignment", "salary_structure", ["in", ["Active", "Approved"]], scope.assignments),
            ("Work Schedule Assignment", "work_schedule", "Active", scope.schedules),
        ):
            for row in frappe.get_all(dt, filters=dict(filters, status=status),
                                      fields=["employee", "from_date", "to_date", field, "custom_sr_archived"]):
                target[row.employee].append(row)
    token = _current.set(scope)
    try:
        yield
    finally:
        _current.reset(token)


def cached(fn):
    """Memoize only pure lookups with scalar arguments during page assembly."""
    @wraps(fn)
    def lookup(*args, **kwargs):
        scope = current()
        if scope is None:
            return fn(*args, **kwargs)
        key = (fn, args, tuple(sorted(kwargs.items())))
        if key not in scope.cache:
            scope.cache[key] = deepcopy(fn(*args, **kwargs))
        return deepcopy(scope.cache[key])
    return lookup
