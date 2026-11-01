const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
let handler;const context={__:x=>x,frappe:{ui:{form:{handlers:{},on:(dt,h)=>{if(h.refresh)handler=h;}}},session:{user:'hr@example.invalid'},user:{has_role:r=>r==='HR HRO'}},sr_hrms:{}};
vm.runInNewContext(fs.readFileSync('public/js/native_salary_structure_assignment_form.js','utf8'),context);
for(const status of ['Draft','Pending Approval','Rejected','Active','Approved']){
 const buttons=[];handler.refresh({doc:{status},is_new:()=>false,is_dirty:()=>false,set_intro(){},page:{set_indicator(){}},add_custom_button:l=>buttons.push(l)});
 assert(!buttons.some(x=>['Approve','Reject','Submit for Approval'].includes(x)));
 assert.equal(buttons.includes('Activate Salary Setup'),['Draft','Pending Approval','Rejected'].includes(status));
 assert.equal(buttons.includes('Retire'),['Active','Approved'].includes(status));
}
console.log('PASS: HR salary setup has no separate approval actions; legacy drafts activate on save');
