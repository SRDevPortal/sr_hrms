from __future__ import annotations
from pathlib import Path
from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from sr_hrms.access.policies import get_user_company

REQUEST_FIELDS = ("employee", "company", "requested_by", "change_category", "requested_change", "reason",
                  "request_field", "original_value", "proposed_value")
APPLY_FIELDS = {'Personal email': ('personal_email', 'Contact'),
                'Mobile number': ('cell_number', 'Contact'),
                'Preferred name': ('custom_sr_preferred_name', 'Personal Details')}


class EmployeeProfileChangeRequest(Document):
    def before_validate(self):
        if self.is_new():
            self.requested_by = frappe.session.user
            self.status = "Draft"
            for fieldname in (
                "reviewed_by",
                "reviewed_on",
                "review_notes",
                "applied_by",
                "applied_on",
                "applied_version",
            ):
                self.set(fieldname, None)
        if self.employee:
            self.company = employee_gateway.get_value("Employee HRO", self.employee, "company")

    def validate(self):
        self._validate_requester()
        self._validate_status_change()
        self._validate_immutability()
        self._validate_supporting_document()
        if self.get('request_field'):
            if self.request_field not in APPLY_FIELDS:
                frappe.throw(_('Select a supported profile field.'))
            field, category = APPLY_FIELDS[self.request_field]
            if self.change_category != category:
                frappe.throw(_('The selected field does not match the change category.'))
            if not (self.get('proposed_value') or '').strip():
                frappe.throw(_('Enter the proposed value.'))
            old = self.get_doc_before_save()
            if not old or old.status == 'Draft':
                self.original_value = frappe.db.get_value('Employee', self.employee, field) or ''

    def on_trash(self):
        from sr_hrms.services.record_lifecycle import deleting
        if deleting(self): return
        if not can_manage_operational_document(self):
            frappe.throw(_("Profile Change Requests cannot be deleted."), frappe.PermissionError)

    def _validate_requester(self):
        employee = employee_gateway.get_value("Employee HRO", self.employee, ["user_id", "company"], as_dict=True)
        if not employee:
            frappe.throw(_("Employee HRO does not exist."))
        if self.company != employee.company:
            frappe.throw(_("Request Company must match the Employee HRO's current Company."))

        if frappe.session.user == "Administrator":
            return
        if employee.user_id == frappe.session.user:
            return
        if "HR Manager HRO" in effective_roles() and get_user_company() == employee.company:
            return
        frappe.throw(_("You cannot create a request for this Employee HRO."), frappe.PermissionError)

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use a profile request workflow action to change Status."))

    def _validate_immutability(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or old_doc.status == "Draft":
            return
        if any(old_doc.get(field) != self.get(field) for field in REQUEST_FIELDS):
            frappe.throw(_("Request details cannot be changed after submission."))

    def _validate_supporting_document(self):
        # HR must be able to reject legacy requests whose evidence is missing.
        # Status transitions and reviewer permissions are checked separately.
        if self.status == 'Rejected':
            return
        if self.change_category == "Legal Identity" and not self.supporting_document:
            frappe.throw(_("A private supporting document is required for Legal Identity changes."))
        if not self.supporting_document:
            return
        files = frappe.get_all('File', filters={'file_url': self.supporting_document, 'is_private': 1},
                               pluck='name')
        for name in files:
            evidence = frappe.get_doc('File', name)
            if not frappe.has_permission('File', 'read', doc=evidence, user=self.requested_by):
                continue
            parent_type, parent_name = evidence.attached_to_doctype, evidence.attached_to_name
            associated = (
                (parent_type == 'Employee' and parent_name == self.employee)
                or (parent_type == self.doctype and parent_name == self.name)
                or (not parent_name and evidence.owner == self.requested_by)
                or (parent_type == 'Joining Application' and parent_name
                    and frappe.db.get_value('Joining Application', parent_name, 'employee') == self.employee)
            )
            if not associated or not str(evidence.file_url).startswith('/private/files/'):
                continue
            private_root = Path(frappe.get_site_path('private', 'files')).resolve()
            file_path = Path(evidence.get_full_path()).resolve()
            if file_path.is_relative_to(private_root) and file_path.is_file():
                return
        frappe.throw(_('Upload an existing private supporting file belonging to this employee or request.'))

    @frappe.whitelist(methods=["POST"])
    def submit_for_review(self):
        if self.status != "Draft":
            frappe.throw(_("Only Draft requests can be submitted."))
        if employee_gateway.exists(
            "Employee Transfer",
            {
                "employee": self.employee,
                "status": [
                    "in",
                    ["Pending Destination Approval", "Scheduled", "Execution Failed"],
                ],
            },
        ):
            frappe.throw(_("A pending Company Transfer blocks new profile change requests."))
        if frappe.session.user != "Administrator":
            employee_user = employee_gateway.get_value("Employee HRO", self.employee, "user_id")
            is_company_manager = "HR Manager HRO" in effective_roles() and get_user_company() == self.company
            if frappe.session.user != employee_user and not is_company_manager:
                frappe.throw(_("You cannot submit this request."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Pending Review"
        # Authorization is checked above while the document is still Draft.
        # Saving with the new status would otherwise make the employee-level
        # permission hook reject its own valid workflow transition.
        self.save(ignore_permissions=True)
        return self

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        self._require_company_manager()
        if self.status != "Pending Review":
            frappe.throw(_("Only requests pending review can be approved."))
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes or self.review_notes
        self.save()
        return self

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        self._require_company_manager()
        if self.status != "Pending Review":
            frappe.throw(_("Only requests pending review can be rejected."))
        if not (review_notes or self.review_notes):
            frappe.throw(_("Review Notes are required when rejecting a request."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes or self.review_notes
        self.save()
        return self

    @frappe.whitelist()
    def get_application_versions(self):
        self._require_company_manager()
        if self.status != "Approved":
            frappe.throw(_("Only approved requests can be marked Applied."))
        return employee_gateway.get_all(
            "Version",
            filters={"ref_doctype": employee_gateway.storage_doctype(), "docname": self.employee,
                     "creation": [">=", get_datetime(self.reviewed_on)]},
            pluck="name", order_by="creation desc", limit_page_length=100,
        )

    @frappe.whitelist()
    def get_application_version_details(self):
        names = self.get_application_versions()
        rows = frappe.get_all('Version', filters={'name': ['in', names]},
            fields=['name', 'creation', 'owner', 'data'], order_by='creation desc') if names else []
        # Display field labels only: sensitive before/after values stay in the
        # permission-controlled Employee history rather than the request dialog.
        meta = frappe.get_meta('Employee')
        for row in rows:
            changes = frappe.parse_json(row.pop('data') or '{}').get('changed', [])
            row['fields'] = ', '.join((meta.get_field(c[0]).label if meta.get_field(c[0]) else c[0]) for c in changes)
        return rows

    @frappe.whitelist(methods=['POST'])
    def apply_change(self):
        # Lock and reload the persisted request, not client-supplied approved
        # values. Concurrent retries cannot apply the same request twice.
        self.check_permission('read')
        frappe.db.sql('select name from `tabEmployee Profile Change Request` where name=%s for update', self.name)
        self.reload()
        self._require_company_manager()
        if self.status == 'Applied':
            return self
        if self.status != 'Approved' or self.get('request_field') not in APPLY_FIELDS:
            frappe.throw(_('Approve a structured profile change before applying it.'))
        field = APPLY_FIELDS[self.request_field][0]
        frappe.db.sql('select name from `tabEmployee` where name=%s for update', self.employee)
        employee = frappe.get_doc('Employee', self.employee)
        employee.check_permission('write')
        if employee.company != self.company:
            frappe.throw(_('The employee company changed. Review a new request.'))
        previous = employee.get(field) or ''
        if previous != (self.original_value or ''):
            frappe.throw(_('This employee field changed after the request was submitted. Review a new request; no data was overwritten.'))
        employee.set(field, self.proposed_value.strip())
        employee.save()
        version = frappe.get_doc(dict(doctype='Version', ref_doctype='Employee', docname=employee.name,
            data=frappe.as_json({'changed': [[field, previous, employee.get(field)]],
                                 'profile_change_request': self.name}))).insert(ignore_permissions=True)
        self.flags.workflow_action = True
        self.status = 'Applied'
        self.applied_version = version.name
        self.applied_by = frappe.session.user
        self.applied_on = now_datetime()
        self.save()
        return self

    @frappe.whitelist(methods=["POST"])
    def mark_applied(self, employee_version):
        self._require_company_manager()
        if self.status != "Approved":
            frappe.throw(_("Only approved requests can be marked Applied."))
        version = employee_gateway.get_value(
            "Version", employee_version, ["ref_doctype", "docname", "creation"], as_dict=True
        )
        if not version or version.ref_doctype != employee_gateway.storage_doctype() or version.docname != self.employee:
            frappe.throw(_("Applied Version must be a Version of this Employee HRO."))
        if self.reviewed_on and get_datetime(version.creation) < get_datetime(self.reviewed_on):
            frappe.throw(_("Applied Version must have been created after approval."))

        self.flags.workflow_action = True
        self.status = "Applied"
        self.applied_version = employee_version
        self.applied_by = frappe.session.user
        self.applied_on = now_datetime()
        self.save()
        return self

    def _require_company_manager(self):
        if frappe.session.user == "Administrator":
            return
        if "HR Manager HRO" not in effective_roles() or get_user_company() != self.company:
            frappe.throw(_("Company HR Manager HRO access is required."), frappe.PermissionError)
