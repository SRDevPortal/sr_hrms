"""Standard HRMS Employee controller with the existing custom-form lifecycle.

Plain standard employees retain the upstream controller behaviour. Records
managed by the custom form carry custom_sr_status and receive its validations.
"""
from sr_hrms.single_company import can_manage_operational_document

import frappe
from hrms.overrides.employee_master import EmployeeMaster


STATUSES = {"Pending Onboarding": "Inactive", "Active": "Active",
            "On Leave": "Active", "Suspended": "Suspended", "Exited": "Left"}


class NativeEmployee(EmployeeMaster):
    def validate_for_enabled_user_id(self, enabled=...):
        # Newer ERPNext checks user existence directly and supplies no flag.
        if enabled is ...:
            return super().validate_for_enabled_user_id()
        from sr_hrms.services.employee_access import enabled as employee_owned_access
        from sr_hrms.services.employee_activation import independent_status
        if self.get('custom_sr_status') and (employee_owned_access() or independent_status()) and enabled is not None:
            return  # Employment status is independent of shared login activation.
        return super().validate_for_enabled_user_id(enabled)

    def before_validate(self):
        self.load_doc_before_save()
        old = self.get_doc_before_save()
        if old and old.get("custom_sr_status") and not self.get("custom_sr_status"):
            frappe.throw("The managed employee lifecycle cannot be cleared.")
        if not self.get("custom_sr_status"):
            return
        company = frappe.conf.get("hro_company") or self.company
        if not company or self.company != company:
            frappe.throw("Employee must belong to the configured company.", frappe.PermissionError)
        if old and old.company != company:
            frappe.throw("Employee is outside the configured company.", frappe.PermissionError)
        self.employee_number = (self.employee_number or "").strip().upper()
        from sr_hrms.services.employee_codes import validate_business_code
        validate_business_code(self.employee_number, self.custom_sr_status == 'Pending Onboarding',
                               old.employee_number if old else None, company=company)
        if old and not old.employee_number and self.employee_number:
            from sr_hrms.services.employee_codes import require_code_editor
            require_code_editor(company)
        if self.custom_sr_status not in STATUSES:
            frappe.throw("Select a valid employee status.")
        self.status = STATUSES[self.custom_sr_status]
        gender = self.get("custom_sr_gender")
        if gender and not frappe.db.exists("Gender", gender):
            frappe.throw("Resolve the Gender master mapping before saving: " + gender)
        self.gender = gender or None
        self.relieving_date = self.get("custom_sr_last_working_date")
        frappe.get_doc("Company", company, for_update=True)
        if self.employee_number and frappe.db.exists("Employee", {"company": company,
                "employee_number": self.employee_number, "name": ["!=", self.name or ""]}):
            frappe.throw("Employee code already exists in this company.")
        from sr_hrms.services.native_employee import get_contract, _provision_login
        from sr_hrms.services.native_employee_rules import validate_employee
        _, contract = get_contract()
        validate_employee(self, contract, old)
        if frappe.conf.get("sr_native_employee_backend"):
            from sr_hrms.services.employee_repository import EmployeeView
            from sr_hrms.services.employee_login import validate_employee_login
            validate_employee_login(EmployeeView(self))
        else:
            _provision_login(self, old.user_id if old else None)

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if self.get("custom_sr_status") == "Pending Onboarding" and self.status == "Inactive":
            # Only deferred onboarding details are exempt. Identity, company,
            # naming and child-table mandatory checks remain enforced.
            deferred = {"date_of_birth", "date_of_joining", "gender", "employee_number"}
            return [item for item in missing if item[0] not in deferred]
        return missing

    def on_update(self):
        if not self.get("custom_sr_status"):
            return super().on_update()
        from sr_hrms.single_company import _native_employee_login
        if frappe.conf.get("sr_native_employee_backend"):
            from sr_hrms.services.employee_repository import EmployeeView
            from sr_hrms.services.employee_login import provision_employee_login
            provision_employee_login(EmployeeView(self))
        token = _native_employee_login.set(self.user_id)
        try:
            result = super().on_update()
            if frappe.conf.get("sr_native_employee_backend"):
                from sr_hrms.services.people_notifications import employee_saved
                employee_saved(EmployeeView(self))
            from sr_hrms.services.employee_activation import invite_on_activation
            invite_on_activation(self)
            return result
        finally:
            _native_employee_login.reset(token)

    def update_user(self):
        from sr_hrms.services.employee_access import enabled
        from sr_hrms.services.employee_activation import independent_status
        if enabled() or (self.get('custom_sr_status') and independent_status()):
            return  # Shared User profile belongs to the system, not HRMS.
        if not (self.get("custom_sr_status") and frappe.conf.get("sr_native_employee_backend")):
            return super().update_user()
        # Preserve the app's existing role assignment. Upstream update_user
        # adds Employee, which HR is correctly forbidden to grant through User.
        user = frappe.get_doc("User", self.user_id)
        for key, value in (("birth_date", self.date_of_birth), ("gender", self.gender)):
            if value: user.set(key, value)
        if self.image and not user.user_image:
            user.user_image = self.image
        user.save(ignore_permissions=True)

    def update_user_permissions(self):
        from sr_hrms.services.employee_access import enabled
        if enabled():
            return  # HRMS ownership is enforced by its own permission policies.
        if (self.get('custom_sr_status') and self.user_id and
                {'HR HRO', 'Admin HRO'} & set(frappe.get_roles(self.user_id))):
            return  # Company-wide staff must not receive a self-only Employee restriction.
        return super().update_user_permissions()

    def onload(self):
        if frappe.conf.get("sr_native_employee_backend"):
            from sr_hrms.services.employee_login import load_created_login
            from sr_hrms.services.employee_repository import EmployeeView
            load_created_login(EmployeeView(self))

    def on_trash(self):
        if self.get("custom_sr_status") and not can_manage_operational_document(self):
            frappe.throw("Employees cannot be deleted. Set their status to Exited.", frappe.PermissionError)
        return super().on_trash()
