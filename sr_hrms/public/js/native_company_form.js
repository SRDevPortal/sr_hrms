frappe.ui.form.on('Company', {
  refresh(frm) {
    frm.toggle_display('company_name', true);
    frm.set_df_property('company_name', 'label', 'Company Display Name');
    frm.set_df_property('off_day_work_benefit', 'label', 'Default Holiday / Weekly-off Benefit');
    frm.set_df_property('off_day_work_benefit', 'description',
      'Used when no active HR Policy Settings version covers the work date. ' +
      'An active policy can override this by day type and employment type. ' +
      'No benefit gives no additional holiday or weekly-off pay or comp-off credit. ' +
      'Comp-off credits leave; Double pay adds one daily wage to the ordinary wage already in monthly salary. ' +
      'Approved benefits stay unchanged. Manage effective-dated overrides in HR Policy Settings.');
  },
  after_save(frm) {
    if (frm.doc.name !== frappe.boot?.hro_company) return;
    frappe.boot.hro_company_name = frm.doc.company_name;
    document.title = frm.doc.company_name;
    $('.bp-sidebar .bp-company-name').text(frm.doc.company_name);
    $('.bp-sidebar .bp-brand-mark').text(frm.doc.company_name.slice(0, 1));
  }
});
