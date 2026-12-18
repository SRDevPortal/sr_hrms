const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
// Frappe runs every registered refresh handler, including the ESIC hint.
const refreshHandlers = [];
const context={__:x=>x,frappe:{session:{user:'hr@example.invalid'},ui:{form:{handlers:{},on:(dt,h)=>{if(h.refresh)refreshHandlers.push(h.refresh);}}},user:{has_role:r=>r==='HR HRO'}},sr_hrms:{}};
vm.runInNewContext(fs.readFileSync('sr_hrms/doctype/payroll_rule/payroll_rule.js','utf8'),context);
for(const status of ['Draft','Pending Approval','Rejected','Approved','Retired']){
 for(const dirty of [false,true]){
  const buttons=[];
  for (const refresh of refreshHandlers) refresh({doc:{status},is_new:()=>false,is_dirty:()=>dirty,set_intro(){},add_custom_button:l=>buttons.push(l)});
  assert(!buttons.some(x=>['Approve','Reject','Submit for Approval'].includes(x)));
  assert.equal(buttons.includes('Activate Rule'),!dirty&&['Draft','Pending Approval','Rejected'].includes(status));
  assert.equal(buttons.includes('Retire'),status==='Approved');
 }
}
console.log('PASS: direct rule activation, legacy pending rules, unsaved-change guard');

