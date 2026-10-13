frappe.ui.form.on("Leave Balance Adjustment HRO", {
  refresh(frm) {
    if (frm.is_new() || frm.is_dirty() || !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) return;
    if (frm.doc.status === "Draft") {
      frm.add_custom_button(__("Approve"), () => sr_hrms.run_request_action(frm, "approve"), __("Review"));
      frm.add_custom_button(__("Reject"), () => {
        frappe.prompt(
          [{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reject", values),
          __("Reject Leave Balance Adjustment HRO"),
        );
      }, __("Review"));
    }
  },
});
