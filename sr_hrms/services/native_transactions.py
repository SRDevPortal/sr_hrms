"""Standard HRMS storage with the application's established business workflows.

Managed documents use the existing reviewed calculators and approval actions.
Unmanaged documents keep the upstream controller. In particular we must not run
both leave-credit engines, both attendance processors, or create GL entries as a
side effect of the custom payroll's review buttons.
"""
import importlib
import json
from copy import deepcopy
from pathlib import Path

import frappe
from frappe.model.document import Document
from frappe.utils import flt, getdate, today

CONFIG = json.loads((Path(__file__).parents[1] / 'setup/contracts/native_transactions.json').read_text())
MARKERS = {
    'Attendance': ('attendance_status', 'processing_log'),
    'Attendance Request': ('request_type', 'request_reason'),
    'Employee Separation': ('last_working_date',),
    'Leave Allocation': ('allocated_leaves', 'leave_period'),
    'Leave Application': ('reason', 'chargeable_dates'),
    'Leave Ledger Entry': ('transaction_category', 'reference_doctype'),
    'Leave Policy Assignment': ('from_date',),
    'Payroll Entry': ('payroll_type', 'payroll_period', 'attendance_period'),
    'Additional Salary': ('input_type', 'reason'),
    'Salary Structure Assignment': ('monthly_gross', 'base_salary'),
    'Salary Structure': ('structure_name',),
    'Salary Slip': ('salary_assignment', 'attendance_period'),
}


def canonical(doc):
    """Populate native fields without changing approved calculation evidence."""
    dt = doc.doctype
    if doc.meta.has_field('currency') and doc.company:
        doc.currency = doc.currency or frappe.get_cached_value('Company', doc.company, 'default_currency')
    if doc.meta.has_field('exchange_rate'):
        doc.exchange_rate = doc.exchange_rate or 1
    if doc.meta.has_field('naming_series') and not doc.naming_series:
        doc.naming_series = (doc.meta.get_field('naming_series').options or '').splitlines()[0]
    if dt == 'Attendance':
        doc.status = {'Present':'Present', 'Absent':'Absent', 'Half Day':'Half Day',
            'On Leave':'On Leave', 'Work From Home':'Work From Home'}.get(doc.attendance_status, 'Present')
        doc.shift = doc.shift_type
        for source, target in [('first_checkin','in_time'), ('last_checkout','out_time')]:
            doc.set(target, frappe.db.get_value('Employee Checkin', doc.get(source), 'time') if doc.get(source) else None)
    elif dt == 'Attendance Request':
        doc.reason = 'Work From Home' if doc.request_type == 'Work From Home' else 'On Duty'
        doc.explanation = doc.request_reason
    elif dt == 'Employee Separation':
        doc.boarding_begins_on = doc.last_working_date
    elif dt == 'Leave Allocation':
        doc.new_leaves_allocated = flt(doc.allocated_leaves) + flt(doc.earned_leaves)
        doc.total_leaves_allocated = doc.total_allocated_leaves
    elif dt == 'Leave Application':
        doc.description = doc.reason
        doc.posting_date = doc.posting_date or today()
    elif dt == 'Leave Ledger Entry':
        doc.transaction_type = doc.reference_doctype
        doc.transaction_name = doc.reference_name
        if doc.allocation and doc.transaction_category != 'Application':
            doc.transaction_type, doc.transaction_name = 'Leave Allocation', doc.allocation
        doc.from_date = doc.posting_date
        doc.to_date = frappe.db.get_value('Leave Allocation', doc.allocation, 'to_date') if doc.allocation else doc.posting_date
        if doc.transaction_category == 'Application' and doc.reference_doctype == 'Leave Application':
            dates = frappe.db.get_value('Leave Application', doc.reference_name, ['from_date','to_date'], as_dict=True)
            if dates: doc.from_date,doc.to_date = dates.from_date, dates.to_date
            if not doc.holiday_list:
                from sr_hrms.services.native_leave_ledger import calculation_calendar
                doc.holiday_list = calculation_calendar(frappe.get_doc('Leave Application',doc.reference_name))
        if doc.reference_doctype == 'Short Leave Request' and doc.allocation:
            # Signed allocation adjustments preserve native balances without HRMS
            # interpreting the fractional request as a full-day Leave Application.
            doc.transaction_type, doc.transaction_name = 'Leave Allocation', doc.allocation
        if doc.reference_doctype == 'Leave Application' and doc.allocation and doc.transaction_category == 'Application':
            from sr_hrms.services.rotational_off import is_rotation
            if is_rotation(frappe.get_doc('Leave Application',doc.reference_name)):
                # Native queries must consume only the paid portion of a mixed
                # weekly-off / paid / unpaid request, including fractional days.
                doc.transaction_type, doc.transaction_name = 'Leave Allocation', doc.allocation
                doc.from_date = doc.posting_date
                doc.to_date = frappe.db.get_value('Leave Allocation',doc.allocation,'to_date')
        doc.is_lwp = frappe.db.get_value('Leave Type', doc.leave_type, 'is_lwp') or 0
    elif dt == 'Leave Policy Assignment':
        doc.effective_from = doc.from_date
        # An open-ended assignment remains open-ended; allocations themselves
        # always have a finite leave-period window.
        doc.effective_to = doc.to_date or '9999-12-31'
    elif dt == 'Additional Salary':
        if doc.input_type == 'Quantity and Rate': doc.amount = flt(doc.quantity) * flt(doc.rate)
        doc.type = frappe.db.get_value('Salary Component', doc.salary_component, 'type')
    elif dt == 'Salary Structure Assignment':
        doc.base = doc.monthly_gross or doc.base_salary
    elif dt == 'Salary Structure':
        old = doc.get_doc_before_save()
        if old and old.is_active != doc.is_active and old.custom_sr_is_active == doc.custom_sr_is_active:
            doc.custom_sr_is_active = int(doc.is_active not in (0,'0','No',False))
        checked = doc.custom_sr_is_active
        if checked is None:checked = int(doc.is_active not in (0,'0','No',False))
        doc.is_active = 'Yes' if checked else 'No'
    elif dt == 'Salary Slip':
        doc.posting_date = doc.posting_date or today()
        doc.total_working_days = doc.get('total_days') or doc.get('calendar_days') or doc.total_working_days
        doc.payment_days = doc.get('payable_days') or 0
        doc.rounded_total = doc.net_pay
        doc.base_gross_pay = flt(doc.gross_pay) * doc.exchange_rate
        doc.base_net_pay = flt(doc.net_pay) * doc.exchange_rate
        doc.base_total_deduction = flt(doc.total_deduction) * doc.exchange_rate


def state(doc):
    dt, status = doc.doctype, doc.get('status')
    if doc.docstatus == 2: return 2
    if status in ('Cancelled', 'Reversed'): return 2 if not doc.is_new() and doc.docstatus == 1 else doc.docstatus
    if dt in ('Attendance', 'Leave Allocation', 'Leave Ledger Entry', 'Leave Policy Assignment', 'Salary Structure'): return 1
    if dt == 'Salary Structure Assignment': return 1 if status in ('Active','Approved','Retired') else 0
    if dt == 'Additional Salary': return 1 if status in ('Approved','Retired') else 0
    if dt in ('Leave Application', 'Attendance Request'): return 1 if status in ('Approved','Applied') else 0
    if dt == 'Salary Slip': return 1 if status == 'Submitted' else 0
    if dt == 'Payroll Entry': return 1 if status in ('Submitted','Paid/Locked') else 0
    # Exit clearance remains a draft until final completion.
    if dt == 'Employee Separation': return 1 if status == 'Completed' else 0
    return doc.docstatus


class ManagedWorkflow:
    def validate_update_after_submit(self):
        # Templates remain editable in this application's established flow.
        # Scope that permission to these rows, never the shared Salary Detail
        # metadata (which also protects submitted native Salary Slips).
        if not self.custom_sr_managed or self.doctype != 'Salary Structure':
            return super().validate_update_after_submit()
        originals = []
        try:
            for row in self.get_all_children():
                if row.doctype != 'Salary Detail':
                    continue
                originals.append((row, row.meta))
                row.meta = deepcopy(row.meta)
                for field in ('salary_component', 'component_type', 'rule_mode',
                              'amount', 'formula', 'depends_on_payment_days', 'is_taxable'):
                    if row.meta.has_field(field):
                        row.meta.get_field(field).allow_on_submit = 1
            return super().validate_update_after_submit()
        finally:
            for row, meta in originals:
                row.meta = meta

    def get_invalid_links(self, *args, **kwargs):
        invalid, cancelled = super().get_invalid_links(*args, **kwargs)
        if self.custom_sr_managed and self.doctype == 'Payroll Entry':
            # This is an audit reference to the cancelled original, equivalent
            # to native amended_from. All other link validation still applies.
            cancelled = [item for item in cancelled if item[0] != 'replaces_payroll_entry']
        return invalid, cancelled

    def __init__(self, *args, **kwargs):
        supplied = args[0] if args and isinstance(args[0],dict) else kwargs
        super().__init__(*args, **kwargs)
        creating = not self.get('creation')
        if creating and any(supplied.get(k) is not None for k in MARKERS.get(self.doctype, ())):
            self.custom_sr_managed = 1
        if creating and self.doctype == 'Attendance Request' and supplied.get('request_type') and not self.request_reason:
            self.request_reason = supplied.get('reason')
        if creating and self.doctype == 'Salary Structure' and 'is_active' in supplied and 'custom_sr_is_active' not in supplied:
            self.custom_sr_is_active = int(supplied['is_active'] not in (0,'0','No',False))
        if creating and self.get('custom_sr_managed') and self.doctype == 'Leave Application' and self.status in (None, '', 'Open'):
            # Permission checks precede before_validate; self-service drafts
            # must use the application's Draft state, not native Open.
            self.status = 'Draft'

    def insert(self, *args, **kwargs):
        if self.get('custom_sr_managed'):
            if self.doctype == 'Salary Structure Assignment':
                from sr_hrms.services.salary_setup import prepare_direct_save
                prepare_direct_save(self)
            canonical(self)
            self.docstatus = state(self)
        return super().insert(*args, **kwargs)

    def check_if_latest(self):
        if self.doctype == 'Leave Application' and self.get('custom_sr_managed') and self.get('employee'):
            # run_doc_method also calls this before entering the workflow. Keep
            # employee -> request ordering for concurrent balance reservations.
            frappe.get_doc('Employee', self.employee, for_update=True)
        return super().check_if_latest()

    def save(self, *args, **kwargs):
        try:
            return self._save_managed(*args, **kwargs)
        finally:
            if self.doctype == 'Leave Application' and self.get('custom_sr_managed'):
                # Workflow permissions apply to one save, never to later uses
                # of the same controller, including after a failed save.
                for flag in ('workflow_action', 'freeze_policy_routing',
                             'saving_approved_leave_split', 'split_calculated'):
                    self.flags.pop(flag, None)

    def _save_managed(self, *args, **kwargs):
        if self.doctype == 'Attendance' and self.custom_sr_managed and self.employee:
            # Lock before Frappe's check_if_latest locks the attendance row.
            frappe.get_doc('Employee', self.employee, for_update=True)
        if self.name and frappe.db.get_value(self.doctype, self.name, 'custom_sr_managed') and not self.custom_sr_managed:
            frappe.throw('The application workflow cannot be removed from an existing document.')
        if self.custom_sr_managed:
            if self.doctype == 'Salary Structure Assignment':
                from sr_hrms.services.salary_setup import prepare_direct_save
                prepare_direct_save(self)
            if self.doctype != 'Salary Structure':canonical(self)
            target = state(self)
            if self.docstatus == 1 and target == 0:
                # App workflows such as payroll withdrawal explicitly remove
                # draft slips; submitted records must be reversed, not reset.
                frappe.throw('Cancel the submitted document before creating its replacement.')
            self.docstatus = target
        return super().save(*args, **kwargs)


def _controller(doctype, spec):
    rules = getattr(importlib.import_module(spec['rules']), 'Rules')
    native = getattr(importlib.import_module(spec['module']), spec['class'])
    def event(name):
        def call(self, *args, **kwargs):
            if not self.custom_sr_managed:
                method = getattr(native, name, None)
                return method(self, *args, **kwargs) if method else None
            if name == 'autoname':
                self.name = frappe.generate_hash(length=10)
                return
            if name == 'before_update_after_submit':
                for step in ('before_validate', 'validate'):
                    method = getattr(rules, step, None)
                    if method: method(self)
                canonical(self)
                return
            if name == 'before_cancel':
                if self.get('status') not in ('Cancelled', 'Reversed'):
                    frappe.throw('Use the application workflow to reverse or cancel this record. Attendance corrections use Edit or Reprocess.')
                method = getattr(rules, 'validate', None)
                if method: method(self)
                if self.doctype == 'Leave Application' and self.flags.workflow_action:
                    # The workflow has posted signed reversals already. Keep
                    # those immutable audit links and reprocess dated attendance.
                    self.ignore_linked_doctypes = ('Leave Ledger Entry','Comp Off Ledger Entry','Attendance')
                if self.doctype == 'Salary Slip' and self.flags.payroll_reversal:
                    # The parent payroll reverses its slips first, then itself.
                    self.ignore_linked_doctypes = ('Payroll Entry','Payroll Employee Detail')
            method = rules.__dict__.get(name)
            if name == 'on_update_after_submit' and not method:
                method = rules.__dict__.get('on_update')
            result = method(self, *args, **kwargs) if method else None
            if name in ('before_validate','validate'):
                canonical(self)
                if self.is_new(): self.docstatus = state(self)
            return result
        return call
    lifecycle = ('autoname','before_insert','before_validate','validate','before_save','after_insert',
        'on_update','before_submit','on_submit','before_cancel','on_cancel','on_trash','after_delete',
        'before_update_after_submit','on_update_after_submit','onload')
    attrs = {name:event(name) for name in lifecycle}
    attrs['__module__'] = __name__
    return type('Native'+spec['class'], (ManagedWorkflow,rules,native), attrs)


for _doctype,_spec in CONFIG.items():
    globals()['Native'+_spec['class']] = _controller(_doctype,_spec)
