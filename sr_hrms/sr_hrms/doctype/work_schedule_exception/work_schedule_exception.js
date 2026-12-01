frappe.ui.form.on('Work Schedule Exception', {
 onload(frm) { if(frm.is_new() && frappe.boot.hro_company) frm.set_value('company',frappe.boot.hro_company); },
 refresh(frm) {
  if(frm.is_new() || frm.is_dirty()) return;
  const hr = frappe.session.user === 'Administrator' || ['HR HRO','Admin HRO','HR Manager HRO'].some(r=>frappe.user.has_role(r));
  const stage = frm.doc.custom_sr_approval_stage;
  const call=(method,args={})=>frm.call(method,args).then(()=>frm.reload_doc());
  if(frm.doc.status==='Draft') frm.add_custom_button(__('Submit / activate exception'),()=>call('activate_exception'));
  if(['Active','Pending Approval'].includes(frm.doc.status) && hr)
    frm.add_custom_button(__('Withdraw exception'),()=>call('withdraw_exception'));
  const reviewer = stage==='TL' ? frm.doc.custom_sr_approval_tl===frappe.session.user :
    hr && frm.doc.custom_sr_approval_tl_by!==frappe.session.user;
  if(frm.doc.status==='Pending Approval' && reviewer) {
    for(const method of ['approve','reject']) frm.add_custom_button(__(method==='approve' ? (stage==='TL'?'Approve and send to HR':'Approve and apply') : 'Reject'),
      ()=>frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Review evidence'),reqd:1}],
        values=>call(method,{...values,expected_stage:stage})));
  }
 }
});
