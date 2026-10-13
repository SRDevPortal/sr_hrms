frappe.ui.form.on("Department HRO", {
  setup(frm) {
    frm.set_query("parent_department", () => ({
      filters: { company: frm.doc.company, disabled: 0, name: ["!=", frm.doc.name || ""] },
    }));
  },
});
