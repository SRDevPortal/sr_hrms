(() => {
 const showAllowance = (frm, message, color) => {
  // Frappe appends dashboard alerts; replace the old summary instead of stacking it.
  frm.dashboard.clear_headline();
  frm.dashboard.set_headline_alert(message, color);
 };
 const selection = frm => JSON.stringify([frm.doc.name, frm.doc.company, frm.doc.employee,
  frm.doc.attendance_date, frm.doc.permission_type]);
 async function refreshAllowance(frm) {
  const sequence = frm.__permissionQuotaSequence = (frm.__permissionQuotaSequence || 0) + 1;
  const selected = selection(frm);
  const current = () => sequence === frm.__permissionQuotaSequence && selected === selection(frm);
  const {employee, company, attendance_date, permission_type} = frm.doc;
  if (!employee || !company || !attendance_date || !permission_type) {
   frm.dashboard.clear_headline();
   return;
  }
  showAllowance(frm, __('Checking allowance…'));
  try {
   const {message:q} = await frappe.call({
    method:'sr_hrms.services.attendance_permission.allowance_summary',
    args:{employee, company, attendance_date, permission_type,
     request_name:frm.is_new() ? undefined : frm.doc.name},
    silent:true, error:() => {},
   });
   if (!current()) return;
   if (!q || typeof q.enabled !== 'boolean' ||
       (q.enabled && (!Number.isFinite(q.remaining_count) || !Number.isFinite(q.remaining_minutes))))
    throw new Error('Invalid allowance response');
   showAllowance(frm, q.enabled
    ? __('Monthly allowance: {0} requests and {1} minutes remaining', [q.remaining_count,q.remaining_minutes])
    : __('Attendance Permission is not enabled for this employee and date.'));
  } catch (error) {
   if (!current()) return;
   showAllowance(frm, `${__('Allowance could not be loaded.')} <button type="button" class="btn btn-xs btn-default ap-quota-retry">${__('Retry')}</button>`, 'orange');
   frm.$wrapper.find('.ap-quota-retry').on('click', () => refreshAllowance(frm));
  }
 }
frappe.ui.form.on('Attendance Permission Request', {
 company:refreshAllowance,
 employee:refreshAllowance,
 attendance_date:refreshAllowance,
 permission_type:refreshAllowance,
 onload(frm) {
  if (frm.is_new() && !frm.doc.employee) frappe.call('sr_hrms.services.attendance.rules.get_employee_request_defaults').then(({message})=>{
   if(message?.employee) frm.set_value({employee:message.employee,company:message.company});
  });
 },
 async refresh(frm) {
  const draft = !frm.doc.status || frm.doc.status === 'Draft';
  for (const field of ['company','employee','attendance_date','permission_type','requested_minutes','reason'])
   frm.set_df_property(field, 'read_only', draft ? 0 : 1);
  if (draft) frm.enable_save(); else frm.disable_save();
  await refreshAllowance(frm);
  if (frm.is_new() || frm.is_dirty()) return;
  const name = frm.doc.name;
  const {message:allowed}=await frappe.call({method:'sr_hrms.services.attendance_permission.request_actions',args:{request_name:name}});
  if (frm.doc.name !== name || frm.is_dirty()) return;
  const action=(method, args={})=>{
   if (frm.is_dirty()) {
    frappe.msgprint(__('Save the draft changes before using workflow actions.'));
    return;
   }
   return frm.call(method,args).then(()=>frm.reload_doc());
  };
  const note=method=>frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Reason'),reqd:1}],v=>action(method,v));
  if(allowed.submit) frm.add_custom_button(__('Submit for Approval'),()=>action('submit_for_approval'));
  if(allowed.review) {
   frm.add_custom_button(__('Approve'),()=>action('approve'));
   frm.add_custom_button(__('Reject'),()=>note('reject'));
  }
  if(allowed.cancel) frm.add_custom_button(__('Cancel request'),()=>note('cancel_request'));
 }
});
})();
