(function () {
  const managed = frm => frm.is_new() || frm.doc.custom_sr_managed;
  function sync(frm) {
    if (!managed(frm)) return;
    return frm.set_value({
      custom_sr_managed: 1,
      effective_from: frm.doc.from_date || null,
      // Match the backend's open-ended assignment convention, not an extra
      // leave allocation. Allocations retain their finite leave-period dates.
      effective_to: frm.doc.to_date || '9999-12-31',
    });
  }
  frappe.ui.form.on('Leave Policy Assignment', {
    refresh(frm) {
      if (managed(frm)) frm.set_df_property('from_date', 'reqd', 1);
    },
    onload(frm) { if (frm.is_new()) return sync(frm); },
    from_date: sync,
    to_date: sync,
    // Populate native mandatory fields before Desk's mandatory-field check.
    validate: sync,
  });
})();
