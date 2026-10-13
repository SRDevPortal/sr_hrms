frappe.ui.form.on("Employee Biometric Mapping HRO", {
  refresh(frm) {
    frm.set_intro(__("Create one mapping per employee per device. Use the enrollment ID shown on that device; it can differ across devices. The employee must also be enrolled on each physical device."), "blue");
    frm.set_query("attendance_device", () => ({
      filters: { company: frm.doc.company, status: "Active" },
    }));
  },
});
