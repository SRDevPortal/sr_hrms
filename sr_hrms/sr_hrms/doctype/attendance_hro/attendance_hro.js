frappe.ui.form.on("Attendance HRO", {
  setup(frm) {
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    frm.set_query("work_schedule", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
    for (const fieldname of ["first_checkin", "last_checkout"]) {
      frm.set_query(fieldname, () => ({ filters: { employee: frm.doc.employee } }));
    }
  },
});
