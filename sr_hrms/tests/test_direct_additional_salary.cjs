const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
let refresh;
const context={__:x=>x,frappe:{ui:{form:{handlers:{},on:(dt,h)=>{if(h.refresh)refresh=h.refresh;}}},user:{has_role:r=>r==='HR HRO'}},sr_hrms:{}};
vm.runInNewContext(fs.readFileSync('public/js/native_additional_salary_form.js','utf8'),context);
for(const status of ['Draft','Pending Approval','Rejected','Approved','Retired']){
 for(const dirty of [false,true]){
  const buttons=[];
  refresh({doc:{status},is_new:()=>false,is_dirty:()=>dirty,set_intro(){},add_custom_button:l=>buttons.push(l)});
  assert(!buttons.some(x=>['Approve','Reject','Submit for Approval'].includes(x)));
  assert.equal(buttons.includes('Activate Adjustment'),!dirty&&['Draft','Pending Approval','Rejected'].includes(status));
  assert.equal(buttons.includes('Retire'),status==='Approved');
 }
}
console.log('PASS: direct adjustment activation, legacy pending inputs, unsaved-change guard');
