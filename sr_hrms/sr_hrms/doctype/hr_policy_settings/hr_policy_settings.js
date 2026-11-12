frappe.ui.form.on('HR Policy Settings', {
 refresh(frm){
  const canManage = ['HR HRO', 'Admin HRO'].some(role => frappe.user_roles.includes(role)) || frappe.session.user==='Administrator';
  if(canManage) frm.add_custom_button(__('Policy assignments'),()=>frappe.set_route('List','HR Policy Assignment'));
  if(canManage)
   frm.add_custom_button(__('Starter policy setup'),()=>frappe.set_route('hr-policy-setup'));
  frm.toggle_display("snapshot",false);
  if(frm.doc.status==='Draft' && !frm.is_new() && canManage)
   frm.add_custom_button(__('Activate Policy'),()=>frappe.confirm(__('Activate this dated policy? Published rules cannot be edited.'),()=>frm.call('activate_policy').then(()=>frm.reload_doc())));
  frm.add_custom_button(__('Attendance rules'),()=>frappe.set_route('List','Attendance Policy'));
  frm.add_custom_button(__('Monthly leave closing'),()=>frappe.set_route('monthly-leave-closing'));
  if(frm.doc.leave_policy) frm.add_custom_button(__('Leave entitlement rules'),()=>frappe.set_route('Form','Leave Policy',frm.doc.leave_policy));
 },
 onload(frm){
  if(frm.is_new() && frappe.boot.hro_company)frm.set_value('company',frappe.boot.hro_company);
  frm.set_query('employment_type', 'employment_benefits', () => ({filters:{company:frm.doc.company}}));
 }
});
