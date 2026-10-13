frappe.ui.form.on("Shift Assignment HRO", {
  setup(frm) {
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
  },
});
