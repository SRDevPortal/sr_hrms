from sr_hrms.single_company import can_manage_operational_document
import frappe
from sr_hrms.services import employee_gateway
import json
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime, today, flt

from sr_hrms.services.attendance.rules import (
    can_submit_employee_request,
    ensure_period_is_open,
    require_company_hr_manager,
    validate_attendance_date,
    validate_date_range,
    validate_employee_immutable,
    validate_private_file,
)
from sr_hrms.services.leave import (
    create_leave_ledger_entry,
    ensure_leave_period_open,
    get_active_allocation,
    get_leave_type,
    calculate_chargeable_dates,
    set_leave_employee_details,
    update_allocation_balance,
    validate_leave_links,
)
from sr_hrms.services.payroll import consume_comp_off, restore_comp_off_usage

FINAL_STATUSES = {"Rejected", "Cancelled"}
REQUEST_FIELDS = (
    "employee",
    "company",
    "leave_type",
    "from_date",
    "to_date",
    "half_day",
    "half_day_date",
    "reason",
    "supporting_document",
    "use_comp_off",
)


class Rules(Document):
    def before_validate(self):
        set_leave_employee_details(self)
        if self.is_new():
            self.requested_by = frappe.session.user
            self.status = "Draft"
            self.reviewed_by = None
            self.reviewed_on = None
            self.review_notes = None
            self.cancellation_reason = None
        old = self.get_doc_before_save()
        for field in ('custom_sr_policy_approver', 'custom_sr_policy_fallback',
                      'custom_sr_approval_policy', 'custom_sr_policy_self_approval'):
            if self.meta.has_field(field) and not self.flags.get('freeze_policy_routing'):
                self.set(field, old.get(field) if old else None)
        approving_split = (old and old.status == 'Pending Approval' and self.status == 'Approved'
                           and self.flags.get('saving_approved_leave_split'))
        if old and old.status != 'Draft' and not approving_split:
            self.paid_leave_days = old.paid_leave_days
            self.unpaid_leave_days = old.unpaid_leave_days
            self.paid_unpaid_split = old.paid_unpaid_split
        if old and old.status != "Draft":
            self.total_leave_days = old.total_leave_days
            self.chargeable_dates = old.chargeable_dates
        else:
            dates = calculate_chargeable_dates(self.employee, self.company, self.from_date, self.to_date,
                                               self.half_day, self.half_day_date)
            self.chargeable_dates = json.dumps(dates, sort_keys=True)
            self.total_leave_days = sum(dates.values())
            if self.leave_type:
                self._calculate_split()
        self.weekly_off_days = flt(sum(v.get('weekly_off', 0) for v in json.loads(self.paid_unpaid_split or '{}').values()), 2)

    def validate(self):
        employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
        if not self.use_comp_off:
            from sr_hrms.services.leave_settlement import assert_month_open
            assert_month_open(self.employee, self.leave_type, self.from_date, self.to_date)
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        validate_attendance_date(self.employee, self.from_date)
        validate_attendance_date(self.employee, self.to_date)
        if self.status not in ('Cancelled', 'Rejected'):
            from sr_hrms.services.short_leave import assert_no_overlap
            assert_no_overlap(self.employee, self.from_date, self.to_date)
        validate_leave_links(self)
        ensure_leave_period_open(self.company, self.from_date, self.to_date)
        ensure_period_is_open(self.company, self.from_date, self.to_date, employee=self.employee)
        if self.status not in ('Cancelled', 'Rejected'):
            if frappe.db.exists('Early Departure Request', {'employee': self.employee,
                    'attendance_date': ['between', [self.from_date, self.to_date]],
                    'status': ['in', ['Pending Approval', 'Approved']]}):
                frappe.throw('Resolve overlapping early departure requests before applying leave.')
        leave_type = get_leave_type(self.leave_type, self.company)
        if leave_type.leave_type_name in {"Party", "DH", "NH"}:
            frappe.throw(_("For Party/DH use Attendance Request so earned leave is not deducted. NH is managed through the Holiday HRO Calendar and holiday-work policy."))
        if self.half_day and not leave_type.allow_half_day:
            frappe.throw(_("Half day is not allowed for this Leave Type."))
        if leave_type.requires_attachment and not self.supporting_document:
            frappe.throw(_("A private supporting document is required for this Leave Type."))
        if self.supporting_document:
            validate_private_file(self.supporting_document)
        if leave_type.max_continuous_days and self.total_leave_days > leave_type.max_continuous_days:
            frappe.throw(
                _("This Leave Type allows a maximum of {0} continuous days.").format(
                    leave_type.max_continuous_days
                )
            )
        if self.use_comp_off and leave_type.is_leave_without_pay:
            frappe.throw(_("Comp-off cannot be used with Leave Without Pay."))
        self._validate_overlap()
        self._validate_status_change()
        self._validate_immutability()

    def on_trash(self):
        from sr_hrms.services.record_lifecycle import deleting
        if deleting(self): return
        if not can_manage_operational_document(self):
            frappe.throw(_("Leave Applications cannot be deleted."), frappe.PermissionError)

    def _validate_overlap(self):
        overlapping = employee_gateway.exists(
            "Leave Application",
            {
                "employee": self.employee,
                "status": ["in", ["Pending Approval", "Approved"]],
                "from_date": ["<=", self.to_date],
                "to_date": [">=", self.from_date],
                "name": ["!=", self.name or ""],
            },
        )
        if overlapping:
            frappe.throw(_("Leave Application overlaps with {0}.").format(overlapping))

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Leave Applications must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use the Leave Application workflow actions to change Status."))
        if old_doc and old_doc.status in FINAL_STATUSES and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Final Leave Applications cannot be edited."))

    def _validate_immutability(self):
        if getattr(self.flags, "workflow_action", False):
            return
        old_doc = self.get_doc_before_save()
        if not old_doc or old_doc.status == "Draft":
            return
        if any(old_doc.get(fieldname) != self.get(fieldname) for fieldname in REQUEST_FIELDS):
            frappe.throw(_("Leave request details cannot be changed after submission."))

    def _reload_for_action(self):
        # Serialize employee balance changes before locking individual requests.
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        self.flags.for_update = True
        self.reload()
        self.check_permission('read')

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        self._reload_for_action()
        if self.status != "Draft":
            frappe.throw(_("Only Draft leave applications can be submitted."))
        if not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot submit this employee's leave application."), frappe.PermissionError)
        self._check_paid_balance()
        from sr_hrms.services.policy_approvals import freeze_leave_routing
        freeze_leave_routing(self)
        self.flags.freeze_policy_routing = True
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        self.save(ignore_permissions=True)
        if self.use_comp_off:
            self._consume_comp_off_dates()

    def _consume_comp_off_dates(self):
        # Reserve each actual leave date; a multi-day request cannot spend expired credit.
        for day, amount in sorted(json.loads(self.chargeable_dates).items()):
            consume_comp_off(self.employee, self.company, day, amount, self.doctype, self.name)

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        self._reload_for_action()
        from sr_hrms.services.policy_approvals import require_leave_reviewer
        require_leave_reviewer(self)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval leave applications can be approved."))
        if not self.use_comp_off:
            employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
            from sr_hrms.services.leave_settlement import assert_month_open
            assert_month_open(self.employee, self.leave_type, self.from_date, self.to_date)
        leave_type = get_leave_type(self.leave_type, self.company)
        if leave_type.leave_type_name in {"Party", "DH", "NH"}:
            frappe.throw(_("For Party/DH use Attendance Request so earned leave is not deducted. NH is managed through the Holiday HRO Calendar and holiday-work policy."))
        allocation = None
        self._calculate_split()
        if not leave_type.is_leave_without_pay and not self.use_comp_off:
            allocation = self._reserve_paid_leave()
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        # Only this authorized approval save may persist a recalculated split.
        # Calculation itself grants no lasting permission on a reused object.
        self.flags.saving_approved_leave_split = True
        try:
            self.save(ignore_permissions=True)
        finally:
            self.flags.pop('saving_approved_leave_split', None)
        if allocation and self.paid_leave_days:
            from sr_hrms.services.rotational_off import is_rotation
            charges = [(day,v['paid']) for day,v in json.loads(self.paid_unpaid_split).items() if v['paid']] if is_rotation(self) else [(today(),self.paid_leave_days)]
            for posting_day, paid_amount in charges:
                create_leave_ledger_entry(
                employee=self.employee,
                company=self.company,
                leave_type=self.leave_type,
                posting_date=posting_day,
                transaction_type="Application",
                leaves=-paid_amount,
                reference_doctype=self.doctype,
                reference_name=self.name,
                allocation=allocation.name,
                remarks="Leave application approved",
            )
        if self.use_comp_off:
            if not employee_gateway.exists("Comp Off Ledger Entry", {"reference_doctype": self.doctype,
                    "reference_name": self.name, "transaction_type": "Used"}):
                self._consume_comp_off_dates()
        self._enqueue_attendance_recalculation()

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        self._reload_for_action()
        from sr_hrms.services.policy_approvals import require_leave_reviewer
        require_leave_reviewer(self)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval leave applications can be rejected."))
        if not (review_notes or '').strip():
            frappe.throw(_("Review Notes are required when rejecting leave."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)
        if self.use_comp_off:
            restore_comp_off_usage(self.employee, self.company, self.from_date, self.doctype, self.name)

    @frappe.whitelist(methods=["POST"])
    def cancel_application(self, reason=None):
        self._reload_for_action()
        if not self.use_comp_off:
            employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
            from sr_hrms.services.leave_settlement import assert_month_open
            assert_month_open(self.employee, self.leave_type, self.from_date, self.to_date)
        if self.status == "Approved":
            require_company_hr_manager(self.company)
            if not (reason or '').strip():
                frappe.throw(_("Cancellation Reason is required."))
            albranch = employee_gateway.get_value(
                "Leave Ledger Entry",
                {"reference_doctype": self.doctype, "reference_name": self.name, "transaction_category": "Application"},
                "allocation",
            )
            allocation = employee_gateway.get_doc("Leave Allocation", albranch) if albranch else None
            if allocation:
                paid_days = self.paid_leave_days if self.paid_unpaid_split else self.total_leave_days
                updated = update_allocation_balance(allocation.name, -paid_days)
                create_leave_ledger_entry(
                    employee=self.employee,
                    company=self.company,
                    leave_type=self.leave_type,
                    posting_date=today(),
                    transaction_type="Cancellation",
                    leaves=paid_days,
                    reference_doctype=self.doctype,
                    reference_name=self.name,
                    allocation=updated.name,
                    remarks=reason,
                )
            if self.use_comp_off:
                restore_comp_off_usage(self.employee, self.company, self.from_date, self.doctype, self.name)
        elif self.status not in {"Draft", "Pending Approval"}:
            frappe.throw(_("This Leave Application cannot be cancelled."))
        elif not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot cancel this employee's leave application."), frappe.PermissionError)
        if self.use_comp_off and self.status == "Pending Approval":
            restore_comp_off_usage(self.employee, self.company, self.from_date, self.doctype, self.name)
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self.cancellation_reason = reason
        self.save(ignore_permissions=True)
        self._enqueue_attendance_recalculation()

    def _calculate_split(self):
        from sr_hrms.services.rotational_off import calculate
        rotational = calculate(self, json.loads(self.chargeable_dates or '{}'))
        if rotational is not None:
            self.paid_leave_days = flt(sum(v['paid'] for v in rotational.values()), 2)
            self.unpaid_leave_days = flt(sum(v['unpaid'] for v in rotational.values()), 2)
            self.weekly_off_days = flt(sum(v['weekly_off'] for v in rotational.values()), 2)
            self.paid_unpaid_split = json.dumps(rotational, sort_keys=True)
            return
        leave_type = get_leave_type(self.leave_type, self.company)
        allocation = get_active_allocation(self.employee, self.leave_type, self.from_date, self.to_date)
        balance = 0 if leave_type.is_leave_without_pay else self.total_leave_days
        split = {}
        for day, amount in sorted(json.loads(self.chargeable_dates or '{}').items()):
            paid = min(balance, amount)
            split[day] = dict(paid=paid, unpaid=flt(amount-paid, 2))
            balance = flt(balance-paid, 2)
        self.paid_leave_days = flt(sum(v['paid'] for v in split.values()), 2)
        self.unpaid_leave_days = flt(sum(v['unpaid'] for v in split.values()), 2)
        self.paid_unpaid_split = json.dumps(split, sort_keys=True)

    def _check_paid_balance(self):
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        self._calculate_split()
        from sr_hrms.services.rotational_off import is_rotation
        if is_rotation(self):
            return  # Excess becomes unpaid, without spending another request's reservation.
        kind = get_leave_type(self.leave_type, self.company)
        if self.use_comp_off or kind.is_leave_without_pay:
            return
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        available = self._available_paid_balance()
        if self.total_leave_days > available:
            frappe.throw(_('Only {0} paid day(s) available. Apply separately for unpaid leave for the remaining days.').format(available))

    def _available_paid_balance(self):
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        allocation = get_active_allocation(self.employee, self.leave_type, self.from_date, self.to_date)
        if not allocation:
            return 0
        allocation = employee_gateway.get_doc('Leave Allocation', allocation.name, for_update=True)
        bounds = employee_gateway.get_value('Leave Allocation', allocation.name, ['from_date','to_date'], as_dict=True)
        pending = frappe.db.sql('''select total_leave_days, paid_leave_days, paid_unpaid_split
            from `tabLeave Application` where employee=%s and leave_type=%s
            and status='Pending Approval' and use_comp_off=0 and name!=%s
            and from_date<=%s and to_date>=%s for update''',
            (self.employee,self.leave_type,self.name or '',bounds.to_date,bounds.from_date),as_dict=True)
        return max(0, flt(allocation.balance_leaves)-sum(flt(r.paid_leave_days if r.paid_unpaid_split else r.total_leave_days) for r in pending))

    def _reserve_paid_leave(self):
        self._check_paid_balance()
        if not self.paid_leave_days:
            return None
        allocation = get_active_allocation(self.employee, self.leave_type, self.from_date, self.to_date)
        if not allocation:
            frappe.throw(_('No active Leave Allocation covers this leave period. Ask HR HRO to complete leave setup.'))
        return update_allocation_balance(allocation.name, self.paid_leave_days)

    def _enqueue_attendance_recalculation(self):
        if getdate(self.from_date) > getdate(today()):
            return
        if not employee_gateway.exists(
            "Work Schedule Assignment",
            {"employee": self.employee, "company": self.company, "status": "Active"},
        ):
            return
        frappe.enqueue(
            "sr_hrms.services.attendance.processor.run_attendance_processing",
            company=self.company,
            from_date=self.from_date,
            to_date=min(getdate(self.to_date), getdate(today())),
            employee=self.employee,
            trigger_type="Recalculation",
            queue="short",
            enqueue_after_commit=True,
            job_id=f"leave-attendance::{self.name}::{self.status}",
            deduplicate=True,
        )
