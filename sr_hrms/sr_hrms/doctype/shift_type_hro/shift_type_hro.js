frappe.ui.form.on("Shift Type HRO", {
  setup(frm) {
    frm.set_query("attendance_policy", () => ({
      filters: { company: frm.doc.company, disabled: 0 },
    }));
  },
});
