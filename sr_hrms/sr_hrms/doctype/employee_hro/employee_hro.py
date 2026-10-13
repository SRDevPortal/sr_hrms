from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

COMPANY_LINKS = {
    "department": "Department HRO",
    "designation": "Designation HRO",
    "work_location": "Work Location HRO",
    "employee_grade": "Employee Grade HRO",
    "employment_type": "Employment Type HRO",
}

HISTORY_FIELDS = (
    "company",
    "employee_code",
    "department",
    "designation",
    "work_location",
    "employee_grade",
    "employment_type",
    "reports_to",
    "confirmation_date",
    "probation_end_date",
    "contract_end_date",
    "from_date",
    "to_date",
    "transfer",
    "reason",
)

PRIVATE_FILE_FIELDS = ("image", "cancelled_cheque")
SECRET_FIELDS = (
    "bank_account_number",
    "pan_number",
    "aadhaar_number",
    "uan",
    "pf_member_id",
    "esic_ip_number",
)


class EmployeeHRO(Document):
    def before_validate(self):
        from sr_hrms.single_company import company
        if company():
            # The visible Joining Date is the single source for all calculations.
            self.original_joining_date = self.current_company_joining_date
        self.employee_code = (self.employee_code or "").strip().upper()
        for fieldname in ("first_name", "middle_name", "last_name", "preferred_name"):
            self.set(fieldname, " ".join((self.get(fieldname) or "").split()))
        self.full_name = " ".join(
            value for value in (self.first_name, self.middle_name, self.last_name) if value
        )

    def validate(self):
        if self.status != 'Pending Onboarding':
            required = ('date_of_birth', 'gender', 'department', 'designation',
                        'employment_type', 'original_joining_date', 'current_company_joining_date')
            missing = [self.meta.get_label(field) for field in required if not self.get(field)]
            if missing:
                frappe.throw(_('Complete employee details before activation: {0}').format(', '.join(missing)),
                             frappe.MandatoryError)
        from sr_hrms.services.employee_login import validate_employee_login
        validate_employee_login(self)
        if self.is_new() and self.company_history and not getattr(self.flags, "company_transfer", False):
            frappe.throw(_("Company HRO Employment History can only be created by a transfer."))
        self._prevent_direct_company_change()
        self._validate_employee_code()
        self._validate_user_link()
        self._validate_company_links()
        self._validate_reporting_manager()
        if self.manager:
            manager = frappe.db.get_value("Employee HRO", self.manager, ["company", "status"], as_dict=True)
            if self.manager == self.name or not manager or manager.company != self.company or manager.status not in {"Active", "On Leave"}:
                frappe.throw(_("Choose an active Manager from this company, other than this employee."))
        self._validate_dates()
        self._validate_child_rows()
        self._validate_indian_identifiers()
        self._set_masked_values()
        self._validate_private_files()
        self._validate_history_immutability()

    def on_update(self):
        from sr_hrms.services.employee_login import provision_employee_login
        provision_employee_login(self)
        from sr_hrms.services.people_notifications import employee_saved
        employee_saved(self)

    def onload(self):
        from sr_hrms.services.employee_login import load_created_login
        load_created_login(self)

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(
                _("Employees cannot be deleted. Set their status to Exited."),
                frappe.PermissionError,
            )

    def _prevent_direct_company_change(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or getattr(self.flags, "company_transfer", False):
            return
        if old_doc.company != self.company or old_doc.employee_code != self.employee_code:
            frappe.throw(_("Company HRO and Employee HRO Code can only be changed through an approved transfer."))

    def _validate_employee_code(self):
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_/-]{0,29}", self.employee_code or ""):
            frappe.throw(
                _(
                    "Employee HRO Code must be 1–30 characters using letters, digits, "
                    "hyphen, underscore, or slash."
                )
            )

        duplicate = frappe.db.exists(
            "Employee HRO",
            {
                "company": self.company,
                "employee_code": self.employee_code,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Employee HRO Code {0} already exists in {1}.").format(self.employee_code, self.company)
            )

    def _validate_user_link(self):
        if not self.user_id:
            return
        if frappe.db.get_value("User", self.user_id, "enabled") == 0:
            frappe.throw(_("The linked User is disabled."))
        duplicate = frappe.db.exists("Employee HRO", {"user_id": self.user_id, "name": ["!=", self.name or ""]})
        if duplicate:
            frappe.throw(_("This User is already linked to another Employee HRO."))

    def _validate_company_links(self):
        for fieldname, doctype in COMPANY_LINKS.items():
            value = self.get(fieldname)
            if not value:
                continue
            linked = frappe.db.get_value(doctype, value, ["company", "disabled"], as_dict=True)
            if not linked or linked.company != self.company:
                frappe.throw(
                    _("{0} must belong to company {1}.").format(self.meta.get_label(fieldname), self.company)
                )
            if linked.disabled:
                frappe.throw(_("{0} is disabled.").format(self.meta.get_label(fieldname)))

    def _validate_reporting_manager(self):
        if not self.reports_to:
            return
        if self.reports_to == self.name:
            frappe.throw(_("An Employee HRO cannot report to themselves."))

        manager = frappe.db.get_value(
            "Employee HRO", self.reports_to, ["company", "status", "reports_to"], as_dict=True
        )
        if not manager or manager.company != self.company:
            frappe.throw(_("Reporting Manager must belong to the same Company HRO."))
        if manager.status == "Exited":
            frappe.throw(_("Reporting Manager cannot be an exited Employee HRO."))

        visited = {self.name}
        current = self.reports_to
        while current:
            if current in visited:
                frappe.throw(_("The reporting structure contains a cycle."))
            visited.add(current)
            current = frappe.db.get_value("Employee HRO", current, "reports_to")

    def _validate_dates(self):
        self._ordered_dates("original_joining_date", "confirmation_date")
        self._ordered_dates("current_company_joining_date", "confirmation_date")
        self._ordered_dates("current_company_joining_date", "probation_end_date")
        self._ordered_dates("current_company_joining_date", "contract_end_date")
        self._ordered_dates("resignation_date", "last_working_date")
        self._ordered_dates("last_working_date", "relieving_date")

        if self.date_of_birth and getdate(self.date_of_birth) > getdate():
            frappe.throw(_("Date of Birth cannot be in the future."))
        if self.original_joining_date and self.date_of_birth:
            if getdate(self.original_joining_date) <= getdate(self.date_of_birth):
                frappe.throw(_("Joining Date must be after Date of Birth."))
        if self.status == "Exited" and not self.last_working_date:
            frappe.throw(_("Last Working Date is required when Employee HRO status is Exited."))

    def _ordered_dates(self, first, second):
        if self.get(first) and self.get(second) and getdate(self.get(first)) > getdate(self.get(second)):
            frappe.throw(
                _("{0} cannot be after {1}.").format(self.meta.get_label(first), self.meta.get_label(second))
            )

    def _validate_child_rows(self):
        primary_addresses = set()
        for row in self.addresses:
            if row.pin_code and not re.fullmatch(r"[0-9]{6}", row.pin_code):
                frappe.throw(_("Address row {0}: PIN Code must contain 6 digits.").format(row.idx))
            from sr_hrms.single_company import company
            if not company() and row.valid_from and row.valid_to and getdate(row.valid_from) > getdate(row.valid_to):
                frappe.throw(_("Address row {0}: Valid From cannot be after Valid To.").format(row.idx))
            if row.is_primary:
                if row.address_type in primary_addresses:
                    frappe.throw(_("Only one primary {0} address is allowed.").format(row.address_type))
                primary_addresses.add(row.address_type)

        if sum(1 for row in self.emergency_contacts if row.is_primary) > 1:
            frappe.throw(_("Only one primary Emergency Contact is allowed."))

        nomination_total = sum(row.nomination_percentage or 0 for row in self.dependants if row.is_nominee)
        if nomination_total > 100:
            frappe.throw(_("Total dependant nomination percentage cannot exceed 100%."))

        current_year = now_datetime().year
        for row in self.education:
            if row.from_year and row.to_year and row.from_year > row.to_year:
                frappe.throw(_("Education row {0}: From Year cannot exceed To Year.").format(row.idx))
            if row.to_year and row.to_year > current_year + 10:
                frappe.throw(_("Education row {0}: To Year is not reasonable.").format(row.idx))

        for row in self.previous_experience:
            if getdate(row.from_date) > getdate(row.to_date):
                frappe.throw(_("Experience row {0}: From Date cannot exceed To Date.").format(row.idx))

        old_doc = self.get_doc_before_save()
        old_documents = {row.name: row for row in old_doc.employee_documents} if old_doc else {}
        for row in self.employee_documents:
            if row.issue_date and row.expiry_date and getdate(row.issue_date) > getdate(row.expiry_date):
                frappe.throw(_("Document row {0}: Issue Date cannot exceed Expiry Date.").format(row.idx))
            old_row = old_documents.get(row.name)
            if row.verification_status == "Verified":
                if not old_row or old_row.verification_status != "Verified":
                    row.verified_by = frappe.session.user
                    row.verified_on = now_datetime()
                else:
                    row.verified_by = old_row.verified_by
                    row.verified_on = old_row.verified_on
            else:
                row.verified_by = None
                row.verified_on = None

    def _validate_indian_identifiers(self):
        patterns = {
            "pan_number": (r"[A-Z]{5}[0-9]{4}[A-Z]", _("PAN")),
            "aadhaar_number": (r"[2-9][0-9]{11}", _("Aadhaar")),
            "uan": (r"[0-9]{12}", _("UAN")),
            "pf_member_id": (r"[A-Z0-9/-]{5,30}", _("PF Member ID")),
            "esic_ip_number": (r"[0-9]{10,17}", _("ESIC IP Number")),
        }
        for fieldname, (pattern, label) in patterns.items():
            value = self._secret(fieldname)
            if value:
                value = re.sub(r"\s+", "", value).upper()
                if not re.fullmatch(pattern, value):
                    frappe.throw(_("{0} has an invalid format.").format(label))
                raw_value = self.get(fieldname)
                if raw_value and set(str(raw_value)) != {"*"}:
                    self.set(fieldname, value)

        if self.ifsc:
            self.ifsc = self.ifsc.replace(" ", "").upper()
            if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", self.ifsc):
                frappe.throw(_("IFSC has an invalid format."))

    def _secret(self, fieldname):
        value = self.get(fieldname)
        if value and set(str(value)) != {"*"}:
            return str(value)
        if self.is_new():
            return ""
        try:
            return self.get_password(fieldname, raise_exception=False) or ""
        except Exception:
            return ""

    def _set_masked_values(self):
        masks = {
            "bank_account_number": "bank_account_masked",
            "pan_number": "pan_masked",
            "aadhaar_number": "aadhaar_masked",
            "uan": "uan_masked",
            "pf_member_id": "pf_member_id_masked",
            "esic_ip_number": "esic_ip_number_masked",
        }
        for source, target in masks.items():
            value = self._secret(source)
            self.set(target, ("X" * max(len(value) - 4, 0) + value[-4:]) if value else "")

    def _validate_private_files(self):
        files = [self.get(fieldname) for fieldname in PRIVATE_FILE_FIELDS]
        files.extend(row.document for row in self.education if row.document)
        files.extend(row.document for row in self.previous_experience if row.document)
        files.extend(row.document_file for row in self.employee_documents if row.document_file)

        for file_url in filter(None, files):
            if str(file_url).startswith("/private/files/"):
                continue
            is_private = frappe.db.get_value("File", {"file_url": file_url}, "is_private")
            if not is_private:
                frappe.throw(
                    _("Employee HRO attachments must be uploaded as private files: {0}").format(file_url)
                )

    def _validate_history_immutability(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or getattr(self.flags, "company_transfer", False):
            return
        def values(row):
            return tuple(
                (getdate(row.get(field)) if row.get(field) else None)
                if row.meta.get_field(field).fieldtype == "Date"
                else row.get(field)
                for field in HISTORY_FIELDS
            )

        old_rows = [values(row) for row in old_doc.company_history]
        new_rows = [values(row) for row in self.company_history]
        if old_rows != new_rows:
            frappe.throw(_("Company HRO Employment History is immutable and can only be written by a transfer."))
