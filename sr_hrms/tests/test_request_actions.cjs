const fs=require('node:fs');
const vm=require('node:vm');
const test=require('node:test');
const assert=require('node:assert/strict');
const source=fs.readFileSync(require('node:path').join(__dirname,'../public/js/request_guidance.js'),'utf8');
function fixture(){
 const calls=[];const sr_hrms={};
 const frappe={provide:()=>{},msgprint:message=>calls.push({message}),call:async value=>calls.push(value)};
 vm.runInNewContext(source,{frappe,sr_hrms,__:x=>x,console});
 const frm={doctype:'Leave Application',doc:{doctype:'Leave Application',name:'LEAVE-1',docstatus:1},
  is_new:()=>false,is_dirty:()=>false,reload_doc:async()=>calls.push({reload:true})};
 return {calls,sr_hrms,frm};
}
test('leave cancellation loads saved identity without generic submit permission',async()=>{
 const {calls,sr_hrms,frm}=fixture();
 await sr_hrms.run_request_action(frm,'cancel_application',{reason:'Correction'});
 assert.equal(calls[0].args.dt,'Leave Application');assert.equal(calls[0].args.dn,'LEAVE-1');
 assert.equal(calls[0].args.docs,undefined);assert.equal(calls[0].args.args.reason,'Correction');
 assert.equal(calls[1].reload,true);assert.equal(frm.__hrms_action_pending,false);
});
test('other workflow actions retain snapshot modified checks',async()=>{
 const {calls,sr_hrms,frm}=fixture();
 await sr_hrms.run_request_action(frm,'approve',{});
 assert.equal(JSON.parse(calls[0].args.docs).name,'LEAVE-1');assert.equal(calls[0].args.dt,undefined);
});
test('unsaved edits prevent cancellation call',async()=>{
 const {calls,sr_hrms,frm}=fixture();frm.is_dirty=()=>true;
 await sr_hrms.run_request_action(frm,'cancel_application',{});
 assert.equal(calls.length,1);assert.ok(calls[0].message);assert.equal(calls[0].method,undefined);
});
test('pending action blocks duplicate click',async()=>{
 const {calls,sr_hrms,frm}=fixture();frm.__hrms_action_pending=true;
 await sr_hrms.run_request_action(frm,'cancel_application',{});assert.equal(calls.length,0);
});
for (const method of ['mark_paid_and_lock','reverse_payroll','cancel_payroll','create_replacement']) {
 test(`payroll ${method} loads persisted state for controller authorization`,async()=>{
  const {calls,sr_hrms,frm}=fixture();frm.doctype=frm.doc.doctype='Payroll Entry';
  await sr_hrms.run_request_action(frm,method,{reason:'Audit'});
  assert.equal(calls[0].args.dt,'Payroll Entry');assert.equal(calls[0].args.docs,undefined);
  assert.equal(calls[0].args.method,method);assert.equal(calls[1].reload,true);
 });
}
