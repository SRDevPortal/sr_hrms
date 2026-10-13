frappe.ui.form.on("Attendance Device HRO", {
  refresh(frm) {
    frm.set_intro(__("Add one record for each physical device. Map an employee on every device they may use. IN and OUT from different mapped devices are combined for attendance."), "blue");
    if (!frm.is_new()) {
      frm.add_custom_button(__("Employee HRO Mappings"), () => {
        frappe.route_options = { attendance_device: frm.doc.name };
        frappe.set_route("List", "Employee Biometric Mapping HRO");
      });
    }
    frm.set_query("work_location", () => ({
      filters: { company: frm.doc.company, disabled: 0 },
    }));
  },
});
