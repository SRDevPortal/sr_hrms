frappe.ui.form.on("Leave Period HRO", {
  refresh(frm) {
    if (frm.is_new() || frm.is_dirty() || !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) return;
    if (frm.doc.status === "Open") {
      frm.add_custom_button(__("Close Period"), () => sr_hrms.run_request_action(frm, "close_period"));
    }
    if (frm.doc.status === "Closed") {
      frm.add_custom_button(__("Reopen Period"), () => {
        frappe.prompt(
          [{ fieldname: "reason", fieldtype: "Small Text", label: __("Reopening Reason"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reopen_period", values),
          __("Reopen Leave Period HRO"),
        );
      });
    }
  },
});
