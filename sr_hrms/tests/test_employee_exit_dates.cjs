const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');const handlers=[];
vm.runInNewContext(fs.readFileSync('public/js/native_employee_separation_form.js','utf8'),{frappe:{ui:{form:{handlers:{},on:(_dt,h)=>handlers.push(h)}}}});
(async()=>{const frm={doc:{last_working_date:'2026-10-23'},is_new:()=>true,set_value(k,v){this.doc[k]=v;return Promise.resolve();}};
await handlers[1].onload(frm);assert.equal(frm.doc.boarding_begins_on,'2026-10-23');assert.equal(frm.doc.custom_sr_managed,1);
frm.doc.last_working_date='2026-11-30';await handlers[0].last_working_date(frm);assert.equal(frm.doc.boarding_begins_on,'2026-11-30');
frm.doc.boarding_begins_on=null;await handlers[0].validate(frm);assert.equal(frm.doc.boarding_begins_on,'2026-11-30');
frm.doc.last_working_date='';await handlers[0].validate(frm);assert.equal(frm.doc.boarding_begins_on,null);
console.log('Exit date initialization, editing, pre-save and missing-date checks passed');})();
