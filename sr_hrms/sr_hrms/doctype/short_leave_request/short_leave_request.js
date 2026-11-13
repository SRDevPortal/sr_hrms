frappe.ui.form.on('Short Leave Request', {
 onload(frm) {
  if (frm.is_new() && !frm.doc.employee) frappe.call('sr_hrms.services.attendance.rules.get_employee_request_defaults').then(({message})=>{
   if(message?.employee) frm.set_value({employee:message.employee,company:message.company});
  });
 },
 async refresh(frm) {
  frm.set_df_property('request_type','options', 'Early Departure\nLate Arrival\nMidday Absence'+(frm.doc.calculation_origin?'\nCalculated Shortage':''));
  frm.set_df_property('from_time','label',frm.doc.calculation_origin?'Shift Starts':'Absence Starts');
  frm.set_df_property('to_time','label',frm.doc.calculation_origin?'Shift Ends':'Absence Ends');
  frm.set_df_property('requested_minutes','description',frm.doc.calculation_origin?'Shortage duration derived from punch evidence or the reviewed HR decision. The dates above show the assigned shift window.':'');
  if (frm.is_new() || frm.is_dirty()) return;
  const {message:allowed}=await frm.call('allowed_actions');
  const action=(method, args={})=>sr_hrms.run_request_action(frm,method,args);
  const note=method=>frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Reason'),reqd:1}],v=>action(method,v));
  if(allowed.submit) frm.add_custom_button(__('Submit for Approval'),()=>action('submit_for_approval'));
  if(allowed.review) {
   frm.add_custom_button(__('Approve'),()=>action('approve'));
   frm.add_custom_button(__('Reject'),()=>note('reject'));
  }
  if(allowed.cancel) frm.add_custom_button(__('Cancel request'),()=>note('cancel_request'));
 }
});
