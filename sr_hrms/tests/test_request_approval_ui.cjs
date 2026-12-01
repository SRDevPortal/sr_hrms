const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function form(kind, user, roles, stage) {
  const events = {}, buttons = {}, calls = [];
  const frappe = {session:{user},user:{has_role:r=>roles.includes(r)},
    ui:{form:{on:(name,handlers)=>Object.assign(events,handlers)}},
    prompt:(_,callback)=>callback({review_notes:'Evidence reviewed'})};
  const source = path.join(__dirname,'..','sr_hrms','doctype',kind,kind+'.js');
  vm.runInNewContext(fs.readFileSync(source,'utf8'),{frappe,__ : x=>x,
    sr_hrms:{update_request_guidance:()=>{},run_request_action:(_,method,args)=>calls.push({method,args})}});
  const frm = {doc:{status:'Pending Approval',requested_by:'employee',custom_sr_approval_mode:'TL then HR',
    custom_sr_approval_stage:stage,custom_sr_approval_tl:'tl',custom_sr_approval_tl_by:stage==='HR'?'tl':null},
    is_new:()=>false,is_dirty:()=>false,set_df_property:()=>{},set_intro:()=>{},
    add_custom_button:(label,fn)=>buttons[label]=fn,
    call:async(method,args)=>calls.push({method,args}),reload_doc:async()=>{}};
  events.refresh(frm);
  return {buttons,calls};
}

test('TL correction button sends stage and evidence, not final application',()=>{
  const x=form('attendance_regularization','tl',['Employee HRO'],'TL');
  assert.equal(typeof x.buttons['Approve and send to HR'],'function');
  assert.equal(x.buttons['Approve & apply'],undefined);
  x.buttons['Approve and send to HR']();
  assert.equal(x.calls[0].args.expected_stage,'TL');
  assert.equal(x.calls[0].args.review_notes,'Evidence reviewed');
});
test('HR cannot see approve while TL decision is pending',()=>{
  const x=form('attendance_regularization','hr',['HR HRO'],'TL');
  assert.equal(x.buttons['Approve & apply'],undefined);
  assert.equal(x.buttons['Approve and send to HR'],undefined);
});
test('Final HR correction button carries HR stage',()=>{
  const x=form('attendance_regularization','hr',['HR HRO'],'HR');
  x.buttons['Approve & apply']();
  assert.equal(x.calls[0].args.expected_stage,'HR');
});
test('TL who also has HR cannot approve twice in UI',()=>{
  const x=form('attendance_regularization','tl',['HR HRO'],'HR');
  assert.equal(x.buttons['Approve & apply'],undefined);
});
test('Pending roster has no activate shortcut and TL submits expected stage',async()=>{
  const x=form('work_schedule_exception','tl',['Employee HRO'],'TL');
  assert.equal(x.buttons['Submit / activate exception'],undefined);
  x.buttons['Approve and send to HR']();
  assert.equal(x.calls[0].method,'approve');
  assert.equal(x.calls[0].args.expected_stage,'TL');
});
test('HR roster activation awaits TL then exposes final approval',()=>{
  assert.equal(form('work_schedule_exception','hr',['HR HRO'],'TL').buttons['Approve and apply'],undefined);
  const x=form('work_schedule_exception','hr',['HR HRO'],'HR');
  x.buttons['Approve and apply']();
  assert.equal(x.calls[0].args.expected_stage,'HR');
});
