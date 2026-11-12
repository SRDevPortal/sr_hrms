frappe.ui.form.on('Work Schedule Exception', {
 onload(frm) { if(frm.is_new() && frappe.boot.hro_company) frm.set_value('company',frappe.boot.hro_company); },
 refresh(frm) {
  if(frm.is_new() || frm.is_dirty()) return;
  const method=frm.doc.status==='Active'?'withdraw_exception':'activate_exception';
  frm.add_custom_button(__(frm.doc.status==='Active'?'Withdraw exception':'Activate exception'),
   ()=>frm.call(method).then(()=>frm.reload_doc()));
 }
});
