frappe.ui.form.on("Employee Checkin HRO", {
  onload(frm) {
    if (!frm.is_new() || frm.doc.employee) return;
    frappe.call({ method: "sr_hrms.services.attendance.rules.get_employee_request_defaults" })
      .then(({ message }) => {
        if (message?.employee && !frm.doc.employee) {
          frm.set_value(message);
          frm.set_value("source", "Web");
        }
      });
  },

  setup(frm) {
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
  },

  refresh(frm) {
    const self_service = frappe.user.has_role("Employee HRO")
      && !(frappe.user.has_role("HR HRO") || frappe.user.has_role("Admin HRO") || frappe.user.has_role("HR Manager HRO"))
      && !frappe.user.has_role("HR User HRO");
    if (self_service && frm.is_new()) {
      frm.disable_save();
      frm.set_intro(__("Attendance HRO punches come from your biometric device. Use Absence for leave or other requests."), "blue");
      frm.add_custom_button(__("Open Absence"), () => frappe.set_route("absence-hro"));
    }
    for (const fieldname of ["employee", "time", "source", "shift_type", "device_id", "biometric_user_id", "imported_record_id"]) {
      frm.set_df_property(fieldname, "read_only", self_service ? 1 : 0);
    }
  },
});
