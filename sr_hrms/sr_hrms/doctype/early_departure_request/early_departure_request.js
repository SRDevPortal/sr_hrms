frappe.ui.form.on('Early Departure Request', {
 onload(frm) {
  if (frm.is_new() && !frm.doc.employee) frappe.call('sr_hrms.services.attendance.rules.get_employee_request_defaults').then(({message})=>{
   if(message?.employee) frm.set_value({employee:message.employee,company:message.company});
  });
 },
 async refresh(frm) {
  if (frm.is_new() || frm.is_dirty()) return;
  const {message:allowed}=await frm.call('allowed_actions');
  const action=(method, args={})=>frm.call(method,args).then(()=>frm.reload_doc());
  const note=method=>frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Reason'),reqd:1}],v=>action(method,v));
  if(allowed.submit) frm.add_custom_button(__('Submit for Approval'),()=>action('submit_for_approval'));
  if(allowed.review) {
   frm.add_custom_button(__('Approve'),()=>action('approve'));
   frm.add_custom_button(__('Reject'),()=>note('reject'));
  }
  if(allowed.cancel) frm.add_custom_button(__('Cancel request'),()=>note('cancel_request'));
 }
});
