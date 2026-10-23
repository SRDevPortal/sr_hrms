const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');let h;
vm.runInNewContext(fs.readFileSync('public/js/native_salary_component_form.js','utf8'),{frappe:{ui:{form:{on:(_dt,v)=>h=v}}}});
(async()=>{const f={doc:{component_name:'House Rent Allowance'},set_value(v){Object.assign(this.doc,v);return Promise.resolve();}};
await h.validate(f);assert.equal(f.doc.salary_component,'House Rent Allowance');assert.equal(f.doc.salary_component_abbr,'HRA');
f.doc.abbr='custom';await h.abbr(f);assert.equal(f.doc.salary_component_abbr,'CUSTOM');
f.doc.abbr='';f.doc.component_name='';await h.validate(f);assert.equal(f.doc.salary_component,'');assert.equal(f.doc.salary_component_abbr,'');
console.log('Salary component identity synchronization checks passed');})();
