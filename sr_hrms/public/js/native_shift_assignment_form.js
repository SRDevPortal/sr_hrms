frappe.ui.form.on("Shift Assignment", {
  setup(frm) {
    frm.set_df_property("from_date", "reqd", 1);
    frm.set_query("shift_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
  },
  onload(frm) {
    if (frm.is_new()) return sync_shift_assignment_dates(frm);
  },
  from_date: sync_shift_assignment_dates,
  to_date: sync_shift_assignment_dates,
  validate(frm) {
    // Frappe checks mandatory native fields before sending the document to
    // Python, so the server's before_validate mapping alone is too late.
    if (frm.is_new() || frm.doc.custom_sr_managed) return sync_shift_assignment_dates(frm);
  },
});

function sync_shift_assignment_dates(frm) {
  return frm.set_value({
    custom_sr_managed: 1,
    start_date: frm.doc.from_date || null,
    end_date: frm.doc.to_date || null,
  });
}
