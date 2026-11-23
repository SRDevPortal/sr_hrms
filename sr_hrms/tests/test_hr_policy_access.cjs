const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const code=fs.readFileSync('sr_hrms/doctype/hr_policy_settings/hr_policy_settings.js','utf8');
for(const role of ['Admin HRO','HR HRO','Employee HRO']){
 let handlers,buttons=[];
 const context={__:x=>x,frappe:{user_roles:[role],session:{user:'test@example.invalid'},ui:{form:{on:(_,h)=>handlers=h}}}};
 vm.runInNewContext(code,context);
 const frm={doc:{status:'Draft'},is_new:()=>false,is_dirty:()=>false,add_custom_button:label=>buttons.push(label),toggle_display(){}};
 handlers.refresh(frm);
 assert.equal(buttons.includes('Activate Policy'),role!=='Employee HRO');
 assert.equal(buttons.includes('Company Setup & Policies'),role!=='Employee HRO');
 assert.equal(buttons.includes('Activate with flexible date'),role!=='Employee HRO');
 buttons=[];frm.is_dirty=()=>true;handlers.refresh(frm);
 assert.equal(buttons.includes('Activate with flexible date'),false);
 frm.is_dirty=()=>false;
 buttons=[];frm.doc.status='Active';handlers.refresh(frm);assert.equal(buttons.includes('Activate Policy'),false);
}
console.log('PASS: HR/Admin draft policy actions; employees denied; active policy cannot reactivate');
