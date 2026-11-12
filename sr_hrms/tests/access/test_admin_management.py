import frappe

from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_user, assign_company


class TestAdminManagement(FrappeTestCase):
    def test_hr_can_delete_unlinked_operational_master(self):
        frappe.set_user('Administrator')
        company = create_company('HR delete parity')
        user = create_user('HR HRO')
        assign_company(user, company)
        frappe.conf.hro_company = company.name
        doc = frappe.get_doc(dict(doctype='Designation',company=company.name,designation_name='Disposable role')).insert()
        frappe.set_user(user.name)
        doc.delete()
        self.assertFalse(frappe.db.exists('Designation',doc.name))

    def test_hr_settings_access_without_user_administration(self):
        for dt in ('Company','Email Account','Joining Settings','HR Email Settings'):
            rows=[p for p in frappe.get_meta(dt).permissions if p.role=='HR HRO' and not p.permlevel]
            self.assertTrue(any(p.read for p in rows),dt)
            if dt == 'Company':
                self.assertFalse(any(p.write for p in rows), 'Company administration remains admin-only')
            else:
                self.assertTrue(any(p.write for p in rows),dt)
        rows=[p for p in frappe.get_meta('User').permissions if p.role=='HR HRO' and not p.permlevel]
        self.assertFalse(any(p.create or p.write for p in rows))

    def test_admin_management_permissions_respect_workflow_boundaries(self):
        # Operational CRUD is intentional; audited workflow records are not
        # unrestricted documents, and singleton settings cannot be deleted.
        for name in ('Designation', 'Department', 'Attendance Policy', 'Shift Type'):
            permissions = [p for p in frappe.get_meta(name).permissions
                if p.role == 'Admin HRO' and p.permlevel == 0]
            for action in ('create', 'read', 'write', 'delete'):
                self.assertTrue(any(p.get(action) for p in permissions), (name, action))
        for name in ('Employee Performance Case', 'HR Clearance Case'):
            permissions = [p for p in frappe.get_meta(name).permissions
                if p.role == 'Admin HRO' and p.permlevel == 0]
            self.assertTrue(any(p.read for p in permissions), name)
            for action in ('create', 'write', 'delete'):
                self.assertFalse(any(p.get(action) for p in permissions), (name, action))

    def test_submitted_payroll_cannot_be_deleted_directly(self):
        frappe.set_user("Administrator")
        entry = frappe.get_doc(dict(doctype="Payroll Entry", status="Submitted", custom_sr_managed=1))
        with self.assertRaises(frappe.ValidationError):
            entry.on_trash()

    def test_admin_can_create_edit_delete_but_not_other_company(self):
        frappe.set_user("Administrator")
        company = create_company("Admin management")
        other = create_company("Other company")
        admin = create_user("Admin HRO")
        assign_company(admin, company)
        foreign = frappe.get_doc(dict(doctype="Designation", company=other.name,
            designation_name="Foreign designation")).insert()
        frappe.set_user(admin.name)
        doc = frappe.get_doc(dict(doctype="Designation", company=company.name,
            designation_name="Admin created designation")).insert()
        doc.designation_name = "Admin edited designation"
        doc.save()
        self.assertTrue(frappe.has_permission(doc.doctype, "delete", doc=doc))
        self.assertFalse(frappe.has_permission(foreign.doctype, "delete", doc=foreign))
        name = doc.name
        doc.delete()
        self.assertFalse(frappe.db.exists("Designation", name))

    def test_hr_admin_delete_parity_preserves_linked_records(self):
        frappe.set_user("Administrator")
        company = create_company("Delete restrictions")
        admin = create_user("Admin HRO")
        hr = create_user("HR HRO")
        assign_company(admin, company)
        assign_company(hr, company)
        policy = frappe.get_doc(dict(doctype="Attendance Policy", company=company.name,
            policy_name="Linked policy", minimum_hours_present=8, minimum_hours_half_day=4)).insert()
        frappe.get_doc(dict(doctype="Shift Type", company=company.name,
            shift_name="Linked shift", attendance_policy=policy.name,
            start_time="10:00:00", end_time="19:00:00")).insert()
        # HR operational guards require the deployment-owned company. Legacy
        # fixtures deliberately clear it; exercise the real configured path.
        frappe.conf.hro_company = company.name
        frappe.set_user(hr.name)
        self.assertTrue(frappe.has_permission(policy.doctype, "delete", doc=policy))
        with self.assertRaises(frappe.LinkExistsError):
            policy.delete()
        frappe.set_user(admin.name)
        with self.assertRaises(frappe.LinkExistsError):
            policy.delete()
