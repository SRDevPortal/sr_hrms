"""Real local native Employee integration checks; always roll back test records.

Run after native_employee.install_rehearsal_fields in a standalone Frappe
process. No commits, API endpoints, notifications or production cutover.
"""
import frappe

from sr_hrms.services.native_employee import require_local_admin, save_employee


def run():
    require_local_admin()
    original_user = frappe.session.user
    before = frappe.db.count("Employee HRO")
    checks = []
    try:
        company = frappe.conf.sr_hrms_company
        values = dict(employee_code="NATIVE-" + frappe.generate_hash(length=8),
            login_email="native-rehearsal-" + frappe.generate_hash(length=8) + "@example.com",
            company="ui-company", first_name="Native", last_name="Rehearsal", status="Active",
            gender="Male", date_of_birth="1990-01-01", current_company_joining_date="2026-09-01",
            original_joining_date="2026-09-01", bank_account_number="123456789012",
            education=[dict(qualification="Synthetic degree", institution="Test institution", from_year=2008, to_year=2012)],
            previous_experience=[dict(employer="Synthetic employer", designation="Test role", from_date="2020-01-01", to_date="2025-12-31")],
            addresses=[dict(address_type="Current", address_line_1="Synthetic test address",
                city="Test", state="Test", country="India", pin_code="110001")])
        links = {("Company", "ui-company"): company, ("Country", "India"): "India"}
        from sr_hrms.setup.native_employee_test_fixtures import employment_masters
        employment_values, employment_links = employment_masters(company)
        values.update(employment_values)
        links.update(employment_links)
        result = save_employee(values, links)
        assert frappe.db.exists("Employee", result["name"])
        assert frappe.db.count("Employee HRO") == before
        checks.append("native_controller_creates_employee_without_hro_employee")
        assert result["user_id"] == values["login_email"]
        assert frappe.db.exists("User", values["login_email"])
        assert frappe.db.get_value("User", values["login_email"], "send_welcome_email") == 0
        checks.append("employee_login_created_without_legacy_profile_or_welcome_email")
        assert "bank_account_number" not in result
        doc = frappe.get_doc("Employee", result["name"])
        assert doc.get_password("custom_sr_bank_account_number") == "123456789012"
        assert result["bank_account_masked"] == "XXXXXXXX9012"
        checks.append("encrypted_password_storage_and_password_free_response")
        assert result["addresses"][0]["address_line_1"] == "Synthetic test address"
        checks.append("child_table_round_trip")
        assert doc.education[0].doctype == "Employee Education"
        assert doc.education[0].school_univ == "Test institution"
        assert doc.external_work_history[0].doctype == "Employee External Work History"
        assert result["education"][0]["from_year"] == 2008
        assert result["previous_experience"][0]["employer"] == "Synthetic employer"
        checks.append("education_and_previous_employment_use_standard_child_doctypes")
        updated = save_employee({"first_name": "Updated"}, {}, name=result["name"])
        assert updated["first_name"] == "Updated"
        checks.append("native_controller_updates_existing_employee")

        def rejects(values, exception=frappe.ValidationError, user=None):
            frappe.db.savepoint("native_employee_invalid_case")
            try:
                if user:
                    frappe.set_user(user)
                try:
                    save_employee(values, {}, name=result["name"])
                except exception:
                    return
                raise AssertionError("Invalid native Employee update was accepted")
            finally:
                frappe.set_user(original_user)
                frappe.db.rollback(save_point="native_employee_invalid_case")

        on_leave = save_employee({"status": "On Leave"}, {}, name=result["name"])
        assert on_leave["status"] == "On Leave"
        assert frappe.db.get_value("Employee", result["name"], "status") == "Active"
        save_employee({"status": "Active"}, {}, name=result["name"])
        checks.append("on_leave_preserves_employment_and_ui_status")
        pending = save_employee(dict(employee_code="PENDING-" + frappe.generate_hash(length=8),
            company="ui-company", first_name="Pending", status="Pending Onboarding"), links)
        assert pending["status"] == "Pending Onboarding"
        assert frappe.db.get_value("Employee", pending["name"], "status") == "Inactive"
        assert not frappe.db.get_value("Employee", pending["name"], "date_of_birth")
        checks.append("pending_onboarding_saved_inactive_without_fake_dates")
        pending_doc = frappe.get_doc("Employee", pending["name"])
        pending_doc.status = "Active"
        pending_doc.save()
        assert pending_doc.status == "Inactive"
        checks.append("direct_native_status_cannot_bypass_pending_onboarding")
        pending_doc.custom_sr_status = None
        try:
            pending_doc.save()
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Managed lifecycle was cleared through a direct native save")
        checks.append("managed_lifecycle_cannot_be_cleared")
        invalid = frappe.new_doc("Employee")
        invalid.company = company
        invalid.first_name = "Missing mandatory details"
        invalid.status = "Inactive"
        invalid.date_of_birth = invalid.date_of_joining = invalid.gender = None
        from hrms.overrides.employee_master import EmployeeMaster
        assert invalid._get_missing_mandatory_fields() == EmployeeMaster._get_missing_mandatory_fields(invalid)
        assert invalid._get_missing_mandatory_fields()
        checks.append("standard_employee_mandatory_rules_unchanged")
        try:
            save_employee({"status": "Active"}, {}, name=pending["name"])
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Incomplete employee activated")
        assert frappe.db.get_value("Employee", pending["name"], "status") == "Inactive"
        checks.append("incomplete_activation_rejected_atomically")
        activation = dict(gender="Male", date_of_birth="1990-01-01",
            current_company_joining_date="2026-09-01", status="Active", **employment_values)
        save_employee(activation, links, name=pending["name"])
        assert frappe.db.get_value("Employee", pending["name"], "status") == "Active"
        checks.append("completed_onboarding_activates_standard_employee")
        rejects({"department": None}, frappe.MandatoryError)
        checks.append("active_employee_requires_employment_details")
        rejects({"pan_number": "invalid"})
        rejects({"ifsc": "invalid"})
        checks.append("invalid_identifiers_rejected")
        rejects({"image": "https://example.com/public-image.png"})
        checks.append("public_attachment_rejected")
        rejects({"addresses": [dict(address_type="Current", pin_code="123")]})
        checks.append("invalid_address_rejected")
        rejects({"probation_end_date": "2026-08-01"})
        checks.append("invalid_employment_dates_rejected")
        rejects({"employee_code": "CHANGED"})
        checks.append("employee_code_immutable")
        rejects({"company": "foreign"})
        checks.append("unmapped_company_rejected")
        rejects({"unknown_input": "value"})
        checks.append("unknown_input_rejected")
        rejects({"first_name": "Guest edit"}, frappe.PermissionError, "Guest")
        checks.append("guest_cannot_write_native_employee")
        return dict(checks=checks, passed=len(checks), persisted_test_records=0,
                    live_ui_switched=False, native_cutover_complete=False)
    finally:
        frappe.set_user(original_user)
        frappe.db.rollback()
        frappe.clear_cache()
