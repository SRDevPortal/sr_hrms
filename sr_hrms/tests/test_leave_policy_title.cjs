const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let handlers;
vm.runInNewContext(fs.readFileSync('public/js/native_leave_policy_form.js','utf8'),{frappe:{ui:{form:{on:(dt,h)=>{if(dt==='Leave Policy')handlers=h;}}}}});
(async()=>{
 const frm={doc:{policy_name:'Annual Leave Policy'},set_value(k,v){this.doc[k]=v;return Promise.resolve();},set_df_property(k,p,v){assert.equal(k,'policy_name');assert.equal(p,'reqd');assert.equal(v,1);}};
 handlers.setup(frm);await handlers.validate(frm);assert.equal(frm.doc.title,'Annual Leave Policy');
 frm.doc.policy_name='Updated Policy';await handlers.policy_name(frm);assert.equal(frm.doc.title,'Updated Policy');
 frm.doc.policy_name='';await handlers.policy_name(frm);assert.equal(frm.doc.title,'');
 console.log('Leave Policy name: save, rename, clearing and required-field checks passed');
})();
