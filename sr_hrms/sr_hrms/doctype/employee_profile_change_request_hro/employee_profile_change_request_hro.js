frappe.ui.form.on("Employee Profile Change Request HRO", {
  onload(frm) {
    set_profile_request_employee_defaults(frm);
  },

  refresh(frm) {
    set_profile_request_employee_read_only(frm);
    sr_hrms.update_request_guidance(frm);
    if (frm.is_new() || frm.is_dirty()) return;

    const is_requester = frm.doc.requested_by === frappe.session.user;
    const is_manager = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"));
    if (frm.doc.status === "Draft" && (is_requester || is_manager)) {
      frm.add_custom_button(__("Submit for Review"), () => {
        return sr_hrms.run_request_action(frm, "submit_for_review");
      });
    }
    if (frm.doc.status === "Pending Review" && is_manager) {
      frm.add_custom_button(__("Approve"), () => {
        frappe.prompt(
          [{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes") }],
          (values) => sr_hrms.run_request_action(frm, "approve", values),
          __("Approve Profile Change")
        );
      });
      frm.add_custom_button(__("Reject"), () => {
        frappe.prompt(
          [{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reject", values),
          __("Reject Profile Change")
        );
      });
    }
    if (frm.doc.status === "Approved" && is_manager) {
      frm.add_custom_button(__("Mark Applied"), async () => {
        const { message: versions } = await frm.call("get_application_versions");
        if (!versions?.length) {
          frappe.msgprint(__("Save the approved change on the Employee HRO first. No Employee HRO Version exists after approval."));
          return;
        }
        frappe.prompt(
          [{ fieldname: "employee_version", fieldtype: "Select", options: ["", ...versions], label: __("Employee HRO Version"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "mark_applied", values),
          __("Mark Profile Change Applied")
        );
      });
    }
  },
});

function set_profile_request_employee_defaults(frm) {
  if (!frm.is_new() || frm.doc.employee) return;
  frappe.call({ method: "sr_hrms.services.attendance.rules.get_employee_request_defaults" })
    .then(({ message }) => {
      if (message?.employee && !frm.doc.employee) frm.set_value("employee", message.employee);
    });
}

function set_profile_request_employee_read_only(frm) {
  const self_service = frappe.user.has_role("Employee HRO")
    && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
    && !frappe.user.has_role("HR User HRO");
  frm.set_df_property("employee", "read_only", self_service ? 1 : 0);
}
