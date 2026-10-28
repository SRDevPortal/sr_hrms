const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let handlers;
vm.runInNewContext(fs.readFileSync('public/js/native_leave_policy_assignment_form.js','utf8'), {
  frappe:{ui:{form:{on:(dt,h)=>{assert.equal(dt,'Leave Policy Assignment');handlers=h;}}}}
});
function form(doc,isNew=true) {
  return {doc,is_new:()=>isNew,set_value(v){Object.assign(doc,v);},set_df_property(f,p,v){this.required=[f,p,v];}};
}
let f=form({from_date:'2026-01-01',to_date:'2026-12-31'});
handlers.onload(f);assert.equal(f.doc.effective_from,'2026-01-01');assert.equal(f.doc.effective_to,'2026-12-31');
f.doc.from_date='2026-04-01';handlers.from_date(f);assert.equal(f.doc.effective_from,'2026-04-01');
f.doc.to_date=null;handlers.to_date(f);assert.equal(f.doc.effective_to,'9999-12-31');
f.doc.from_date=null;handlers.validate(f);assert.equal(f.doc.effective_from,null);
handlers.refresh(f);assert.deepEqual(f.required,['from_date','reqd',1]);
f=form({custom_sr_managed:1,from_date:'2026-02-01',to_date:'2026-10-31'},false);
handlers.validate(f);assert.equal(f.doc.effective_to,'2026-10-31');
f=form({effective_from:'2025-01-01',effective_to:'2025-12-31'},false);
handlers.validate(f);assert.equal(f.doc.effective_from,'2025-01-01');assert.equal(f.doc.custom_sr_managed,undefined);
console.log('Leave policy assignment: new, edited, open-ended, missing start and unmanaged-record checks passed.');
