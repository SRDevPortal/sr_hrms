frappe.ui.form.on("Shift Assignment", {
  setup(frm) {
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
  },
});
