frappe.ui.form.on('HR Policy Assignment', {
 onload(frm) {
  if(frm.is_new() && frappe.boot.hro_company) frm.set_value('company',frappe.boot.hro_company);
  frm.set_query('policy',()=>({filters:{company:frm.doc.company,assignment_only:1,status:'Active'}}));
  frm.set_query('department',()=>({filters:{company:frm.doc.company}}));
  frm.set_query('employee','members',()=>({filters:{company:frm.doc.company}}));
 },
 refresh(frm) {
  frm.dashboard.set_headline_alert(__('Assignments preserve today’s rules until activated. Department membership is frozen; add future hires with a new dated assignment.'));
  if(frm.doc.status==='Draft' && frm.doc.assignment_type==='Department') {
   frm.add_custom_button(__('Load department employees'),()=>frm.call('load_department_members').then(r=>{
    frm.clear_table('members');
    (r.message?.members||[]).forEach(row=>frm.add_child('members',{employee:row.employee}));
    frm.refresh_field('members'); frm.dirty();
   }));
  }
  if(frm.is_new() || frm.is_dirty()) return;
  if(frm.doc.status==='Draft') frm.add_custom_button(__('Activate Assignment'),()=>frappe.confirm(
   __('Activate this dated assignment for the listed employees?'),()=>frm.call('activate_assignment').then(()=>frm.reload_doc())));
  if(frm.doc.status==='Active') frm.add_custom_button(__('End assignment'),()=>frappe.prompt([
   {fieldname:'end_date',fieldtype:'Date',label:__('Final applicable date (month end)'),reqd:1}
  ],args=>frm.call('end_assignment',args).then(()=>frm.reload_doc())));
  frm.add_custom_button(__('Preview employee policy'),()=>frappe.prompt([
   {fieldname:'employee',fieldtype:'Link',options:'Employee',label:__('Employee'),reqd:1},
   {fieldname:'day',fieldtype:'Date',label:__('Date'),reqd:1}
  ],args=>frappe.call({method:'sr_hrms.services.policy_assignment.preview',args}).then(({message})=>
   frappe.msgprint({title:__('Applicable policy'),message:frappe.utils.escape_html(`${message.scope}: ${message.policy||'Company defaults'}`)}))));
 }
});
