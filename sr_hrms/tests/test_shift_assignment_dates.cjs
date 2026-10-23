const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let handlers;
vm.runInNewContext(fs.readFileSync('public/js/native_shift_assignment_form.js','utf8'),{frappe:{ui:{form:{on:(_dt,h)=>handlers=h}}}});
const frm={doc:{from_date:'2026-10-23',to_date:null},is_new:()=>true,set_value(values){Object.assign(this.doc,values);return Promise.resolve();}};
(async()=>{
 await handlers.onload(frm);
 assert.equal(frm.doc.start_date,'2026-10-23');assert.equal(frm.doc.end_date,null);assert.equal(frm.doc.custom_sr_managed,1);
 frm.doc.from_date='2026-11-01';await handlers.from_date(frm);assert.equal(frm.doc.start_date,'2026-11-01');
 frm.doc.to_date='2026-11-30';await handlers.to_date(frm);assert.equal(frm.doc.end_date,'2026-11-30');
 frm.doc.to_date='';await handlers.to_date(frm);assert.equal(frm.doc.end_date,null);
 frm.doc.start_date=null;await handlers.validate(frm);assert.equal(frm.doc.start_date,frm.doc.from_date);
 frm.doc.from_date='';await handlers.validate(frm);assert.equal(frm.doc.start_date,null);
 console.log('Shift dates: defaults, edits, end-date clearing, pre-save synchronization and missing-date checks passed');
})();
