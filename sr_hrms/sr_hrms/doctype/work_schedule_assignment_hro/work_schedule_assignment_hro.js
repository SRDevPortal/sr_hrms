frappe.ui.form.on("Work Schedule Assignment HRO", {
  setup(frm) {
    frm.set_query("work_schedule", () => ({
      filters: { company: frm.doc.company, disabled: 0 },
    }));
  },
});
