frappe.ui.form.on("Attendance Regularization", {
  setup(frm) {
    frm.set_df_property('requested_in_time', 'description', __('Actual IN on the attendance date. Required for Missing IN.'));
    frm.set_df_property('requested_out_time', 'description', __('Actual OUT, including the next date for overnight work. Required for Missing OUT.'));
    frm.set_query("existing_attendance", () => ({
      filters: {
        employee: frm.doc.employee || "",
        attendance_date: frm.doc.attendance_date || "",
      },
    }));
  },

  employee(frm) {
    if (frm.doc.existing_attendance && (!frm.doc.status || frm.doc.status === "Draft")) {
      frm.set_value("existing_attendance", null);
    }
  },

  attendance_date(frm) {
    if (frm.doc.existing_attendance && (!frm.doc.status || frm.doc.status === "Draft")) {
      frm.set_value("existing_attendance", null);
    }
  },

  onload(frm) {
    set_regularization_employee_defaults(frm);
  },

  refresh(frm) {
    set_regularization_employee_read_only(frm);
    sr_hrms.update_request_guidance(frm);
    if (frm.is_new() || frm.is_dirty()) return;
    const is_requester = frm.doc.requested_by === frappe.session.user;
    const is_manager = (frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"));
    const staged = frm.doc.custom_sr_approval_mode === 'TL then HR';
    const stage = frm.doc.custom_sr_approval_stage;
    const reviewer = staged ? (stage === 'TL' ? frm.doc.custom_sr_approval_tl === frappe.session.user :
      is_manager && frm.doc.custom_sr_approval_tl_by !== frappe.session.user) : is_manager;
    if (frm.doc.status === "Draft" && (is_requester || is_manager)) {
      frm.add_custom_button(__("Submit for Approval"), () => sr_hrms.run_request_action(frm, "submit_for_approval"));
    }
    if (frm.doc.status === "Pending Approval" && reviewer) {
      frm.add_custom_button(__(staged && stage === 'TL' ? 'Approve and send to HR' : 'Approve & apply'), () => {
        if (!staged) return sr_hrms.run_request_action(frm, 'approve');
        frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Review evidence'),reqd:1}],
          values => sr_hrms.run_request_action(frm,'approve',{...values, expected_stage:stage}));
      }, __("Review"));
      frm.add_custom_button(__("Reject"), () => {
        frappe.prompt(
          [{ fieldname: "review_notes", fieldtype: "Small Text", label: __("Review Notes"), reqd: 1 }],
          (values) => sr_hrms.run_request_action(frm, "reject", {...values, expected_stage:stage}),
          __("Reject Attendance Regularization"),
        );
      }, __("Review"));
    }
    if (frm.doc.status === "Approved" && is_manager) {
      frm.set_intro(__("This older approved correction has not been applied. Retry application to update attendance or see the blocking issue."), "orange");
      frm.add_custom_button(__("Retry application"), () => sr_hrms.run_request_action(frm, "apply_approved"));
    }
    if (['Pending Approval', 'Approved'].includes(frm.doc.status) && is_manager) {
      frm.add_custom_button(__('Return for correction'), () => frappe.prompt([
        {fieldname:'review_notes', fieldtype:'Small Text', label:__('What needs correcting?'), reqd:1}
      ], values => sr_hrms.run_request_action(frm, 'return_for_correction', values)));
    }
  },
});

function set_regularization_employee_defaults(frm) {
  if (!frm.is_new() || frm.doc.employee) return;
  frappe.call({ method: "sr_hrms.services.attendance.rules.get_employee_request_defaults" })
    .then(({ message }) => {
      if (message?.employee && !frm.doc.employee) frm.set_value(message);
    });
}

function set_regularization_employee_read_only(frm) {
  const self_service = frappe.user.has_role("Employee HRO")
    && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
    && !frappe.user.has_role("HR User HRO");
  frm.set_df_property("employee", "read_only", self_service ? 1 : 0);
}
