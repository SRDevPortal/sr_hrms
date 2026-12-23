const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync('public/js/native_employee_form.js', 'utf8');
function fixture(roles, systemAdmin=false, boot={}) {
  const handlers=[], buttons=new Map(), calls=[], messages=[]; let dialog;
  const frappe={db:{get_value:async()=>({message:{custom_sr_training_enabled:0}})},boot:{employee_owned_hrms_access:true,hro_company:'UAT',hrms_system_admin:systemAdmin},
    session:{user:'actor@example.invalid'},user:{has_role:r=>roles.includes(r)},
    msgprint:m=>messages.push(m),call:async request=>{calls.push(request);return {message:{delivery:'Not Sent'}};},
    utils:{escape_html:String},ui:{form:{on:(_,h)=>handlers.push(h)},Dialog:function(options){dialog=options;this.show=()=>{};this.hide=()=>{};this.disable_primary_action=()=>{};this.enable_primary_action=()=>{};}}};
  const frm={doc:{name:'UAT-EMP',modified:'version1',user_id:'old@example.invalid',custom_sr_status:'Active'},
    is_new:()=>false,is_dirty:()=>false,set_df_property:()=>{},set_intro:()=>{},
    dashboard:{add_indicator:()=>{}},add_custom_button:(label,fn)=>buttons.set(label,fn),reload_doc:async()=>{}};
  Object.assign(frappe.boot, boot);
  frappe.show_alert = () => {};
  vm.runInNewContext(source,{frappe,__:x=>x});
  return {handlers,buttons,calls,messages,frm,getDialog:()=>dialog};
}
test('only opted-in login-based HRMS admins see the linked role action', async () => {
  for (const [role, flag, visible] of [['Admin HRO',false,false],['HR HRO',true,false],['Admin HRO',true,true]]) {
    const f=fixture([role],false,{employee_owned_hrms_access:false,hro_user_type:role,hrms_change_linked_access:flag});
    f.handlers[0].refresh(f.frm);
    assert.equal(f.buttons.has('Change HRMS Access'),visible);
    if (!visible) continue;
    f.frm.is_dirty=()=>true;
    await f.buttons.get('Change HRMS Access')();
    assert.equal(f.calls.length,0);
    f.frm.is_dirty=()=>false;
    await f.buttons.get('Change HRMS Access')();
    assert.equal(f.calls[0].method,'sr_hrms.services.employee_access.linked_access');
    await f.getDialog().primary_action({role:'HR HRO',password:'ignored'});
    assert.equal(f.calls[1].method,'sr_hrms.services.employee_access.change_linked_access');
    assert.equal(f.calls[1].args.role,'HR HRO');
    assert.equal(f.calls[1].args.modified,'version1');
    assert.equal('password' in f.calls[1].args,false);
  }
});
for (const role of ['HR HRO', 'Admin HRO', 'HR Manager HRO', 'Employee HRO']) {
  test(`${role} employee code edit permission`, async () => {
    const f = fixture([role]);
    const properties = {};
    f.frm.meta = {fields: [{fieldname: 'custom_sr_ui_profile_tab'}]};
    f.frm.doc.employee_number = 'OLD-001';
    f.frm.set_df_property = (field, property, value) => { properties[`${field}.${property}`] = value; };
    f.frm.trigger = () => {};
    const handler = f.handlers.find(h => String(h.refresh).includes('canEditCode'));
    await handler.refresh(f.frm);
    assert.equal(properties['employee_number.read_only'], role === 'Employee HRO');
  });
}
for (const role of ['HR HRO','Admin HRO','Employee HRO']) {
  test(`${role} login-link visibility and account-invite restriction`,async()=>{
    const f=fixture([role]); f.handlers[0].refresh(f.frm);
    assert.equal(f.buttons.has('Change Linked Login'),role!=='Employee HRO');
    const invitation=f.handlers.find(h=>h.refresh?.constructor.name==='AsyncFunction' && String(h.refresh).includes('employee_activation.'));
    await invitation.refresh(f.frm);
    assert.equal(f.calls.length,0);
    assert.equal(f.buttons.has('Send Login Invite'),false);
  });
}
test('HR linking uses scoped endpoint and stale-record token',async()=>{
  const f=fixture(['HR HRO']);f.handlers[0].refresh(f.frm);f.buttons.get('Change Linked Login')();
  await f.getDialog().primary_action({email:'new@example.invalid',reason:'Correct identity'});
  assert.equal(f.calls[0].method,'sr_hrms.services.employee_identity.link_login');
  assert.equal(f.calls[0].args.modified,'version1');
  assert.equal(f.calls[0].args.reason,'Correct identity');
});
test('unsaved employee changes block relink dialog',()=>{
  const f=fixture(['HR HRO']); f.frm.is_dirty=()=>true;
  f.handlers[0].refresh(f.frm); f.buttons.get('Change Linked Login')();
  assert.equal(f.getDialog(),undefined); assert.equal(f.messages.length,1);
});
test('System Manager without HR roles retains the explicit invitation action',async()=>{
  const f=fixture(['System Manager'],true);
  const invitation=f.handlers.find(h=>h.refresh?.constructor.name==='AsyncFunction' && String(h.refresh).includes('employee_activation.'));
  await invitation.refresh(f.frm);
  assert.equal(f.buttons.has('Send Login Invite'),true);
});
for (const systemAdmin of [false,true]) {
  test(`User editing UI preserves native permissions, System Admin: ${systemAdmin}`,()=>{
    let handler; let disabled=false;
    const frappe={db:{get_value:async()=>({message:{custom_sr_training_enabled:0}})},boot:{employee_owned_hrms_access:true,hrms_system_admin:systemAdmin},
      ui:{form:{on:(_,h)=>handler=h}}};
    vm.runInNewContext(fs.readFileSync('public/js/native_user_form.js','utf8'),{frappe,__:x=>x});
    handler.refresh({set_df_property:()=>{},disable_save:()=>disabled=true,set_intro:()=>{}});
    assert.equal(disabled,false);
  });
}
