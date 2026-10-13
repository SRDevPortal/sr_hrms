const company_fields = {
  department: "Department HRO",
  designation: "Designation HRO",
  work_location: "Work Location HRO",
  employee_grade: "Employee Grade HRO",
  employment_type: "Employment Type HRO",
};

frappe.ui.form.on("Employee HRO", {
  setup(frm) {
    Object.keys(company_fields).forEach((fieldname) => {
      frm.set_query(fieldname, () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    });
    frm.set_query("manager", () => ({filters: {company: frm.doc.company, status: ["in", ["Active", "On Leave"]], name: ["!=", frm.doc.name || ""]}}));
    frm.set_query("reports_to", () => ({
      filters: { company: frm.doc.company, status: ["!=", "Exited"], name: ["!=", frm.doc.name || ""] },
    }));
  },

  refresh(frm) {
    if (frm.doc.status === 'Pending Onboarding') {
      frm.dashboard.set_headline_alert(__('Complete personal and employment details, then set Status to Active.'));
    }
    if (frappe.boot.hro_company) {
      frm.set_df_property('user_id', 'hidden', 1);
      frm.set_df_property('original_joining_date', 'hidden', 1);
      frm.set_df_property('original_joining_date', 'reqd', 0);
      frm.set_df_property('current_company_joining_date', 'label', __('Joining Date'));
      frm.set_df_property('login_email', 'reqd', frm.is_new() ? 1 : 0);
      frm.set_df_property('login_email', 'read_only', frm.doc.user_id ? 1 : 0);
      frm.set_df_property('login_email', 'description', frm.doc.user_id
        ? __('This employee login is linked automatically. Contact Admin HRO for login access changes.')
        : __('Enter the employee login email. Save to create and link their Employee HRO account automatically.'));
    } else {
      frm.set_df_property('login_email', 'hidden', 1);
    }
    if (frm.is_new()) return;
    if (!frappe.boot.hro_company && (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) {
      frm.add_custom_button(__("Company HRO Transfer"), () => {
        frappe.new_doc("Employee Company Transfer HRO", {
          employee: frm.doc.name, employee_name: frm.doc.full_name,
          source_company: frm.doc.company, source_employee_code: frm.doc.employee_code,
        });
      }, __("Actions"));
    }
    if (frm.doc.user_id === frappe.session.user) {
      frm.add_custom_button(__("Request Profile Change"), () => {
        frappe.new_doc("Employee Profile Change Request HRO", { employee: frm.doc.name });
      }, __("Actions"));
    }
  },

  after_save(frm) {
    const login = frm.doc.__onload?.created_employee_login;
    if (!login) return;
    delete frm.doc.__onload.created_employee_login;
    frappe.msgprint({title: __('Employee HRO login created'), message: __('The employee can use Forgot Password on the login page to set their own password. No default password has been assigned.')});
  },

  current_company_joining_date(frm) {
    if (frappe.boot.hro_company) {
      return frm.set_value('original_joining_date', frm.doc.current_company_joining_date);
    }
  },

  company(frm) {
    if (frm.is_new()) {
      Object.keys(company_fields).forEach((fieldname) => frm.set_value(fieldname, null));
      frm.set_value("reports_to", null);
    }
  },

  employee_code(frm) {
    if (frm.doc.employee_code) {
      frm.set_value("employee_code", frm.doc.employee_code.trim().toUpperCase());
    }
  },
});
