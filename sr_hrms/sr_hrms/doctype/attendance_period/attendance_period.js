frappe.ui.form.on("Attendance Period", {
  setup(frm) {
    frm.set_query("employee", "scope_employees", () => ({filters: {company: frm.doc.company}}));
  },
  refresh(frm) {
    const frozen = Boolean(frm.doc.processing_run) || ["Processing", "Closed", "Reopened"].includes(frm.doc.status);
    for (const field of ["employee_scope", "scope_employees", "company", "from_date", "to_date"]) {
      frm.set_df_property(field, "read_only", frozen ? 1 : 0);
    }
    if (frm.is_new() || frm.is_dirty() || !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))) return;
    if (frm.doc.processing_state === "Failed") {
      frm.set_intro(__("Processing failed. Review Processing Error and Last Processing Log, then retry."), "red");
    } else if (frm.doc.status === "Processing") {
      frm.set_intro(__("Checking background queue. {0} of {1} days verified.", [frm.doc.processed_days || 0, frm.doc.total_processing_days || 0]), "blue");
      frm.add_custom_button(__("Refresh Progress"), () => frm.reload_doc());
      frm.call('get_processing_status').then(({message}) => {
        if (frm.doc.status !== 'Processing' || !message) return;
        frm.set_intro(frappe.utils.escape_html(`${message.state}: ${message.message} ${frm.doc.processed_days || 0}/${frm.doc.total_processing_days || 0} days verified.`), message.retryable ? 'orange' : 'blue');
        if (message.retryable) frm.add_custom_button(__('Retry Attendance Verification'), () => sr_hrms.run_request_action(frm, frm.doc.close_requested ? 'close_period' : 'start_processing'));
      });
    } else if (frm.doc.processing_state === "Completed") {
      frm.set_intro(__("Processing completed."), "green");
    }
    if (["Open", "Reopened"].includes(frm.doc.status)) {
      frm.add_custom_button(__(frm.doc.status === "Processing" || frm.doc.processing_state === "Failed" ? "Retry Processing" : "Start Processing"), () => sr_hrms.run_request_action(frm, "start_processing"));
    }
    if (["Open", "Reopened"].includes(frm.doc.status)) {
      frm.add_custom_button(__("Close Period"), () => sr_hrms.run_request_action(frm, "close_period"));
    }
    if (frm.doc.status === "Closed") {
      frm.add_custom_button(__("Reopen Period"), () => {
        frappe.prompt(
          [{ fieldname: "reason", fieldtype: "Small Text", label: __("Reopening Reason"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reopen_period", values),
          __("Reopen Attendance Period"),
        );
      });
    }
  },
});
