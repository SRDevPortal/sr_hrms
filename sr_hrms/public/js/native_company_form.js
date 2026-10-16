frappe.ui.form.on('Company', {
  refresh(frm) {
    frm.toggle_display('company_name', true);
    frm.set_df_property('company_name', 'label', 'Company Display Name');
  },
  after_save(frm) {
    if (frm.doc.name !== frappe.boot?.hro_company) return;
    frappe.boot.hro_company_name = frm.doc.company_name;
    document.title = frm.doc.company_name;
    $('.bp-sidebar .bp-company-name').text(frm.doc.company_name);
    $('.bp-sidebar .bp-brand-mark').text(frm.doc.company_name.slice(0, 1));
  }
});
