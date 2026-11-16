frappe.ui.form.on('Overtime Approval', {
 onload(frm) {
  if (frm.is_new() && !frm.doc.employee) frappe.call('sr_hrms.services.attendance.rules.get_employee_request_defaults').then(({message})=>{
   if(message?.employee) frm.set_value({employee:message.employee,company:message.company});
  });
 },
 async refresh(frm) {
  show_monthly_overtime(frm);
  if (frm.is_new() || frm.is_dirty()) return;
  const historyWrapper = frm.fields_dict?.approval_history_view?.$wrapper;
  if (historyWrapper) {
   const esc = value => frappe.utils.escape_html(String(value ?? ''));
   const rows = JSON.parse(frm.doc.approval_history || '[]');
   historyWrapper.html(rows.length ? `<h4>${__('Approval History')}</h4><table class="table table-bordered"><thead><tr>${['Stage', 'Decision', 'Reviewer', 'Time', 'Minutes', 'Notes'].map(label => `<th>${esc(__(label))}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${[row.stage, row.action, row.user, row.timestamp, row.minutes, row.note].map(value => `<td>${esc(value)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '');
  }
  const {message:allowed}=await frm.call('allowed_actions');
  const action=(method, args={})=>frm.call(method,args).then(()=>frm.reload_doc());
  const note=method=>frappe.prompt([{fieldname:'review_notes',fieldtype:'Small Text',label:__('Reason'),reqd:1}],v=>action(method,{...v, ...(method === 'reject' ? {expected_stage: JSON.parse(frm.doc.rules_snapshot || '{}').stage_index || 0} : {})}));
  if(allowed.submit) frm.add_custom_button(__('Submit for Approval'),()=>action('submit_for_approval'));
  if(allowed.review) {
   frm.add_custom_button(__('Approve'),()=>action('approve', {expected_stage: JSON.parse(frm.doc.rules_snapshot || '{}').stage_index || 0}));
   frm.add_custom_button(__('Reject'),()=>note('reject'));
  }
  if(allowed.cancel) frm.add_custom_button(__('Cancel request'),()=>note('cancel_request'));
 }
});

async function show_monthly_overtime(frm) {
 const control=frm.fields_dict?.monthly_payment_view;
 if(!control || !frm.doc.employee || !frm.doc.attendance_date) return;
 const id=frm._monthly_ot_id=(frm._monthly_ot_id||0)+1;
 try {
  const {message:b}=await frappe.call({method:'sr_hrms.services.monthly_overtime.summary',args:{employee:frm.doc.employee,day:frm.doc.attendance_date,request:frm.is_new()?null:frm.doc.name}});
  if(id!==frm._monthly_ot_id)return;
  frm.toggle_display('monthly_payment_view',Boolean(b?.enabled));
  if(!b?.enabled)return;
  const esc=v=>frappe.utils.escape_html(String(v));
  control.$wrapper.html(`<div class="alert alert-info"><b>Monthly OT payment</b><br>${esc(b.month)}: eligible approved ${esc(b.approved_hours)} hours; payable ${esc(b.payable_hours)} hours.<br>Threshold: ${esc(b.condition)} ${esc(b.threshold_hours)} hours. Payment: ${esc(b.payment)}. Pending approvals are excluded; payroll uses dated salary rates.</div>`);
 } catch(error) {
  if(id===frm._monthly_ot_id){frm.toggle_display('monthly_payment_view',false);}
 }
}
