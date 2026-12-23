"""Buopso deployment invariants and the three supported application roles.

The company key is deployment-owned, never selected from a request. Historical
multi-company fixtures run separately from tests of these deployment guards.
"""
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from contextvars import ContextVar

# Object identity limits this exception to the User built by employee onboarding.
# A request cannot opt into it using document fields or flags.
_employee_onboarding_user = ContextVar('employee_onboarding_user', default=None)
_employee_sync_user = ContextVar('employee_sync_user', default=None)
_native_employee_login = ContextVar('native_employee_login', default=None)

USER_TYPES = ("Employee HRO", "HR HRO", "Admin HRO")
LEGACY_ROLES = ("HR Manager HRO", "HR User HRO", "Accounts Manager HRO", "Accounts User HRO")


def company():
    return frappe.conf.get("hro_company")


def is_admin(user=None):
    user = user or frappe.session.user
    from sr_hrms.services.employee_access import enabled, system_admin
    if enabled() and system_admin(user):
        return True
    return user == "Administrator" or "Admin HRO" in frappe.get_roles(user)


def effective_roles(user=None):
    """Bridge three public roles to existing, tested workflow capabilities."""
    roles = set(frappe.get_roles(user))
    from sr_hrms.services.employee_access import enabled, system_admin
    if enabled() and system_admin(user):
        roles.add('Admin HRO')
    if roles & {"HR HRO", "Admin HRO"}:
        roles.add("HR Manager HRO")
    return roles


def require_admin():
    if not is_admin():
        frappe.throw(_("Only Admin HRO can manage users and company settings."), frappe.PermissionError)


def require_hr_settings():
    """HR may configure HR settings; user/role administration remains separate."""
    if not (is_admin() or 'HR HRO' in frappe.get_roles()):
        frappe.throw(_("Only HR HRO or Admin HRO can manage HR settings."), frappe.PermissionError)


def resolve_company(requested=None):
    configured = company()
    if configured and requested and requested != configured:
        frappe.throw(_("This SR HRMS belongs to {0}; another company cannot be selected.").format(configured), frappe.PermissionError)
    return configured or requested


def reject_transfer():
    if company():
        frappe.throw(_("Company transfers are unavailable in this single-company SR HRMS."), frappe.PermissionError)


def validate_document(doc, method=None):
    configured = company()
    native_masters = {'Attendance', 'Attendance Request', 'Employee Separation', 'Leave Allocation', 'Leave Application', 'Leave Ledger Entry', 'Leave Policy Assignment', 'Payroll Entry', 'Additional Salary', 'Salary Structure Assignment', 'Salary Structure', 'Salary Slip', "Leave Policy", "Employee Transfer", "Shift Assignment", "Leave Type", "Salary Component", "Employee Checkin", "Employee", "Company", "Department", "Designation", "Employment Type", "Employee Grade", "Shift Type", "Branch", "Holiday List", "Leave Period"}
    if not configured or (doc.meta.module != "SR HRMS" and doc.doctype not in native_masters):
        return
    if doc.doctype == "Employee Transfer":
        reject_transfer()
    if doc.doctype == "Company":
        require_hr_settings()
        if doc.is_new() or doc.name != configured:
            frappe.throw(_("Only the configured company {0} is allowed.").format(configured))
        if doc.get("parent_company") or doc.get("is_group"):
            frappe.throw(_("Company groups and parent companies are unavailable in this single-company application."))
        if doc.disabled:
            frappe.throw(_("The single company cannot be disabled."))
        return  # Parent/existing Company links are accounting fields, not tenant defaults.
    for field in doc.meta.fields:
        if field.fieldtype == "Link" and field.options == "Company":
            resolve_company(doc.get(field.fieldname))
            doc.set(field.fieldname, configured)


def protect_delete(doc, method=None):
    if company() and doc.doctype == "Company":
        frappe.throw(_("The company profile cannot be deleted."))


def validate_user(doc, method=None):
    """Protect explicit HRMS membership without taking ownership of shared Users."""
    if not company() or doc.name in {"Administrator", "Guest"}:
        return
    from sr_hrms.services.employee_access import enabled, guard_user
    if enabled():
        guard_user(doc)
        return
    previous = doc.get_doc_before_save()
    old_role = (previous.get("hro_role") or "") if previous else ""
    role = doc.get("hro_role") or ""
    supplied = {row.role for row in doc.roles} & set(USER_TYPES)
    previous_supplied = {row.role for row in previous.roles} & set(USER_TYPES) if previous else set()
    if not role and not old_role and not supplied and not previous_supplied:
        return
    if role and role not in USER_TYPES:
        frappe.throw(_("Choose Employee HRO, HR HRO or Admin HRO."))
    native_roles = {row.role for row in doc.roles} - set(USER_TYPES) - {"All", "Guest", "Desk User"}
    previous_native = ({row.role for row in previous.roles} - set(USER_TYPES) - {"All", "Guest", "Desk User"}) if previous else set()
    if native_roles != previous_native and frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        frappe.throw(_("Only a site System Manager can change other application roles."), frappe.PermissionError)
    membership_changed = role != old_role or supplied != previous_supplied
    # Profile edits and login enable/disable use Frappe's User permissions.
    # Only an actual HRMS membership change needs HRMS authority here.
    if membership_changed:
        onboarding = (_employee_onboarding_user.get() is doc and doc.is_new()
                      and role == "Employee HRO" and bool({"HR HRO", "Admin HRO"} & set(frappe.get_roles())))
        hr_employee_sync = (_employee_sync_user.get() is doc and role == 'Employee HRO'
                            and not old_role and native_roles == previous_native
                            and 'HR HRO' in frappe.get_roles())
        if not onboarding and not hr_employee_sync:
            require_admin()
    if old_role == "Admin HRO" and doc.name == frappe.session.user and (role != old_role or not doc.enabled):
        frappe.throw(_("You cannot remove your own HRO Admin access."))
    # Direct role assignment in the native User form is supported for admins.
    if not role and not old_role and supplied:
        if len(supplied) != 1:
            frappe.throw(_("Select one HRO role."))
        role = next(iter(supplied))
    doc.hro_role = role
    doc.set("roles", [row for row in doc.roles if row.role not in USER_TYPES])
    if role:
        doc.append("roles", {"role": role})
        doc.user_type = "System User"
        # HRMS invitations belong to the employee activation flow.
        # Enforce this server-side as imports/API calls bypass the User form.
        doc.send_welcome_email = 0


def boot_session(bootinfo):
    from sr_hrms.services.display_labels import add_boot_labels
    add_boot_labels(bootinfo)
    from sr_hrms.services.employee_access import enabled, linked_access_enabled, system_admin
    bootinfo.employee_owned_hrms_access = enabled()
    bootinfo.hrms_system_admin = system_admin()
    from sr_hrms.services.employee_activation import independent_status
    bootinfo.employee_status_independent = independent_status()
    if company() and (is_admin() or set(frappe.get_roles()) & set(USER_TYPES)):
        bootinfo.hro_company = company()
        bootinfo.hro_company_name = employee_gateway.get_value('Company', company(), 'company_name') or company()
        bootinfo.hro_user_type = "Admin HRO" if is_admin() else ("HR HRO" if "HR HRO" in frappe.get_roles() else "Employee HRO")
        if bootinfo.hro_user_type == 'Admin HRO' and linked_access_enabled():
            bootinfo.hrms_change_linked_access = True
        from sr_hrms.services.self_service_boot import configure
        configure(bootinfo)


@frappe.whitelist()
def get_users():
    from sr_hrms.services.employee_access import enabled
    if enabled():
        frappe.throw('Manage HRMS access from Employees.', frappe.PermissionError)
    require_admin()
    return frappe.db.sql("""SELECT name, full_name, enabled, hro_role FROM `tabUser`
        WHERE name NOT IN ('Administrator', 'Guest')
        AND (hro_role IN ('Employee HRO', 'HR HRO', 'Admin HRO')
             OR (COALESCE(hro_role, '') = '' AND user_type = 'System User' AND enabled = 1))
        ORDER BY full_name""", as_dict=True)


@frappe.whitelist(methods=["POST"])
def save_user(email, full_name, user_type=None, enabled=1, password=None):
    from sr_hrms.services.employee_access import system_admin
    if not system_admin():
        frappe.throw('Shared login administration requires System Manager access. Use Employees for HRMS operations.', frappe.PermissionError)
    from sr_hrms.services.employee_access import enabled as employee_access_enabled
    if employee_access_enabled():
        frappe.throw('Manage HRMS access from Employees. Shared user accounts are managed by System Admin.', frappe.PermissionError)
    require_admin()
    if not company() or (user_type is not None and user_type not in USER_TYPES):
        frappe.throw(_("Choose Employee HRO, HR HRO or Admin HRO."))
    email = (email or "").strip().lower()
    if email in {"administrator", "guest"}:
        frappe.throw(_("System accounts cannot be changed here."))
    if not (full_name or "").strip():
        frappe.throw(_("Full name is required."))
    user = employee_gateway.get_doc("User", email) if employee_gateway.exists("User", email) else frappe.new_doc("User")
    if (not user.is_new() and not user.get("hro_role")
            and frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles()):
        frappe.throw(_("Ask the site Administrator or an Admin HRO with System Manager access to enroll this existing account in HRO."), frappe.PermissionError)
    if not user.is_new() and frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        native_roles = {row.role for row in user.roles} - set(USER_TYPES) - {"All", "Guest", "Desk User"}
        if native_roles:
            frappe.throw(_("A site System Manager must manage this shared application account."), frappe.PermissionError)
    if user_type is None:
        user_type = 'Employee HRO' if user.is_new() else user.hro_role
    if not user_type:
        frappe.throw(_("Choose an Access role to enroll this user in HRMS."))
    if user.is_new() and not password:
        frappe.throw(_("Set an initial password for the new account."))
    if email == frappe.session.user and (user_type != "Admin HRO" or not frappe.utils.cint(enabled)):
        frappe.throw(_("You cannot remove your own Admin HRO access."))
    full_name = full_name.strip()
    current_name = " ".join(filter(None, [user.first_name, user.last_name]))
    if full_name != current_name or not user.last_name:
        parts = full_name.rsplit(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) == 2 else ""
    if not user.last_name and user.meta.get_field("last_name").reqd:
        frappe.throw(_("Enter a first and last name in the Full name field."))
    user.update({"email": email, "hro_role": user_type,
                 "enabled": frappe.utils.cint(enabled), "send_welcome_email": 0})
    if password:
        user.new_password = password
    user.save(ignore_permissions=True)
    frappe.clear_cache(user=email)
    return {"name": user.name, "user_type": user.hro_role, "enabled": user.enabled}


def prepare_legacy_regression_tests():
    """Exercise retained calculation/isolation regressions in this test process only.

New single-company integration tests explicitly enable the deployment guards.
This never edits the site's configuration or changes running HTTP workers.
"""
    frappe.conf.hro_company = None
    from sr_hrms.install import after_migrate
    after_migrate()
    for role in LEGACY_ROLES:
        frappe.db.set_value("Role", role, "disabled", 0)
    from sr_hrms.tests.shared.base import isolate_legacy_defaults
    isolate_legacy_defaults()


def can_manage_operational_document(doc, user=None):
    """Staff parity for operational controller guards, never administration."""
    user = user or frappe.session.user
    if is_admin(user):
        return True
    return ("HR HRO" in frappe.get_roles(user)
            and bool(company()) and doc.get("company") == company())
