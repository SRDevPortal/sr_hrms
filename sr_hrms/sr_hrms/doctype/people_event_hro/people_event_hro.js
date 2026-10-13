frappe.ui.form.on('People Event HRO', {
 onload(frm) {
  if(frm.is_new() && frappe.boot.hro_company) frm.set_value('company',frappe.boot.hro_company);
 },
 refresh(frm) {
  if(frappe.boot.hro_company) frm.set_df_property('company','hidden',1);
  frm.set_intro(__('HR HRO manages these events. Everyone events appear on employee dashboards. Birthdays are added automatically from employee dates of birth.'),'blue');
 }
});
