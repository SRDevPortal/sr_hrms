/* Keep editable fields and next-step guidance consistent with server workflows. */
frappe.provide("sr_hrms");

// Frappe calls return a jQuery thenable on some versions. Page buttons
// require a native Promise with finally; reload only after a successful action.
sr_hrms.run_request_action = async function (frm, method, args) {
  if (frm.__hrms_action_pending) return;
  if (!frm.doc?.doctype || !frm.doc?.name || frm.is_new?.() || frm.is_dirty?.()) {
    frappe.msgprint(__("Save the document before using workflow actions."));
    return;
  }
  // Realtime reloads temporarily remove the document from Frappe's locals.
  // frm.call re-reads that cache and can send an empty docs argument. Capture
  // the displayed document instead, retaining the server's modified check.
  const docs = JSON.stringify(frm.doc);
    // Submitted leave cancellation is a controller-authorized action, not a
    // document update. Loading the saved identity avoids Frappe treating the
    // submitted client snapshot as an update requiring generic Submit rights.
    // cancel_application reloads and locks the row, checks HR and current state,
    // and reverses the balance within the same transaction.
    const saved_action = (frm.doctype === "Leave Application" && method === "cancel_application")
      || (frm.doctype === "Payroll Entry" && ["mark_paid_and_lock", "reverse_payroll", "cancel_payroll", "create_replacement"].includes(method));
    const action_args = saved_action
      ? { dt: frm.doctype, dn: frm.doc.name, method, args }
      : { docs, method, args };
  frm.__hrms_action_pending = true;
  try {
    await frappe.call({
      method: "run_doc_method",
        args: action_args,
      freeze: true,
      freeze_message: __("Updating document..."),
    });
    await frm.reload_doc();
  } catch (error) {
    if ((frm.doctype || frm.doc?.doctype) === 'Payroll Rule') {
      const fields = error?.responseJSON?.payroll_rule_field_errors || error?.payroll_rule_field_errors || {};
      for (const [field, message] of Object.entries(fields)) {
        if (!frm.fields_dict?.[field]) continue;
        frm.set_df_property(field, 'description', frappe.utils.escape_html(String(message)));
        frm.fields_dict[field].$wrapper?.addClass('has-error');
        frm.scroll_to_field?.(field);
      }
    }
    // Frappe already displays server errors. Consume the rejection so the
    // Page button's finally chain does not create an unhandled rejection.
    console.error("SR HRMS request action failed", method, error);
  } finally {
    frm.__hrms_action_pending = false;
  }
};

sr_hrms.update_request_guidance = function (frm) {
  const fields = {
    "Leave Application": ["leave_type", "from_date", "to_date", "half_day", "half_day_date",
      "reason", "supporting_document", "use_comp_off"],
    "Attendance Request": ["request_type", "from_date", "to_date", "half_day", "half_day_date",
      "request_reason", "supporting_document"],
    "Attendance Regularization": ["attendance_date", "existing_attendance", "request_type",
      "requested_in_time", "requested_out_time", "reason", "supporting_document"],
    "Employee Profile Change Request": ["change_category", "requested_change", "reason"],
    "Holiday Work Request": ["work_date", "comp_off_days", "reason"],
  }[frm.doctype];
  if (!fields) return;
  // Frappe appends headline messages. Refresh/save must replace the old
  // workflow guidance instead of accumulating duplicate or stale banners.
  frm.set_intro();

  const draft = frm.is_new() || frm.doc.status === "Draft";
  for (const field of fields) {
    frm.set_df_property(field, "read_only", draft ? 0 : 1);
  }
  // Employee HRO ownership cannot change even while editing an existing draft.
  if (!frm.is_new()) frm.set_df_property("employee", "read_only", 1);

  const submit_label = frm.doctype === "Employee Profile Change Request"
    ? __("Submit for Review") : __("Submit for Approval");
  const manager = frappe.session.user === "Administrator" || (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"));
  if (draft) {
    frm.set_intro(frm.is_new() || frm.is_dirty()
      ? __("Save your request, then select {0} to send it to HR HRO.", [submit_label])
      : __("This request is saved as a draft. Select {0} to send it to HR HRO.", [submit_label]), "blue");
  } else if (["Pending Approval", "Pending Review"].includes(frm.doc.status)) {
    frm.set_intro(manager
      ? __("Review the submitted details, then choose Approve or Reject. Request details are locked.")
      : __("Your request is waiting for HR HRO review. Submitted details are locked."), "orange");
  } else if (frm.doc.status === "Approved" && frm.doctype === "Employee Profile Change Request") {
    frm.set_intro(__("Approved. HR HRO still needs to update the employee record and mark this request Applied."), "blue");
  } else if (frm.doc.status === "Approved" && ["Attendance Request", "Attendance Regularization"].includes(frm.doctype)) {
    frm.set_intro(__("Approved. Attendance processing will apply this request; check the linked attendance record afterward."), "blue");
  } else {
    frm.set_intro(__("Status: {0}. The submitted request details are read-only.", [__(frm.doc.status)]), "blue");
  }
};
