const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {JSDOM}=require('jsdom');const jquery=require('jquery');
const source=fs.readFileSync('sr_hrms/page/record_management/record_management.js','utf8');
async function fixture(actions=['Delete'],isAdmin=true){
 const dom=new JSDOM('<div id="main"></div>'),$=jquery(dom.window),fields={},calls=[],buttons=new Map();let prompt,confirmation,pending;
 const rows=[{name:'<script>unsafe</script>',status:'Draft',modified:'version-1',actions}];
 const data={types:['Employee Performance Case'],type_labels:{'Employee Performance Case':'Warnings & PIP'},rows,is_admin:isAdmin,company:'C'};
 const page={main:$('#main'),add_field(df){return fields[df.fieldname]={df,refresh(){},get_value(){return this.value},set_value(v){this.value=v;df.change?.()}}},set_primary_action(){},add_inner_button:(label,fn)=>buttons.set(label,fn)};
 const frappe={pages:{'record-management':{}},ui:{make_app_page:()=>page},utils:{escape_html:v=>v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')},call:async opts=>{calls.push(opts);return {message:opts.method.endsWith('overview')?data:{}}},prompt:(f,cb)=>{prompt=cb},confirm:(m,cb)=>{confirmation=m;pending=cb()},show_alert(){},set_route(){}};
 vm.runInNewContext(source,{frappe,$,__:s=>s});const wrapper={};frappe.pages['record-management'].on_page_load(wrapper);
 await new Promise(resolve=>setImmediate(resolve));
 return {dom,$,calls,buttons,fields,wrapper,submit:async()=>{prompt({reason:'Remove duplicate draft'});await pending},getConfirmation:()=>confirmation};
}
test('record table escapes identifiers and exposes admin settings',async()=>{const f=await fixture();assert.equal(f.$('#main script').length,0);assert.ok(f.$('#main').text().includes('<script>unsafe</script>'));assert.ok(f.buttons.has('Deletion permissions'));assert.ok(f.buttons.has('Audit history'));});
test('delete requires reason and confirmation and posts stale token',async()=>{const f=await fixture();f.$('[data-action]').trigger('click');assert.equal(f.calls.filter(c=>c.method.endsWith('act')).length,0);await f.submit();const call=f.calls.find(c=>c.method.endsWith('act'));assert.equal(call.type,'POST');assert.equal(call.args.doctype,'Employee Performance Case');assert.equal(call.args.modified,'version-1');assert.equal(call.args.reason,'Remove duplicate draft');assert.equal(call.args.action,'Delete');assert.ok(f.getConfirmation().includes('Permanently'));});
test('archive and restore use their own actions',async()=>{for(const action of ['Archive','Restore']){const f=await fixture([action]);f.$('[data-action]').trigger('click');await f.submit();assert.equal(f.calls.find(c=>c.method.endsWith('act')).args.action,action);}});
test('HR has no permission administration buttons and no forged delete option',async()=>{const f=await fixture([],false);assert.equal(f.buttons.size,0);assert.equal(f.$('[data-action]').length,0);});
test('archive view passes filter and resets pagination',async()=>{const f=await fixture();f.fields.archived.set_value(1);await new Promise(resolve=>setImmediate(resolve));assert.equal(f.calls.at(-1).args.archived,1);assert.equal(f.calls.at(-1).args.start,0);});
test('native list filtering survives native settings replacement and respects archived filter',()=>{
 const context={sr_hrms:{},__:s=>s,frappe:{boot:{hro_company:'C'},listview_settings:{},provide(){},ui:{form:{on(){}}},get_meta:()=>({fields:[{fieldname:'custom_sr_archived'}]})}};
 vm.runInNewContext(fs.readFileSync('public/js/record_lifecycle.js','utf8'),context);
 let nativeCalls=0,added=[];
 context.frappe.listview_settings.Employee={onload(){nativeCalls++}};
 vm.runInNewContext(fs.readFileSync('public/js/record_lifecycle_list.js','utf8'),context);
 const list={filter_area:{get:()=>[],add:v=>added.push(v)}};
 context.frappe.listview_settings.Employee.onload(list);
 assert.equal(nativeCalls,1);assert.equal(added.length,1);
 context.sr_hrms.install_retention_filters();
 list.filter_area.get=()=>[['Employee','custom_sr_archived','=',1]];
 context.frappe.listview_settings.Employee.onload(list);
 assert.equal(nativeCalls,2);assert.equal(added.length,1);
});
